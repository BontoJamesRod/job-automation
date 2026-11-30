"""Community-maintained internship / new-grad lists on GitHub (SimplifyJobs format).

Each repo publishes a machine-readable `.github/scripts/listings.json` with thousands of roles,
updated many times a day. Any repo that uses the same format can be added.
"""

from __future__ import annotations

from functools import partial

from jobpilot.models import Job, norm
from jobpilot.sources.common import as_list
from jobpilot.util import from_epoch

NAME = "simplify"
RAW = "https://raw.githubusercontent.com/{repo}/{branch}/.github/scripts/listings.json"
DEFAULT_REPOS = ["SimplifyJobs/Summer2027-Internships", "SimplifyJobs/New-Grad-Positions"]


def tasks(cfg: dict, search: dict):
    categories = {norm(c) for c in as_list(cfg.get("categories"))}
    terms = {norm(t) for t in as_list(cfg.get("terms"))}
    for repo in as_list(cfg.get("repos")) or DEFAULT_REPOS:
        url = repo if repo.startswith("http") else RAW.format(repo=repo, branch=cfg.get("branch", "dev"))
        kind = "Internship" if "intern" in repo.lower() else "New Grad"
        yield f"simplify/{repo}", partial(fetch_list, url, kind, categories, terms)


def _category_ok(category: str, wanted: set[str]) -> bool:
    if not wanted:
        return True
    c = norm(category)
    return any(w in c or c in w for w in wanted)


def fetch_list(url: str, kind: str, categories: set[str], terms: set[str], http) -> list[Job]:
    data = http.get_json(url, timeout=90) or []
    jobs = []
    for item in data:
        if not item.get("active", True) or not item.get("is_visible", True):
            continue
        if not _category_ok(item.get("category", ""), categories):
            continue
        item_terms = {norm(t) for t in item.get("terms") or []}
        if terms and not (terms & item_terms):
            continue
        jobs.append(parse_item(item, kind))
    return jobs


def parse_item(item: dict, kind: str) -> Job:
    locations = item.get("locations") or []
    terms = [t for t in item.get("terms") or [] if t and t != "N/A"]
    return Job(
        source=NAME,
        company=item.get("company_name", ""),
        title=item.get("title", ""),
        url=item.get("url", ""),
        location="; ".join(locations),
        posted_at=from_epoch(item.get("date_posted")),
        job_type=kind,
        tags=[t for t in [item.get("category", "")] + terms if t],
        extras={
            "sponsorship": item.get("sponsorship", ""),
            "degrees": item.get("degrees") or [],
            "terms": terms,
        },
    )
