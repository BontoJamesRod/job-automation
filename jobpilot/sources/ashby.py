"""Ashby public job posting API - https://developers.ashbyhq.com/docs/public-job-posting-api

Find a company's board name in its careers URL: jobs.ashbyhq.com/<board>
"""

from __future__ import annotations

from functools import partial
from urllib.parse import quote

from jobpilot.models import Job
from jobpilot.sources.common import entries, pretty_company
from jobpilot.util import from_iso, html_to_text

NAME = "ashby"
API = "https://api.ashbyhq.com/posting-api/job-board"


def tasks(cfg: dict, search: dict):
    for entry in entries(cfg.get("boards")):
        yield f"ashby/{entry['token']}", partial(fetch_board, entry)


def fetch_board(entry: dict, http) -> list[Job]:
    token = entry["token"]
    data = http.get_json(f"{API}/{quote(token)}", params={"includeCompensation": "true"})
    return [
        parse_job(j, entry.get("name") or "", token)
        for j in (data or {}).get("jobs", [])
        if j.get("isListed", True)
    ]


def parse_job(j: dict, name: str, token: str) -> Job:
    locations = [j.get("location") or ""] + [
        s.get("location", "") for s in j.get("secondaryLocations") or [] if isinstance(s, dict)
    ]
    comp = j.get("compensation") or {}
    return Job(
        source=NAME,
        company=name or pretty_company(token),
        title=j.get("title", ""),
        url=j.get("jobUrl", ""),
        apply_url=j.get("applyUrl", ""),
        location="; ".join(loc for loc in locations if loc),
        remote=bool(j.get("isRemote")) or (j.get("workplaceType") or "").lower() == "remote",
        posted_at=from_iso(j.get("publishedAt")),
        description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml")),
        job_type=j.get("employmentType", ""),
        salary=comp.get("compensationTierSummary") or comp.get("scrapeableCompensationSalarySummary") or "",
        tags=[t for t in (j.get("department"), j.get("team")) if t],
    )
