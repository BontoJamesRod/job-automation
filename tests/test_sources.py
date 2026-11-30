import pytest

from jobpilot.sources import SOURCES, describe_error, fetch_all, greenhouse, lever, workday
from tests.conftest import ALL_SOURCES, FakeHttp


def _by_source(jobs):
    out = {}
    for j in jobs:
        out.setdefault(j.source, []).append(j)
    return out


def test_fetch_all_covers_every_source(http, monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    jobs, stats = fetch_all(ALL_SOURCES, {"max_age_days": 30}, http)
    assert set(stats) == set(SOURCES)
    found = _by_source(jobs)
    assert set(found) == set(SOURCES)
    # The missing greenhouse board fails on its own without stopping the rest.
    assert stats["greenhouse"].errors and "404" in stats["greenhouse"].errors[0]
    assert stats["greenhouse"].fetched == 2


def test_adzuna_is_skipped_without_keys(http, no_channels):
    jobs, stats = fetch_all({"adzuna": {"enabled": True}}, {}, http)
    assert jobs == [] and "adzuna" not in stats


def test_disabled_sources_are_not_called(http):
    jobs, stats = fetch_all({"greenhouse": {"enabled": False, "boards": ["figma"]}}, {}, http)
    assert jobs == [] and http.gets == []


def test_greenhouse_parsing(http):
    jobs = greenhouse.fetch_board({"token": "figma", "name": ""}, http)
    intern = jobs[0]
    assert intern.company == "Figma"
    assert intern.url == "https://boards.greenhouse.io/figma/jobs/4012345"  # tracking param stripped
    assert "Python" in intern.description and "&lt;" not in intern.description
    assert intern.location == "San Francisco, CA" and intern.tags == ["Engineering"]
    assert intern.posted_at is not None
    assert http.gets[0][1]["params"] == {"content": "true"}


def test_greenhouse_eu_region(http):
    greenhouse.fetch_board({"token": "figma", "region": "eu"}, http)
    assert http.gets[0][0].startswith("https://boards-api.eu.greenhouse.io/")


def test_lever_parsing(http):
    [job] = lever.fetch_company({"company": "palantir", "name": "Palantir"}, http)
    assert job.title == "Data Science Intern"
    assert job.location == "Denver, CO; Remote" and job.remote
    assert job.apply_url.endswith("/apply")
    assert job.salary == "USD 40-55 per hour wage"
    assert "Requirements" in job.description


def test_ashby_skips_unlisted(http):
    from jobpilot.sources import ashby

    jobs = ashby.fetch_board({"token": "ramp", "name": "Ramp"}, http)
    assert [j.title for j in jobs] == ["Software Engineer, New Grad"]
    assert jobs[0].remote and jobs[0].salary == "$150K - $180K"
    assert jobs[0].location == "Remote - US; New York, NY"


@pytest.mark.parametrize(
    "url,expected",
    [
        (
            "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite",
            ("https://nvidia.wd5.myworkdayjobs.com", "nvidia", "NVIDIAExternalCareerSite"),
        ),
        (
            "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite/",
            ("https://nvidia.wd5.myworkdayjobs.com", "nvidia", "NVIDIAExternalCareerSite"),
        ),
        (
            "https://micron.wd1.myworkdayjobs.com/External?q=intern",
            ("https://micron.wd1.myworkdayjobs.com", "micron", "External"),
        ),
    ],
)
def test_workday_url_parsing(url, expected):
    assert workday.parse_site(url) == expected


def test_workday_rejects_other_hosts():
    with pytest.raises(ValueError):
        workday.parse_site("https://example.com/careers")


def test_workday_fetch(http):
    jobs = workday.fetch_site(
        {"url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite"}, ["intern"], 3, http
    )
    assert len(jobs) == 2
    assert (
        jobs[0].url
        == "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/US-CA-Santa-Clara/Hardware-Engineering-Intern_JR1"
    )
    assert round(jobs[0].age_days()) == 1 and round(jobs[1].age_days()) == 30
    url, kwargs = http.posts[0]
    assert url == "https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs"
    assert kwargs["json"]["searchText"] == "intern" and kwargs["json"]["limit"] == 20
    assert len(http.posts) == 1  # total=2 -> no second page


def test_workday_paginates():
    page = {
        "total": 45,
        "jobPostings": [
            {"title": f"Intern {i}", "externalPath": f"/job/x/{i}", "postedOn": "Posted Today"}
            for i in range(20)
        ],
    }
    pages = iter(
        [
            page,
            {
                "total": 0,
                "jobPostings": [
                    {"title": f"Intern {i}", "externalPath": f"/job/x/{i}"} for i in range(20, 40)
                ],
            },
            {"total": 0, "jobPostings": [{"title": "Intern 40", "externalPath": "/job/x/40"}]},
        ]
    )
    http = FakeHttp({"myworkdayjobs.com": lambda: next(pages)})
    jobs = workday.fetch_site({"url": "https://acme.wd1.myworkdayjobs.com/Careers"}, ["intern"], 5, http)
    assert len(jobs) == 41 and len(http.posts) == 3


def test_simplify_filters(http):
    from jobpilot.sources import simplify

    jobs = simplify.fetch_list("https://raw.githubusercontent.com/x", "Internship", set(), set(), http)
    assert [j.company for j in jobs] == [
        "Micron Technology",
        "Gov Contractor",
        "Bank",
    ]  # inactive one dropped
    assert jobs[0].url.endswith("AI-Intern_JR9")  # utm/ref stripped
    assert jobs[0].job_type == "Internship" and jobs[0].extras["terms"] == ["Summer 2027"]

    only_quant = simplify.fetch_list(
        "https://raw.githubusercontent.com/x", "Internship", {"quant"}, set(), http
    )
    assert [j.company for j in only_quant] == ["Bank"]
    summer = simplify.fetch_list(
        "https://raw.githubusercontent.com/x", "Internship", set(), {"summer 2027"}, http
    )
    assert "Bank" not in [j.company for j in summer]


def test_remote_boards(http):
    from jobpilot.sources import remoteok, remotive

    [ok] = remoteok.fetch(http)  # legal notice entry skipped
    assert ok.remote and ok.salary == "USD 60,000-80,000" and ok.tags == ["python", "golang"]
    [task] = list(remotive.tasks({"search": "intern"}, {}))
    [rj] = task[1](http)
    assert rj.remote and rj.job_type == "internship" and rj.posted_at is not None


def test_describe_error_is_short():
    import requests

    from tests.conftest import FakeResponse

    assert describe_error(requests.HTTPError(response=FakeResponse(404))).startswith("HTTP 404 - board")
    assert (
        describe_error(requests.ConnectionError("long proxy text"))
        == "could not connect (network, DNS or proxy)"
    )


def test_describe_error_explains_429_refusals():
    import requests

    blocked = requests.exceptions.RetryError(
        "Max retries exceeded (Caused by ResponseError('too many 429 error responses'))"
    )
    assert describe_error(blocked).startswith("HTTP 429 - the site is refusing")
    assert describe_error(requests.exceptions.RetryError("500")) == "gave up after repeated server errors"


def test_entries_accept_every_config_shape():
    from jobpilot.sources.common import entries

    assert entries(["a"]) == [{"token": "a", "name": ""}]
    assert entries({"a": "A"}) == [{"name": "A", "token": "a"}]
    assert entries({"c": {"name": "C", "region": "eu"}}, key="company") == [
        {"name": "C", "region": "eu", "company": "c"}
    ]
    assert entries({"d": None}) == [{"name": "", "token": "d"}]


def test_lever_eu_region(http):
    from jobpilot.sources.common import entries

    http.routes["api.eu.lever.co"] = http.routes["api.lever.co"]
    [entry] = entries({"cirrus": {"name": "Cirrus Logic", "region": "eu"}}, key="company")
    [job] = lever.fetch_company(entry, http)
    assert http.gets[0][0] == "https://api.eu.lever.co/v0/postings/cirrus"
    assert job.company == "Cirrus Logic"
