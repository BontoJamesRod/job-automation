"""SQLite store: remembers every matching job, what you've been notified about, and your status."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from jobpilot.models import Job, norm
from jobpilot.util import from_iso, utcnow

STATUSES = ("new", "saved", "applied", "interviewing", "offer", "rejected", "ignored")

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    source      TEXT NOT NULL,
    company     TEXT NOT NULL,
    title       TEXT NOT NULL,
    url         TEXT NOT NULL,
    apply_url   TEXT DEFAULT '',
    location    TEXT DEFAULT '',
    remote      INTEGER DEFAULT 0,
    posted_at   TEXT,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    job_type    TEXT DEFAULT '',
    salary      TEXT DEFAULT '',
    description TEXT DEFAULT '',
    tags        TEXT DEFAULT '[]',
    extras      TEXT DEFAULT '{}',
    score       REAL DEFAULT 0,
    reasons     TEXT DEFAULT '[]',
    status      TEXT NOT NULL DEFAULT 'new',
    notified    INTEGER NOT NULL DEFAULT 0,
    notes       TEXT DEFAULT '',
    updated_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_fingerprint ON jobs(fingerprint);
CREATE INDEX IF NOT EXISTS idx_jobs_last_seen ON jobs(last_seen);
CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    fetched     INTEGER DEFAULT 0,
    matched     INTEGER DEFAULT 0,
    new         INTEGER DEFAULT 0,
    stats       TEXT DEFAULT '{}'
);
"""


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec="seconds") if dt else None


