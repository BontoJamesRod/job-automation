"""The interactive `jobpilot apply` loop, driven with scripted keypresses in a headless browser.

Kept in its own module: it starts its own Playwright instance, which can't run inside another one.
"""

from pathlib import Path

import pytest
import yaml

FORMS = Path(__file__).parent / "fixtures" / "forms"
PROFILE = yaml.safe_load((Path(__file__).parents[1] / "profile.example.yaml").read_text())


def _require_chromium():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            p.chromium.launch().close()
        except Exception as exc:  # browser not installed
            pytest.skip(f"Chromium not available: {exc}")


def test_apply_session_end_to_end(tmp_path, monkeypatch):
    """Drive `jobpilot apply` with scripted keypresses: fill, re-fill, mark applied, then skip."""
    _require_chromium()
    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4 test")
    from jobpilot.apply import run_session
    from jobpilot.models import Job
    from jobpilot.storage import Store

    store = Store(tmp_path / "jobs.db")
    jobs = [
        Job(source="test", company="Acme", title="SWE Intern", url=(FORMS / "greenhouse_like.html").as_uri()),
        Job(source="test", company="Acme", title="Data Intern", url=(FORMS / "lever_like.html").as_uri()),
    ]
    store.upsert(jobs)
    rows = [store.get(j.id) for j in jobs]
    keys = iter(["f", "a", ""])
    profile = {**PROFILE, "resume_path": str(resume)}
    monkeypatch.chdir(tmp_path)

    counts = run_session(
        rows,
        profile,
        {"ai": {}},
        store,
        use_ai=False,
        headless=True,
        browser_dir=str(tmp_path / "browser"),
        input_fn=lambda prompt: next(keys),
    )

    assert counts == {"opened": 2, "applied": 1, "submitted": 0, "needs_you": 0}
    assert store.get(rows[0]["id"])["status"] == "applied"
    assert store.get(rows[1]["id"])["status"] == "new"
    letters = list((tmp_path / "applications").glob("*/cover_letter.txt"))
    assert letters and letters[0].read_text().startswith("Dear Hiring Team")


def _jobs(store, *pages, company="Acme"):
    from jobpilot.models import Job

    jobs = []
    for name in pages:
        url = name if name.startswith("http") else (FORMS / name).as_uri()
        jobs.append(Job(source="test", company=company, title=f"Intern {name}", url=url))
    store.upsert(jobs)
    return [store.get(j.id) for j in jobs]


AUTO_PROFILE_EXTRAS = {
    "custom_answers": PROFILE["custom_answers"]
    + [
        {"match": "why do you want", "answer": "I want to build developer tools that I use every day."},
        {"match": "agree|certify", "answer": "yes"},
    ]
}


def _auto(tmp_path, monkeypatch, rows, store, profile_extra=None, keys=None, **kw):
    """Auto-submit session. `keys` answers prompts (only robot checks should ever prompt)."""
    from jobpilot.apply import run_session

    resume = tmp_path / "resume.pdf"
    resume.write_bytes(b"%PDF-1.4 test")
    monkeypatch.chdir(tmp_path)
    profile = {**PROFILE, "resume_path": str(resume), **(profile_extra or {})}
    prompts = []

    def answer(prompt):
        prompts.append(prompt)
        assert "Press Enter when done" in prompt, f"unexpected prompt: {prompt}"
        return keys(prompt) if keys else "s"

    counts = run_session(
        rows,
        profile,
        {"ai": {}},
        store,
        use_ai=False,
        headless=True,
        browser_dir=str(tmp_path / "browser"),
        input_fn=answer,
        auto_submit=True,
        pause_seconds=0,
        **kw,
    )
    counts["prompts"] = len(prompts)
    return counts


def test_auto_submit_submits_complete_forms_and_lists_the_rest(tmp_path, monkeypatch):
    _require_chromium()
    from jobpilot.storage import Store

    store = Store(tmp_path / "jobs.db")
    rows = _jobs(
        store,
        "greenhouse_like.html",
        "lever_like.html",
        "captcha_like.html",
        "https://acme.wd5.myworkdayjobs.com/External/job/X/Intern_JR1",
    )
    counts = _auto(tmp_path, monkeypatch, rows, store, AUTO_PROFILE_EXTRAS, max_per_company=10)

    assert counts == {"opened": 3, "applied": 2, "submitted": 2, "needs_you": 2, "prompts": 1}
    statuses = [store.get(r["id"])["status"] for r in rows]
    assert statuses == ["applied", "applied", "saved", "saved"]  # "saved" = left for you, never retried
    assert "robot check" in store.get(rows[2]["id"])["notes"]  # you pressed "s" to skip it
    assert "account" in store.get(rows[3]["id"])["notes"]
    assert len(list((tmp_path / "applications").glob("*/confirmation.png"))) == 2
    [needs] = (tmp_path / "applications").glob("needs-you-*.md")
    text = needs.read_text()
    assert "captcha_like.html" in text and "myworkdayjobs" in text


def test_auto_submit_never_sends_incomplete_forms(tmp_path, monkeypatch):
    _require_chromium()
    from jobpilot.storage import Store

    store = Store(tmp_path / "jobs.db")
    rows = _jobs(store, "greenhouse_like.html")
    # No answer for "Why do you want to work at Acme?" and no permission to tick the consent box
    counts = _auto(tmp_path, monkeypatch, rows, store)
    assert counts["submitted"] == 0 and counts["needs_you"] == 1
    note = store.get(rows[0]["id"])["notes"]
    assert "Why do you want to work at Acme?" in note and "privacy policy" in note


def test_auto_submit_never_sends_placeholders(tmp_path, monkeypatch):
    _require_chromium()
    from jobpilot.storage import Store

    store = Store(tmp_path / "jobs.db")
    rows = _jobs(store, "greenhouse_like.html")
    # No summary in the profile -> the template cover letter contains "[ADD: ...]"
    counts = _auto(tmp_path, monkeypatch, rows, store, {**AUTO_PROFILE_EXTRAS, "summary": ""})
    assert counts["submitted"] == 0
    assert "placeholders" in store.get(rows[0]["id"])["notes"]


def test_auto_submit_respects_per_company_and_total_limits(tmp_path, monkeypatch):
    _require_chromium()
    from jobpilot.storage import Store

    store = Store(tmp_path / "jobs.db")
    done = _jobs(store, "https://x.com/1", "https://x.com/2")
    for r in done:
        store.set_status(r["id"], "applied")
    rows = _jobs(store, "lever_like.html")
    counts = _auto(tmp_path, monkeypatch, rows, store, max_per_company=2)
    assert counts["opened"] == 0 and store.get(rows[0]["id"])["status"] == "new"  # skipped, try next month

    other = _jobs(store, "lever_like.html", "greenhouse_like.html", company="Globex")
    counts = _auto(tmp_path, monkeypatch, other, store, AUTO_PROFILE_EXTRAS, max_submit=1)
    assert counts["submitted"] == 1 and store.get(other[1]["id"])["status"] == "new"


def test_auto_submit_waits_for_you_to_solve_a_robot_check(tmp_path, monkeypatch):
    _require_chromium()
    import time

    from jobpilot.storage import Store

    store = Store(tmp_path / "jobs.db")
    rows = _jobs(store, "captcha_solvable.html")

    def solve_then_enter(prompt):
        time.sleep(2)  # the person ticks "I'm not a robot" in the browser
        return ""

    counts = _auto(tmp_path, monkeypatch, rows, store, keys=solve_then_enter)
    assert counts["prompts"] == 1 and counts["submitted"] == 1
    assert store.get(rows[0]["id"])["status"] == "applied"
