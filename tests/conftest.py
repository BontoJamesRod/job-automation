"""Shared fixtures: realistic API payloads for every source and a fake HTTP client (no network in tests)."""

from __future__ import annotations

from datetime import timedelta

import pytest
import requests

from jobpilot.util import utcnow


def iso(days_ago: float) -> str:
    return (utcnow() - timedelta(days=days_ago)).isoformat()


def epoch(days_ago: float, ms: bool = False) -> int:
    ts = (utcnow() - timedelta(days=days_ago)).timestamp()
    return int(ts * 1000) if ms else int(ts)


def greenhouse_payload():
    return {
        "jobs": [
            {
                "id": 4012345,
                "title": "Software Engineering Intern, Summer 2027",
                "company_name": "Figma",
                "absolute_url": "https://boards.greenhouse.io/figma/jobs/4012345?gh_src=abc123",
                "location": {"name": "San Francisco, CA"},
                "updated_at": iso(0.5),
                "first_published": iso(1),
                "content": "&lt;p&gt;Build tools with &lt;strong&gt;Python&lt;/strong&gt; and React.&lt;/p&gt;"
                "&lt;ul&gt;&lt;li&gt;SQL experience&lt;/li&gt;&lt;/ul&gt;",
                "departments": [{"id": 1, "name": "Engineering"}],
            },
            {
                "id": 4012346,
                "title": "Senior Software Engineer",
                "company_name": "Figma",
                "absolute_url": "https://boards.greenhouse.io/figma/jobs/4012346",
                "location": {"name": "New York, NY"},
                "updated_at": iso(2),
                "content": "",
                "departments": [],
            },
        ],
        "meta": {"total": 2},
    }


def lever_payload():
    return [
        {
            "id": "a1b2",
            "text": "Data Science Intern",
            "categories": {
                "commitment": "Intern",
                "location": "Denver, CO",
                "team": "Data",
                "allLocations": ["Denver, CO", "Remote"],
            },
            "workplaceType": "hybrid",
            "createdAt": epoch(3, ms=True),
            "descriptionPlain": "Work on machine learning models in Python.",
            "lists": [{"text": "Requirements", "content": "<li>SQL</li>"}],
            "additionalPlain": "We sponsor visas.",
            "hostedUrl": "https://jobs.lever.co/palantir/a1b2",
            "applyUrl": "https://jobs.lever.co/palantir/a1b2/apply",
            "salaryRange": {"currency": "USD", "interval": "per-hour-wage", "min": 40, "max": 55},
        }
    ]


def ashby_payload():
    return {
        "apiVersion": "1",
        "jobs": [
            {
                "id": "x1",
                "title": "Software Engineer, New Grad",
                "department": "Engineering",
                "team": "Platform",
                "employmentType": "FullTime",
                "location": "Remote - US",
                "secondaryLocations": [{"location": "New York, NY"}],
                "publishedAt": iso(5),
                "isListed": True,
                "isRemote": True,
                "jobUrl": "https://jobs.ashbyhq.com/ramp/x1",
                "applyUrl": "https://jobs.ashbyhq.com/ramp/x1/application",
                "descriptionPlain": "TypeScript and React across the stack.",
                "compensation": {"compensationTierSummary": "$150K - $180K"},
            },
            {
                "id": "x2",
                "title": "Hidden Intern",
                "isListed": False,
                "jobUrl": "https://jobs.ashbyhq.com/ramp/x2",
            },
        ],
    }


def workday_payload():
    return {
        "total": 2,
        "jobPostings": [
            {
                "title": "Hardware Engineering Intern",
                "externalPath": "/job/US-CA-Santa-Clara/Hardware-Engineering-Intern_JR1",
                "locationsText": "US, CA, Santa Clara",
                "postedOn": "Posted Yesterday",
                "bulletFields": ["JR1"],
            },
            {
                "title": "Software Intern - CUDA",
                "externalPath": "/job/US-TX-Austin/Software-Intern_JR2",
                "locationsText": "Austin, TX",
                "postedOn": "Posted 30+ Days Ago",
                "bulletFields": ["JR2"],
            },
        ],
    }


