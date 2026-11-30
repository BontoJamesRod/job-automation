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

    assert counts == {"opened": 2, "applied": 1}
    assert store.get(rows[0]["id"])["status"] == "applied"
    assert store.get(rows[1]["id"])["status"] == "new"
    letters = list((tmp_path / "applications").glob("*/cover_letter.txt"))
    assert letters and letters[0].read_text().startswith("Dear Hiring Team")
