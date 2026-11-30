"""Adzuna job search API (aggregates many boards in ~20 countries) - https://developer.adzuna.com

Needs a free key: set ADZUNA_APP_ID and ADZUNA_APP_KEY (GitHub secrets or environment).
"""

from __future__ import annotations

import logging
import os
from functools import partial

from jobpilot.models import Job
from jobpilot.sources.common import as_list
from jobpilot.util import from_iso

NAME = "adzuna"
API = "https://api.adzuna.com/v1/api/jobs/{country}/search/{page}"
log = logging.getLogger(__name__)


def tasks(cfg: dict, search: dict):
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        log.warning("adzuna is enabled but ADZUNA_APP_ID / ADZUNA_APP_KEY are not set - skipping it")
        return
    max_days = int(search.get("max_age_days") or 30)
    for country in as_list(cfg.get("countries")) or ["us"]:
        for query in as_list(cfg.get("queries")) or ["intern"]:
            params = {
                "app_id": app_id,
                "app_key": app_key,
                "what": query,
                "results_per_page": 50,
                "max_days_old": max_days,
                "sort_by": "date",
            }
            if cfg.get("where"):
                params["where"] = cfg["where"]
            yield f"adzuna/{country}/{query}", partial(fetch, country, params, int(cfg.get("max_pages", 2)))


def fetch(country: str, params: dict, max_pages: int, http) -> list[Job]:
    jobs: list[Job] = []
    for page in range(1, max_pages + 1):
        data = http.get_json(API.format(country=country.lower(), page=page), params=params) or {}
        results = data.get("results") or []
        jobs.extend(parse_item(r) for r in results)
        if len(results) < params["results_per_page"]:
            break
    return jobs


def parse_item(r: dict) -> Job:
    lo, hi = r.get("salary_min"), r.get("salary_max")
    loc = r.get("location") or {}
    area = loc.get("area") or []
    # Adzuna says "Seattle, King County"; append the country code so location filters like "US" work.
    location = loc.get("display_name", "")
    if area and area[0] and not location.endswith(area[0]):
        location = f"{location}, {area[0]}" if location else area[0]
    return Job(
        source=NAME,
        company=(r.get("company") or {}).get("display_name", ""),
        title=r.get("title", ""),
        url=r.get("redirect_url", ""),
        location=location,
        posted_at=from_iso(r.get("created")),
        description=r.get("description", ""),
        job_type=" ".join(x for x in (r.get("contract_time"), r.get("contract_type")) if x).replace("_", " "),
        salary=f"{int(lo):,}-{int(hi):,}" if lo and hi else "",
        tags=[(r.get("category") or {}).get("label", "")] if r.get("category") else [],
    )
