"""Lever public postings API - https://github.com/lever/postings-api

Find a company's slug in its careers URL: jobs.lever.co/<company>
"""

from __future__ import annotations

from functools import partial

from jobpilot.models import Job
from jobpilot.sources.common import entries, pretty_company
from jobpilot.util import from_epoch

NAME = "lever"
API = {"us": "https://api.lever.co/v0/postings", "eu": "https://api.eu.lever.co/v0/postings"}


def tasks(cfg: dict, search: dict):
    for entry in entries(cfg.get("companies"), key="company"):
        yield f"lever/{entry['company']}", partial(fetch_company, entry)


def fetch_company(entry: dict, http) -> list[Job]:
    company = entry["company"]
    base = API.get(str(entry.get("region", "us")).lower(), API["us"])
    data = http.get_json(f"{base}/{company}", params={"mode": "json"})
    return [parse_posting(p, entry.get("name") or "", company) for p in data or []]


def _salary(rng: dict | None) -> str:
    if not rng or not (rng.get("min") or rng.get("max")):
        return ""
    cur = rng.get("currency", "")
    interval = (rng.get("interval") or "").replace("-", " ")
    return f"{cur} {rng.get('min', '?'):,}-{rng.get('max', '?'):,} {interval}".strip()


def parse_posting(p: dict, name: str, slug: str) -> Job:
    cats = p.get("categories") or {}
    locations = cats.get("allLocations") or ([cats["location"]] if cats.get("location") else [])
    description = p.get("descriptionPlain") or ""
    for block in p.get("lists") or []:
        description += f"\n{block.get('text', '')}"
    description += "\n" + (p.get("additionalPlain") or "")
    try:
        salary = _salary(p.get("salaryRange"))
    except (TypeError, ValueError):
        salary = ""
    return Job(
        source=NAME,
        company=name or pretty_company(slug),
        title=p.get("text", ""),
        url=p.get("hostedUrl", ""),
        apply_url=p.get("applyUrl", ""),
        location="; ".join(locations),
        remote=(p.get("workplaceType") or "").lower() == "remote",
        posted_at=from_epoch(p.get("createdAt")),
        description=description.strip()[:8000],
        job_type=cats.get("commitment", ""),
        salary=salary,
        tags=[t for t in (cats.get("team"), cats.get("department")) if t],
    )