def simplify_payload():
    base = {"source": "Simplify", "company_url": "", "is_visible": True, "degrees": ["Bachelor's"]}
    return [
        {
            **base,
            "id": "s1",
            "company_name": "Micron Technology",
            "title": "Product Development AI Intern",
            "category": "AI/ML/Data",
            "active": True,
            "terms": ["Summer 2027"],
            "date_posted": epoch(1),
            "date_updated": epoch(1),
            "url": "https://micron.wd1.myworkdayjobs.com/External/job/Boise/AI-Intern_JR9?utm_source=Simplify&ref=Simplify",
            "locations": ["Boise, ID"],
            "sponsorship": "Other",
        },
        {
            **base,
            "id": "s2",
            "company_name": "Closed Co",
            "title": "Software Intern",
            "category": "Software",
            "active": False,
            "terms": ["Summer 2027"],
            "date_posted": epoch(1),
            "date_updated": epoch(1),
            "url": "https://example.com/closed",
            "locations": ["Austin, TX"],
            "sponsorship": "Other",
        },
        {
            **base,
            "id": "s3",
            "company_name": "Gov Contractor",
            "title": "Software Engineer Intern",
            "category": "Software",
            "active": True,
            "terms": ["Summer 2027"],
            "date_posted": epoch(2),
            "date_updated": epoch(2),
            "url": "https://example.com/gov",
            "locations": ["Arlington, VA"],
            "sponsorship": "U.S. Citizenship is Required",
        },
        {
            **base,
            "id": "s4",
            "company_name": "Bank",
            "title": "Quant Intern",
            "category": "Quant",
            "active": True,
            "terms": ["Fall 2026"],
            "date_posted": epoch(4),
            "date_updated": epoch(4),
            "url": "https://example.com/quant",
            "locations": ["London, UK"],
            "sponsorship": "Other",
        },
    ]


def remoteok_payload():
    return [
        {"last_updated": 1, "legal": "API terms..."},
        {
            "id": "9",
            "epoch": epoch(2),
            "date": iso(2),
            "company": "Acme",
            "position": "Junior Backend Engineer",
            "tags": ["python", "golang"],
            "description": "<p>Python APIs</p>",
            "location": "Worldwide",
            "salary_min": 60000,
            "salary_max": 80000,
            "url": "https://remoteok.com/remote-jobs/9",
            "apply_url": "https://remoteok.com/l/9",
        },
    ]


def remotive_payload():
    return {
        "job-count": 1,
        "jobs": [
            {
                "id": 7,
                "url": "https://remotive.com/remote-jobs/software-dev/intern-7",
                "title": "Frontend Intern",
                "company_name": "Remotely",
                "category": "Software Development",
                "tags": ["react"],
                "job_type": "internship",
                "publication_date": iso(1).split("+")[0],
                "candidate_required_location": "USA Only",
                "salary": "",
                "description": "<p>React and TypeScript.</p>",
            },
        ],
    }


def arbeitnow_payload():
    return {
        "data": [
            {
                "slug": "werkstudent-1",
                "company_name": "Berlin GmbH",
                "title": "Werkstudent Software (Intern)",
                "description": "<p>Java</p>",
                "remote": False,
                "url": "https://www.arbeitnow.com/jobs/werkstudent-1",
                "tags": ["IT"],
                "job_types": ["internship"],
                "location": "Berlin",
                "created_at": epoch(2),
            },
        ],
        "links": {"next": None},
    }


def adzuna_payload():
    return {
        "results": [
            {
                "id": "a9",
                "title": "Software Engineering Intern",
                "description": "Python and AWS.",
                "created": iso(1),
                "redirect_url": "https://www.adzuna.com/details/a9",
                "company": {"display_name": "Widgets Inc"},
                "location": {
                    "display_name": "Seattle, King County",
                    "area": ["US", "Washington", "King County", "Seattle"],
                },
                "salary_min": 50000,
                "salary_max": 70000,
                "contract_time": "full_time",
                "category": {"label": "IT Jobs"},
            },
        ]
    }