class Store:
    def __init__(self, path: str | Path = "data/jobs.db"):
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- writes -------------------------------------------------------------------------------------
    def upsert(self, jobs: list[Job], now: datetime | None = None) -> list[Job]:
        """Insert unseen jobs, refresh seen ones. Returns only the jobs that are new."""
        now_s = _iso(now or utcnow())
        new: list[Job] = []
        with self.db:
            for job in jobs:
                row = self.db.execute("SELECT id FROM jobs WHERE id = ?", (job.id,)).fetchone()
                if row is None:
                    row = self.db.execute(
                        "SELECT id FROM jobs WHERE fingerprint = ? LIMIT 1", (job.fingerprint,)
                    ).fetchone()
                if row is not None:
                    self.db.execute(
                        "UPDATE jobs SET last_seen = ?, score = ?, reasons = ? WHERE id = ?",
                        (now_s, job.score, json.dumps(job.reasons), row["id"]),
                    )
                    continue
                self.db.execute(
                    """INSERT INTO jobs (id, fingerprint, source, company, title, url, apply_url, location, remote,
                       posted_at, first_seen, last_seen, job_type, salary, description, tags, extras, score,
                       reasons, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        job.id,
                        job.fingerprint,
                        job.source,
                        job.company,
                        job.title,
                        job.url,
                        job.apply_url,
                        job.location,
                        int(job.remote),
                        _iso(job.posted_at),
                        now_s,
                        now_s,
                        job.job_type,
                        job.salary,
                        job.description,
                        json.dumps(job.tags),
                        json.dumps(job.extras, default=str),
                        job.score,
                        json.dumps(job.reasons),
                        now_s,
                    ),
                )
                new.append(job)
        return new

    def mark_notified(self, ids: list[str]) -> None:
        with self.db:
            self.db.executemany("UPDATE jobs SET notified = 1 WHERE id = ?", [(i,) for i in ids])

    def set_status(self, job_id: str, status: str, note: str | None = None) -> dict:
        if status not in STATUSES:
            raise ValueError(f"status must be one of: {', '.join(STATUSES)}")
        job = self.get(job_id)
        with self.db:
            self.db.execute(
                "UPDATE jobs SET status = ?, notes = COALESCE(?, notes), updated_at = ? WHERE id = ?",
                (status, note, _iso(utcnow()), job["id"]),
            )
        return self.get(job["id"])

    def record_run(self, started: datetime, fetched: int, matched: int, new: int, stats: dict) -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO runs (started_at, finished_at, fetched, matched, new, stats) VALUES (?, ?, ?, ?, ?, ?)",
                (_iso(started), _iso(utcnow()), fetched, matched, new, json.dumps(stats)),
            )

    # -- reads --------------------------------------------------------------------------------------
    def get(self, job_id: str) -> dict:
        """Look up by full id or any unique prefix (like git)."""
        rows = self.db.execute("SELECT * FROM jobs WHERE id LIKE ? LIMIT 2", (f"{job_id}%",)).fetchall()
        if not rows:
            raise KeyError(f"No job with id {job_id!r}")
        if len(rows) > 1:
            raise KeyError(f"Job id {job_id!r} is ambiguous - type more characters")
        return _row(rows[0])

    def query(
        self,
        *,
        status: str | list[str] | None = None,
        min_score: float | None = None,
        seen_within_days: float | None = None,
        new_within_days: float | None = None,
        notified: bool | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        sql, args = "SELECT * FROM jobs WHERE 1=1", []
        if notified is not None:
            sql += " AND notified = ?"
            args.append(int(notified))
        if status:
            statuses = [status] if isinstance(status, str) else list(status)
            sql += f" AND status IN ({','.join('?' * len(statuses))})"
            args += statuses
        if min_score is not None:
            sql += " AND score >= ?"
            args.append(min_score)
        if seen_within_days is not None:
            sql += " AND last_seen >= ?"
            args.append(_iso(utcnow() - timedelta(days=seen_within_days)))
        if new_within_days is not None:
            sql += " AND first_seen >= ?"
            args.append(_iso(utcnow() - timedelta(days=new_within_days)))
        sql += " ORDER BY score DESC, COALESCE(posted_at, first_seen) DESC"
        if limit:
            sql += " LIMIT ?"
            args.append(int(limit))
        return [_row(r) for r in self.db.execute(sql, args).fetchall()]

    def open_jobs(
        self,
        keep_days: float,
        *,
        since: str | None = None,
        failed_sources: set[str] | None = None,
        limit: int | None = None,
        **filters,
    ) -> list[dict]:
        """Jobs that still match: seen in the latest run, or recently seen from a source that failed in it.

        So a job that closed, or that no longer fits after you change config.yaml, drops out right away,
        while one board being down for a run doesn't make its jobs vanish.
        """
        if since is None:
            last = self.last_run()
            if last:
                since = last["started_at"]
                stats = json.loads(last["stats"] or "{}")
                failed_sources = {name for name, s in stats.items() if s.get("errors")}
        rows = self.query(seen_within_days=keep_days, **filters)
        if since:
            failed = failed_sources or set()
            rows = [r for r in rows if r["last_seen"] >= since or r["source"] in failed]
        return rows[:limit] if limit else rows

    def recent_applications(self, company: str, days: float = 30) -> int:
        """How many jobs at this company you've applied to recently (for the per-company limit)."""
        since = _iso(utcnow() - timedelta(days=days))
        rows = self.db.execute(
            "SELECT company FROM jobs WHERE status IN ('applied', 'interviewing', 'offer', 'rejected') "
            "AND updated_at >= ?",
            (since,),
        ).fetchall()
        return sum(1 for r in rows if norm(r["company"]) == norm(company))

    def counts(self) -> dict[str, int]:
        rows = self.db.execute("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}

    def last_run(self) -> dict | None:
        row = self.db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        return dict(row) if row else None


def _row(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key in ("tags", "reasons"):
        d[key] = json.loads(d.get(key) or "[]")
    d["extras"] = json.loads(d.get("extras") or "{}")
    d["remote"] = bool(d.get("remote"))
    return d


def row_to_job(row: dict) -> Job:
    job = Job(
        source=row["source"],
        company=row["company"],
        title=row["title"],
        url=row["url"],
        location=row.get("location", ""),
        remote=row.get("remote", False),
        posted_at=from_iso(row.get("posted_at")),
        description=row.get("description", ""),
        job_type=row.get("job_type", ""),
        salary=row.get("salary", ""),
        apply_url=row.get("apply_url", ""),
        tags=row.get("tags", []),
        extras=row.get("extras", {}),
        score=row.get("score", 0),
        reasons=row.get("reasons", []),
    )
    return job
