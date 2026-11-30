from datetime import timedelta

import pytest

from jobpilot.matching import Matcher
from jobpilot.models import Job, canonical_url
from jobpilot.util import from_epoch, from_iso, html_to_text, keyword_pattern, utcnow


def job(title="Software Engineering Intern", location="Austin, TX", days=1, **kw):
    return Job(
        source="test",
        company=kw.pop("company", "Acme"),
        title=title,
        url=kw.pop("url", f"https://x.com/{title}/{location}"),
        location=location,
        posted_at=utcnow() - timedelta(days=days) if days is not None else None,
        **kw,
    )


SEARCH = {
    "title_keywords": ["intern", "internship", "new grad", "co-op"],
    "exclude_title": ["senior", "sr", "lead"],
    "locations": ["US", "Remote"],
    "allow_remote": True,
    "skills": ["python", "machine learning", "c++"],
    "max_age_days": 30,
    "min_score": 3,
}


@pytest.mark.parametrize(
    "keyword,text,hit",
    [
        ("intern", "Software Intern", True),
        ("intern", "Interns - Summer", True),
        ("intern", "Internal Tools Engineer", False),
        ("intern", "International Sales", False),
        ("new grad", "Software Engineer, New-Grad 2027", True),
        ("new grad", "NewGrad SWE", True),
        ("co-op", "Co-op Engineer", True),
        ("c++", "C++ Developer", True),
        ("sr", "Sr. Engineer", True),
        ("sr", "SRE Intern", False),
        ("lead", "Leadership Program Intern", False),
        ("re:\\bSWE\\b", "SWE Intern", True),
    ],
)
def test_keyword_pattern(keyword, text, hit):
    assert bool(keyword_pattern(keyword).search(text)) is hit


def test_keeps_and_scores_a_good_match():
    m = Matcher(SEARCH)
    v = m.evaluate(job("Machine Learning Intern", description="We use Python daily."))
    assert v.keep
    # 3 title + 3 skill in title + 1 skill in description + 1 location + 2 fresh
    assert v.score == 10
    assert "skills: machine learning, python" in v.reasons


@pytest.mark.parametrize(
    "the_job,reason",
    [
        (job("Software Engineer"), "title"),
        (job("Senior Software Intern"), "title excludes 'senior'"),
        (job(location="Berlin, Germany"), "location"),
        (job(days=45), "too old"),
        (job(url=""), "missing title/url"),
    ],
)
def test_rejections(the_job, reason):
    v = Matcher(SEARCH).evaluate(the_job)
    assert not v.keep and v.rejected_by == reason


def test_location_rules():
    m = Matcher(SEARCH)
    assert m.evaluate(job(location="Remote - Worldwide")).keep  # remote allowed
    assert m.evaluate(job(location="")).keep  # unknown location kept
    assert m.evaluate(job(location="New York, NY; London, UK")).keep  # any location matching is enough
    assert not m.evaluate(job(location="Bengaluru, India")).keep
    assert (
        not Matcher({**SEARCH, "allow_remote": False, "locations": ["US"]})
        .evaluate(job(location="Remote, Europe"))
        .keep
    )
    assert Matcher({**SEARCH, "locations": ["Toronto"]}).evaluate(job(location="Toronto, ON")).keep
    assert Matcher({**SEARCH, "locations": ["Canada"]}).evaluate(job(location="Waterloo, ON")).keep


def test_unknown_date_is_kept_without_bonus():
    v = Matcher(SEARCH).evaluate(job(days=None))
    assert v.keep and not any("posted" in r for r in v.reasons)


def test_sponsorship_filter():
    m = Matcher({**SEARCH, "needs_sponsorship": True})
    assert not m.evaluate(job(extras={"sponsorship": "U.S. Citizenship is Required"})).keep
    assert not m.evaluate(job(description="We are unable to provide visa sponsorship for this role.")).keep
    assert not m.evaluate(job(description="Must be a U.S. citizen.")).keep
    good = m.evaluate(job(extras={"sponsorship": "Offers Sponsorship"}))
    assert good.keep and "offers sponsorship" in good.reasons
    assert Matcher(SEARCH).evaluate(job(extras={"sponsorship": "U.S. Citizenship is Required"})).keep


def test_min_score_and_preferences():
    strict = Matcher({**SEARCH, "min_score": 8})
    assert not strict.evaluate(job("Marketing Intern")).keep
    assert strict.evaluate(job("Python Intern")).keep
    preferred = Matcher({**SEARCH, "preferred_companies": ["acme"]}).evaluate(job())
    assert "preferred company" in preferred.reasons
    assert not Matcher({**SEARCH, "exclude_companies": ["ACME"]}).evaluate(job()).keep
    assert (
        not Matcher({**SEARCH, "exclude_keywords": ["clearance"]})
        .evaluate(job(description="Secret clearance"))
        .keep
    )


def test_apply_dedupes_and_sorts():
    jobs = [
        job("Marketing Intern", url="https://x.com/1"),
        job("Python Intern", url="https://x.com/2"),
        job("Python Intern", url="https://x.com/2?utm_source=feed"),  # same URL
        job("Python Intern", url="https://mirror.com/2"),  # same company/title/location
        job("Senior Engineer", url="https://x.com/3"),
    ]
    kept, rejected = Matcher(SEARCH).apply(jobs)
    assert [j.title for j in kept] == ["Python Intern", "Marketing Intern"]
    assert rejected == {"duplicate": 2, "title": 1}


def test_helpers():
    assert (
        canonical_url("HTTPS://Jobs.Example.com/a/?utm_source=x&id=5#frag")
        == "https://jobs.example.com/a?id=5"
    )
    assert (
        html_to_text("&lt;p&gt;Hello&lt;/p&gt;&lt;ul&gt;&lt;li&gt;World &amp;amp; more&lt;/li&gt;&lt;/ul&gt;")
        == "Hello\nWorld & more"
    )
    assert from_epoch(1_700_000_000_000) == from_epoch(1_700_000_000)
    assert from_iso("2026-11-01T10:00:00Z").tzinfo is not None
    assert from_iso("2026-11-01T10:00:00.1234567+02:00") is not None
    assert from_iso("garbage") is None
    assert job(location="Remote, US").remote


def test_field_keywords_require_the_kind_of_work():
    m = Matcher({**SEARCH, "field_keywords": ["engineer", "firmware", "hardware", "data"]})
    assert m.evaluate(job("Firmware Intern")).keep
    assert m.evaluate(job("Hardware Engineering Intern")).keep
    assert not m.evaluate(job("Engineering Program Intern")).keep  # "engineering" is not "engineer"
    assert not m.evaluate(job("Impact Assessment and Reporting Intern")).keep
    assert m.evaluate(job("Impact Assessment and Reporting Intern")).rejected_by == "field"
    assert Matcher(SEARCH).evaluate(job("Impact Assessment and Reporting Intern")).keep  # no field list
