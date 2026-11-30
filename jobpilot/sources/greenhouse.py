"""Greenhouse public job board API - https://developers.greenhouse.io/job-board.html

Find a company's board token in its careers URL: job-boards.greenhouse.io/<token>
"""

from __future__ import annotations

from functools import partial

from jobpilot.models import Job
from jobpilot.sources.common import entries, pretty_company
from jobpilot.util import from_iso, html_to_text

NAME = "greenhouse"
API = {
    "us": "https://boards-api.greenhouse.io/v1/boards",
    "eu": "https://boards-api.eu.greenhouse.io/v1/boards",
}


def tasks(cfg: dict, search: dict):
    for entry in entries(cfg.get("boards")):
        yield f"greenhouse/{entry['token']}", partial(fetch_board, entry)


def fetch_board(entry: dict, http) -> list[Job]:
    token = entry["token"]
    base = API.get(str(entry.get("region", "us")).lower(), API["us"])
    data = http.get_json(f"{base}/{token}/jobs", params={"content": "true"})
    return [parse_job(j, entry.get("name") or "", token) for j in data.get("jobs", [])] if data else []


def parse_job(j: dict, name: str, token: str) -> Job:
    location = (j.get("location") or {}).get("name", "")
    departments = [d.get("name", "") for d in j.get("departments") or [] if d.get("name")]
    return Job(
        source=NAME,
        company=name or j.get("company_name") or pretty_company(token),
        title=j.get("title", ""),
        url=j.get("absolute_url", ""),
        location=location,
        posted_at=from_iso(j.get("first_published") or j.get("updated_at")),
        description=html_to_text(j.get("content")),
        tags=departments,
        extras={"greenhouse_id": j.get("id"), "board": token},
    )
