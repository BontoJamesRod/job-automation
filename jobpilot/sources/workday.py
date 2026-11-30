"""Workday career sites (used by NVIDIA, Micron, Intel, Salesforce, banks, ...).

Uses the same JSON endpoint the career site's own search box calls. Give the public career site URL,
e.g. https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite
"""

from __future__ import annotations

import re
from functools import partial
from urllib.parse import urlsplit

from jobpilot.models import Job
from jobpilot.sources.common import as_list, pretty_company
from jobpilot.util import days_ago

NAME = "workday"
PAGE_SIZE = 20  # Workday rejects larger pages
_LOCALE = re.compile(r"^[a-z]{2}-[A-Z]{2}$", re.I)


def parse_site(url: str) -> tuple[str, str, str]:
    """Return (base, tenant, site) for a Workday career-site URL."""
    parts = urlsplit(url.strip())
    if "myworkdayjobs.com" not in parts.netloc:
        raise ValueError(f"Not a Workday career site URL: {url}")
    segments = [s for s in parts.path.split("/") if s and not _LOCALE.match(s)]
    if not segments:
        raise ValueError(f"Workday URL is missing the site name (…myworkdayjobs.com/<site>): {url}")
    tenant = parts.netloc.split(".")[0]
    return f"{parts.scheme or 'https'}://{parts.netloc}", tenant, segments[0]


def tasks(cfg: dict, search: dict):
    terms = as_list(cfg.get("search")) or ["intern"]
    max_pages = int(cfg.get("max_pages", 3))
    for site in as_list(cfg.get("sites")):
        site = {"url": site} if isinstance(site, str) else site
        if site.get("url"):
            yield f"workday/{site['url']}", partial(fetch_site, site, terms, max_pages)


def fetch_site(site: dict, terms: list[str], max_pages: int, http) -> list[Job]:
    base, tenant, name = parse_site(site["url"])
    endpoint = f"{base}/wday/cxs/{tenant}/{name}/jobs"
    company = site.get("name") or pretty_company(tenant)
    seen: dict[str, Job] = {}
    for term in terms:
        total = None
        for page in range(max_pages):
            payload = {
                "appliedFacets": {},
                "limit": PAGE_SIZE,
                "offset": page * PAGE_SIZE,
                "searchText": term,
            }
            data = http.post_json(endpoint, payload, headers={"Content-Type": "application/json"}) or {}
            postings = data.get("jobPostings") or []
            if total is None:
                total = data.get("total") or 0
            for p in postings:
                path = p.get("externalPath")
                if path and path not in seen:
                    seen[path] = parse_posting(p, base, name, company)
            if len(postings) < PAGE_SIZE or (page + 1) * PAGE_SIZE >= (total or 0):
                break
    return list(seen.values())


def posted_on(text: str | None):
    """ "Posted Today" / "Posted Yesterday" / "Posted 3 Days Ago" / "Posted 30+ Days Ago" -> datetime."""
    text = (text or "").lower()
    if "today" in text:
        return days_ago(0)
    if "yesterday" in text:
        return days_ago(1)
    m = re.search(r"(\d+)\+?\s*day", text)
    return days_ago(int(m.group(1))) if m else None


def parse_posting(p: dict, base: str, site: str, company: str) -> Job:
    return Job(
        source=NAME,
        company=company,
        title=p.get("title", ""),
        url=f"{base}/{site}{p.get('externalPath', '')}",
        location=p.get("locationsText", ""),
        posted_at=posted_on(p.get("postedOn")),
        extras={"req_id": (p.get("bulletFields") or [""])[0]},
    )