ROUTES = {
    "greenhouse.io/v1/boards/figma/": greenhouse_payload,
    "api.lever.co": lever_payload,
    "api.ashbyhq.com": ashby_payload,
    "myworkdayjobs.com": workday_payload,
    "raw.githubusercontent.com": simplify_payload,
    "remoteok.com": remoteok_payload,
    "remotive.com": remotive_payload,
    "arbeitnow.com": arbeitnow_payload,
    "api.adzuna.com": adzuna_payload,
}


class FakeResponse:
    def __init__(self, status: int = 404):
        self.status_code = status


class FakeHttp:
    """Stands in for jobpilot.http.Http. Unknown URLs raise a 404 like a missing job board."""

    def __init__(self, routes=None):
        self.routes = dict(ROUTES if routes is None else routes)
        self.gets: list[tuple[str, dict]] = []
        self.posts: list[tuple[str, dict]] = []
        self.patches: list[tuple[str, dict]] = []

    def _lookup(self, url):
        for key, payload in self.routes.items():
            if key in url:
                return payload() if callable(payload) else payload
        raise requests.HTTPError("404 Not Found", response=FakeResponse(404))

    def get_json(self, url, **kwargs):
        self.gets.append((url, kwargs))
        return self._lookup(url)

    def post_json(self, url, payload, **kwargs):
        self.posts.append((url, {"json": payload, **kwargs}))
        return self._lookup(url)

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        return FakeResponse(200)

    def patch(self, url, **kwargs):
        self.patches.append((url, kwargs))
        return FakeResponse(200)


@pytest.fixture
def http():
    return FakeHttp()


@pytest.fixture
def no_channels(monkeypatch):
    for var in (
        "DISCORD_WEBHOOK_URL",
        "SLACK_WEBHOOK_URL",
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "SMTP_HOST",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "EMAIL_ADDRESS",
        "EMAIL_APP_PASSWORD",
        "EMAIL_TO",
        "DASHBOARD_URL",
        "ADZUNA_APP_ID",
        "ADZUNA_APP_KEY",
        "GITHUB_ACTIONS",
        "GITHUB_TOKEN",
        "GITHUB_REPOSITORY",
        "GITHUB_REPOSITORY_OWNER",
        "NOTIFY_GITHUB",
    ):
        monkeypatch.delenv(var, raising=False)


ALL_SOURCES = {
    "greenhouse": {"enabled": True, "boards": {"figma": "Figma", "missing-board": ""}},
    "lever": {"enabled": True, "companies": ["palantir"]},
    "ashby": {"enabled": True, "boards": ["ramp"]},
    "workday": {
        "enabled": True,
        "search": ["intern"],
        "sites": [
            {"url": "https://nvidia.wd5.myworkdayjobs.com/en-US/NVIDIAExternalCareerSite", "name": "NVIDIA"}
        ],
    },
    "simplify": {"enabled": True, "repos": ["SimplifyJobs/Summer2027-Internships"]},
    "remoteok": {"enabled": True},
    "remotive": {"enabled": True, "search": "intern"},
    "arbeitnow": {"enabled": True, "max_pages": 1},
    "adzuna": {"enabled": True, "countries": ["us"], "queries": ["intern"], "max_pages": 1},
}


@pytest.fixture
def config(tmp_path):
    from jobpilot.config import DEFAULTS, _merge

    return _merge(
        DEFAULTS,
        {
            "search": {
                "title_keywords": ["intern", "internship", "new grad", "junior"],
                "exclude_title": ["senior"],
                "locations": ["US", "Remote"],
                "skills": ["python", "react", "sql", "machine learning"],
                "max_age_days": 20,
                "min_score": 3,
            },
            "sources": ALL_SOURCES,
            "report": {"output_dir": str(tmp_path / "site"), "keep_days": 3},
            "storage": {"path": str(tmp_path / "jobs.db")},
        },
    )
