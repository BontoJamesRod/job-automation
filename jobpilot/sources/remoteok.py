"""Remote OK public API - https://remoteok.com/api

Their terms ask you to link back to Remote OK and credit them as the source; the dashboard links each
job to its Remote OK page and shows the source name.
"""

from __future__ import annotations

from jobpilot.models import Job
from jobpilot.util import from_epoch, from_iso, html_to_text

NAME = "remoteok"
API = "https://remoteok.com/api"


def tasks(cfg: dict, search: dict):
    yield "remoteok", fetch


def fetch(http) -> list[Job]:
    data = http.get_json(API) or []
    return [parse_item(item) for item in data if isinstance(item, dict) and item.get("position")]


def parse_item(item: dict) -> Job:
    lo, hi = item.get("salary_min") or 0, item.get("salary_max") or 0
    return Job(
        source=NAME,
        company=item.get("company", ""),
        title=item.get("position", ""),
        url=item.get("url", ""),
        apply_url=item.get("apply_url", ""),
        location=item.get("location") or "Remote",
        remote=True,
        posted_at=from_iso(item.get("date")) or from_epoch(item.get("epoch")),
        description=html_to_text(item.get("description")),
        salary=f"USD {lo:,}-{hi:,}" if lo and hi else "",
        tags=list(item.get("tags") or []),
    )
