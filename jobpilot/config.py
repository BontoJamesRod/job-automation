"""Load config.yaml (search preferences) and profile.yaml (personal details)."""

from __future__ import annotations

import copy
import logging
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

DEFAULTS: dict = {
    "search": {
        "title_keywords": ["intern", "internship", "co-op", "new grad"],
        "field_keywords": [],
        "exclude_title": ["senior", "sr", "staff", "principal", "lead", "manager", "director"],
        "exclude_keywords": [],
        "exclude_companies": [],
        "locations": [],
        "allow_remote": True,
        "remote_only": False,
        "needs_sponsorship": False,
        "max_age_days": 30,
        "skills": [],
        "preferred_companies": [],
        "min_score": 3,
    },
    "sources": {},
    "notify": {"max_jobs": 25, "min_score": 0},
    "report": {"output_dir": "site", "keep_days": 3, "title": "Job Autopilot"},
    "storage": {"path": "data/jobs.db"},
    "ai": {"model": "claude-opus-5-5", "effort": "medium"},
}


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str | Path = "config.yaml") -> dict:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Config file not found: {path} (copy config.yaml from the repo and edit it)")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must contain a YAML mapping at the top level")
    config = _merge(DEFAULTS, raw)
    from jobpilot.sources import SOURCES  # local import: avoid a cycle

    unknown = set(config["sources"]) - set(SOURCES)
    if unknown:
        log.warning("Ignoring unknown source(s) in %s: %s", path, ", ".join(sorted(unknown)))
    return config


def load_profile(path: str | Path = "profile.yaml") -> dict:
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(
            f"Profile not found: {path}. Run `jobpilot init` (or copy profile.example.yaml to profile.yaml) "
            "and fill in your details."
        )
    profile = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    base = path.parent
    for key in ("resume_path", "cover_letter_path", "resume_text_path"):
        if profile.get(key):
            p = Path(profile[key]).expanduser()
            profile[key] = str(p if p.is_absolute() else (base / p).resolve())
    return profile
