"""Arbeitnow public job board API (mostly Europe / Germany) - https://www.arbeitnow.com/api"""

from __future__ import annotations

from jobpilot.models import Job
from jobpilot.util import from_epoch, html_to_text

NAME = "arbeitnow"
API = "https://www.arbeitnow.com/api/job-board-api"


def tasks(cfg: dict, search: dict):
    max_pages = int(cfg.get("max_pages", 3))

    def fetch(http) -> list[Job]:
        jobs: list[Job] = []
        for page in range(1, max_pages + 1):
            data = http.get_json(API, params={"page": page}) or {}
            batch = data.get("data") or []
            jobs.extend(parse_item(j) for j in batch)
            if not batch or not (data.get("links") or {}).get("next"):
                break
        return jobs

    yield "arbeitnow", fetch


def parse_item(j: dict) -> Job:
    return Job(
        source=NAME,
        company=j.get("company_name", ""),
        title=j.get("title", ""),
        url=j.get("url", ""),
        location=j.get("location", ""),
        remote=bool(j.get("remote")),
        posted_at=from_epoch(j.get("created_at")),
        description=html_to_text(j.get("description")),
        job_type=", ".join(j.get("job_types") or []),
        tags=list(j.get("tags") or []),
    )
