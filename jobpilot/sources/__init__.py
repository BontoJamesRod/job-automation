"""Job sources. Each module exposes NAME and tasks(cfg, search) -> list[Task].

A Task fetches one board/feed. All tasks run concurrently, and one failing board never stops the rest.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field

import requests

from jobpilot.http import Http
from jobpilot.models import Job
from jobpilot.sources import (
    adzuna,
    arbeitnow,
    ashby,
    greenhouse,
    lever,
    remoteok,
    remotive,
    simplify,
    workday,
)

log = logging.getLogger(__name__)

# Order matters: when the same job shows up in several places, the earlier source wins
# (company ATS feeds carry full descriptions, aggregators often don't).
SOURCES = {
    m.NAME: m for m in (greenhouse, lever, ashby, workday, simplify, remoteok, remotive, arbeitnow, adzuna)
}
PRIORITY = {name: i for i, name in enumerate(SOURCES)}


@dataclass
class Task:
    source: str
    label: str
    fn: Callable[[Http], list[Job]]


@dataclass
class SourceStats:
    fetched: int = 0
    tasks: int = 0
    errors: list[str] = field(default_factory=list)


def build_tasks(sources_cfg: dict, search_cfg: dict) -> list[Task]:
    tasks: list[Task] = []
    for name, module in SOURCES.items():
        cfg = sources_cfg.get(name) or {}
        if not cfg.get("enabled", False):
            continue
        for label, fn in module.tasks(cfg, search_cfg):
            tasks.append(Task(name, label, fn))
    return tasks


def fetch_all(
    sources_cfg: dict, search_cfg: dict, http: Http, max_workers: int = 8
) -> tuple[list[Job], dict[str, SourceStats]]:
    tasks = build_tasks(sources_cfg, search_cfg)
    stats: dict[str, SourceStats] = {}
    jobs: list[Job] = []
    if not tasks:
        log.warning("No sources enabled - set `enabled: true` on at least one source in config.yaml")
        return jobs, stats

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {pool.submit(t.fn, http): t for t in tasks}
        for future in as_completed(futures):
            task = futures[future]
            st = stats.setdefault(task.source, SourceStats())
            st.tasks += 1
            try:
                found = future.result()
            except Exception as exc:  # noqa: BLE001 - one bad board must not stop the run
                message = f"{task.label}: {describe_error(exc)}"
                st.errors.append(message)
                log.debug("[%s] %s", task.source, message, exc_info=True)
                continue
            st.fetched += len(found)
            jobs.extend(found)
            log.debug("[%s] %s -> %d jobs", task.source, task.label, len(found))

    jobs.sort(key=lambda j: PRIORITY.get(j.source, 99))
    return jobs, stats


def describe_error(exc: Exception) -> str:
    """One readable line per failure (full tracebacks are available with -v)."""
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        code = exc.response.status_code
        hint = (
            " - board/company not found, check the token (and region) in config.yaml" if code == 404 else ""
        )
        return f"HTTP {code}{hint}"
    if isinstance(exc, requests.exceptions.RetryError):
        if "429" in str(exc):
            return "HTTP 429 - the site is refusing automated requests (rate limited or blocked)"
        return "gave up after repeated server errors"
    if isinstance(exc, requests.Timeout):
        return "timed out"
    if isinstance(exc, requests.ConnectionError):
        return "could not connect (network, DNS or proxy)"
    if isinstance(exc, (json.JSONDecodeError, requests.JSONDecodeError)):
        return "unexpected response (not JSON)"
    return f"{type(exc).__name__}: {exc}"[:200]
