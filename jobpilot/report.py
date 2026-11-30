"""Build the static dashboard (site/index.html) plus jobs.json and jobs.csv exports."""

from __future__ import annotations

import csv
import html
import json
from importlib import resources
from pathlib import Path

from jobpilot.util import utcnow

PUBLIC_FIELDS = (
    "id",
    "title",
    "company",
    "location",
    "remote",
    "posted_at",
    "first_seen",
    "source",
    "job_type",
    "score",
    "reasons",
    "url",
    "apply_url",
    "salary",
    "tags",
    "status",
)


def _public(row: dict) -> dict:
    out = {k: row.get(k) for k in PUBLIC_FIELDS}
    out["tags"] = (row.get("tags") or [])[:6]
    return out


def build_site(rows: list[dict], out_dir: str | Path, title: str = "Job Autopilot") -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    data = {"generated_at": utcnow().isoformat(timespec="seconds"), "jobs": [_public(r) for r in rows]}

    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    template = resources.files("jobpilot").joinpath("templates/dashboard.html").read_text(encoding="utf-8")
    page = template.replace("__TITLE__", html.escape(title)).replace("/*__DATA__*/null", payload)
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / "jobs.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")

    with (out / "jobs.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["id", "score", "title", "company", "location", "posted_at", "source", "url", "reasons"]
        )
        for r in rows:
            writer.writerow(
                [
                    r["id"],
                    r["score"],
                    r["title"],
                    r["company"],
                    r["location"],
                    r.get("posted_at") or "",
                    r["source"],
                    r["url"],
                    "; ".join(r.get("reasons") or []),
                ]
            )
    return out / "index.html"
