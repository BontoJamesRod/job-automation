"""Autofill tests run a real headless Chromium against local copies of typical ATS forms."""

from pathlib import Path

import pytest
import yaml

from jobpilot.autofill import application_url, build_answers, compile_custom, fill_page, pick_option

FORMS = Path(__file__).parent / "fixtures" / "forms"
PROFILE = yaml.safe_load((Path(__file__).parents[1] / "profile.example.yaml").read_text())


@pytest.mark.parametrize(
    "options,answer,expected",
    [
        (["Select...", "Yes", "No"], "Yes", 1),
        (["Select...", "Yes", "No"], "No", 2),
        (["Yes, I am authorized", "No, I am not"], "No", 1),
        (["Male", "Female", "Decline To Self Identify"], "Decline", 2),
        (
            ["I am a protected veteran", "I am not a protected veteran", "I don't wish to answer"],
            "Decline",
            2,
        ),
        (["Not a veteran", "Veteran"], "No", None),  # "Not ..." must not count as "No"
        (["Bachelor's", "Master's", "PhD"], "Master's", 1),
        (["LinkedIn", "Company website", "Referral"], "company website", 1),
        (["A", "B"], "", None),
    ],
)
def test_pick_option(options, answer, expected):
    assert pick_option(options, answer) == expected


def test_answers_from_profile():
    a = build_answers({**PROFILE, "needs_sponsorship": True, "eeo": {"gender": "Female"}})
    assert a["full_name"] == "Ada Lovelace"
    assert (
        a["sponsorship"] == "Yes" and a["auth_without_sponsorship"] == "No" and a["work_authorized"] == "Yes"
    )
    assert a["gender"] == "Female" and a["race"] == "Decline"
    assert a["website"] == PROFILE["github"]  # falls back to GitHub


def test_application_url():
    assert application_url("https://jobs.lever.co/acme/123") == "https://jobs.lever.co/acme/123/apply"
    assert application_url("https://jobs.lever.co/acme/123/apply") == "https://jobs.lever.co/acme/123/apply"
    assert (
        application_url("https://jobs.ashbyhq.com/acme/abc")
        == "https://jobs.ashbyhq.com/acme/abc/application"
    )
    assert (
        application_url("https://job-boards.greenhouse.io/acme/jobs/1")
        == "https://job-boards.greenhouse.io/acme/jobs/1"
    )


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:  # browser not installed
            pytest.skip(f"Chromium not available: {exc}")
        yield b
        b.close()


@pytest.fixture
def resume(tmp_path):
    path = tmp_path / "resume.pdf"
    path.write_bytes(b"%PDF-1.4 test")
    return str(path)


def _values(page):
    return {
        (el[0]): el[1]
        for el in page.evaluate(
            """() => [...document.querySelectorAll('input,select,textarea')].map(e => [
                 (e.name || e.id) + (e.type === 'radio' || e.type === 'checkbox' ? '=' + e.value : ''),
                 e.type === 'radio' || e.type === 'checkbox' ? e.checked
                   : e.type === 'file' ? (e.files.length ? e.files[0].name : '')
                   : e.tagName === 'SELECT' ? e.options[e.selectedIndex].text : e.value])"""
        )
    }


def _fill(page, resume, ai=None):
    return fill_page(
        page,
        build_answers(PROFILE),
        custom=compile_custom(PROFILE),
        resume=resume,
        cover_letter_text=lambda: "Dear Hiring Team, I am excited...",
        cover_letter_file=lambda: resume,
        ai_answer=ai,
    )


def test_greenhouse_style_form(browser, resume):
    page = browser.new_page()
    page.goto((FORMS / "greenhouse_like.html").as_uri())
    asked = []
    report = _fill(page, resume, ai=lambda q, words: asked.append(q) or "Because Acme's tools are great.")
    v = _values(page)
    assert v["first_name"] == "Ada" and v["last_name"] == "Lovelace" and v["email"] == "ada@example.com"
    assert v["resume"] == "resume.pdf"
    assert v["question_1"].startswith("https://www.linkedin.com/")
    assert v["question_3"] == "Prefilled University"  # never overwrites
    assert v["question_4"] == "Because Acme's tools are great."  # AI drafted
    assert asked == ["Why do you want to work at Acme?"]
    assert v["question_5"] == "Yes" and v["question_6"] == "No"  # authorized / no sponsorship
    assert v["question_7"] == "May 2027"
    assert v["hear_value"] == "Company website"  # react-select style combobox
    assert v["gender"] == "Decline To Self Identify" and v["veteran"] == "I don't wish to answer"
    assert v["consent=on"] is False  # consent is left for the human
    assert any("privacy policy" in q for q in report.attention)
    assert report.drafted == ["Why do you want to work at Acme?"]
    assert page.evaluate("[window.submitted, window.submitClicked]") == [None, None]


def test_lever_style_form(browser, resume):
    page = browser.new_page()
    page.goto((FORMS / "lever_like.html").as_uri())
    report = _fill(page, resume)  # no AI
    v = _values(page)
    assert v["name"] == "Ada Lovelace" and v["email"] == "ada@example.com"
    assert v["resume"] == "resume.pdf"
    assert v["urls[GitHub]"] == PROFILE["github"]
    assert v["org"] == ""  # no current company in profile
    assert v["cards[abc][field0]=Yes"] is True  # authorized without sponsorship
    assert v["cards[abc][field1]=No"] is True  # custom answer from profile
    assert v["cards[abc][field2]=Python"] is False  # unanswered checkbox group untouched
    assert v["comments"].startswith("Dear Hiring Team")  # Lever's cover-letter box
    assert v["eeo[gender]"] == "Decline to self-identify"
    assert report.attention == []
    assert page.evaluate("window.submitted") is None


def test_form_inside_iframe(browser, resume, tmp_path):
    host = tmp_path / "careers.html"
    host.write_text(
        f'<h1>Careers</h1><iframe id="grnhse_iframe" src="{(FORMS / "greenhouse_like.html").as_uri()}" width="800" height="2000"></iframe>'
    )
    page = browser.new_page()
    page.goto(host.as_uri())
    page.wait_for_load_state("load")
    report = _fill(page, resume)
    frame = page.frame_locator("#grnhse_iframe")
    assert frame.locator("#first_name").input_value() == "Ada"
    assert ("Email", "ada@example.com") in report.filled


def test_refill_is_idempotent(browser, resume):
    page = browser.new_page()
    page.goto((FORMS / "lever_like.html").as_uri())
    _fill(page, resume)
    second = _fill(page, resume)
    assert second.filled == [] and second.uploaded == []


@pytest.mark.parametrize(
    "text,hit",
    [
        ("Submit application", True),
        ("Submit Application", True),
        ("Submit", True),
        ("Submit your application", True),
        ("Send application", True),
        ("Apply", False),
        ("Search jobs", False),
    ],
)
def test_submit_button_names(text, hit):
    from jobpilot.autofill import SUBMIT_RX

    assert bool(SUBMIT_RX.search(text)) is hit


@pytest.mark.parametrize(
    "text,hit",
    [
        ("Thank you for applying!", True),
        ("Your application has been submitted.", True),
        ("We have received your application", True),
        ("Application submitted! Thanks for applying to Acme.", True),
        ("Thank you for your interest in Acme. We're hiring engineers.", False),
        ("Submit your application below", False),
    ],
)
def test_confirmation_text(text, hit):
    from jobpilot.autofill import CONFIRM_RX

    assert bool(CONFIRM_RX.search(text)) is hit
