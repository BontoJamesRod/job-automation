"""Remotive public API - https://remotive.com/api-documentation

Remotive asks clients to call the API at most about 4 times a day; the default GitHub Actions schedule
(every 6 hours, one search) stays within that. Credit Remotive as the source when sharing listings.
"""

from __future__ import annotations

from jobpilot.models import Job
from jobpilot.util import from_iso, html_to_text

NAME = "remotive"
API = "https://remotive.com/api/remote-jobs"


def tasks(cfg: dict, search: dict):
    params = {"limit": int(cfg.get("limit", 300))}
    if cfg.get("search"):
        params["search"] = cfg["search"]
    if cfg.get("category"):
        params["category"] = cfg["category"]

    def fetch(http) -> list[Job]:
        data = http.get_json(API, params=params) or {}
        return [parse_item(j) for j in data.get("jobs", [])]

    yield f"remotive/{params.get('search', 'all')}", fetch


def parse_item(j: dict) -> Job:
    return Job(
        source=NAME,
        company=j.get("company_name", ""),
        title=j.get("title", ""),
        url=j.get("url", ""),
        location=j.get("candidate_required_location") or "Remote",
        remote=True,
        posted_at=from_iso(j.get("publication_date")),
        description=html_to_text(j.get("description")),
        job_type=(j.get("job_type") or "").replace("_", " "),
        salary=j.get("salary") or "",
        tags=list(j.get("tags") or []) + ([j["category"]] if j.get("category") else []),
    )
