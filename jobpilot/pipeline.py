"""One full run: fetch every source -> filter & score -> store -> notify -> rebuild the dashboard."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

from jobpilot.http import Http
from jobpilot.matching import Matcher
from jobpilot.notify import configured_channels, notify
from jobpilot.report import build_site
from jobpilot.sources import SourceStats, fetch_all
from jobpilot.storage import Store
from jobpilot.util import utcnow

log = logging.getLogger(__name__)


@dataclass
class RunResult:
    fetched: int = 0
    matched: int = 0
    new: int = 0
    notified: int = 0
    channels: dict[str, str] = field(default_factory=dict)
    sources: dict[str, SourceStats] = field(default_factory=dict)
    rejected: dict[str, int] = field(default_factory=dict)
    site: str = ""


def dashboard_url() -> str:
    return os.environ.get("DASHBOARD_URL", "").strip()


def run(config: dict, store: Store, http: Http | None = None, *, send: bool = True) -> RunResult:
    http = http or Http()
    started = utcnow()
    result = RunResult()

    raw, result.sources = fetch_all(config["sources"], config["search"], http)
    result.fetched = len(raw)

    matcher = Matcher(config["search"], now=started)
    kept, result.rejected = matcher.apply(raw)
    result.matched = len(kept)

    new_jobs = store.upsert(kept, now=started)
    result.new = len(new_jobs)

    # Digest: every job matched in this run that you haven't been sent yet, best first, capped so a first
    # run (or a big day) doesn't flood you. Jobs only count as sent once a channel actually delivered the digest, so
    # setting up notifications later still gets you the backlog, and a failed send is retried next run.
    notify_cfg = config.get("notify") or {}
    keep_days = float((config.get("report") or {}).get("keep_days", 3))
    since = started.isoformat(timespec="seconds")
    pending = store.open_jobs(keep_days, since=since, notified=False)
    candidates = [r for r in pending if r["score"] >= float(notify_cfg.get("min_score") or 0)]
    top = candidates[: int(notify_cfg.get("max_jobs", 25))]
    if send and top:
        if configured_channels():
            result.channels = notify(top, len(candidates), http, dashboard=dashboard_url())
            if any(v == "ok" for v in result.channels.values()):
                # Mark the whole backlog so older jobs never resurface in later digests.
                store.mark_notified([r["id"] for r in pending])
                result.notified = len(top)
        else:
            log.info("No notification channel configured - new jobs are on the dashboard / `jobpilot list`.")

    report_cfg = config.get("report") or {}
    failed = {name for name, st in result.sources.items() if st.errors}
    rows = store.open_jobs(keep_days, since=since, failed_sources=failed)
    result.site = str(
        build_site(rows, report_cfg.get("output_dir", "site"), report_cfg.get("title", "Job Autopilot"))
    )

    store.record_run(
        started,
        result.fetched,
        result.matched,
        result.new,
        {name: {"fetched": s.fetched, "errors": s.errors} for name, s in result.sources.items()},
    )
    return result


def summary(result: RunResult) -> str:
    lines = ["", "Source        boards  fetched  errors", "-" * 38]
    for name, st in sorted(result.sources.items()):
        lines.append(f"{name:<13} {st.tasks:>6} {st.fetched:>8} {len(st.errors):>7}")
    lines.append("-" * 38)
    lines.append(f"fetched {result.fetched}  ->  matched {result.matched}  ->  new {result.new}")
    if result.rejected:
        top = sorted(result.rejected.items(), key=lambda kv: -kv[1])[:6]
        lines.append("filtered out: " + ", ".join(f"{k} {v}" for k, v in top))
    if result.channels:
        lines.append("notifications: " + ", ".join(f"{k} {v}" for k, v in result.channels.items()))
    lines.append(f"dashboard: {result.site}")
    for name, st in sorted(result.sources.items()):
        for err in st.errors[:5]:
            lines.append(f"  ! {name}: {err}")
    return "\n".join(lines)
