"""Decide which jobs are worth your time, and rank them.

Hard filters (title keywords, exclusions, location, age, sponsorship) decide *whether* a job is kept;
the score decides *how high* it shows up and whether it clears `min_score`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from jobpilot.models import Job, norm
from jobpilot.util import all_matches, compile_keywords, first_match, utcnow

US_STATES = (
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND "
    "OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC PR"
).split()
CA_PROVINCES = "AB BC MB NB NL NS NT NU ON PE QC SK YT".split()

# "US" / "Canada" in `locations` also match "Austin, TX" / "Toronto, ON" style locations.
# State/province codes are matched case-sensitively so "Bengaluru, in" style noise doesn't count.
REGION_ALIASES = {
    "us": re.compile(
        r"(?i:united states|\busa\b|\bu\.s\.(a\.)?)|\bUS\b|,\s*(" + "|".join(US_STATES) + r")\b"
    ),
    "canada": re.compile(r"(?i:\bcanada\b)|,\s*(" + "|".join(CA_PROVINCES) + r")\b"),
}
REGION_ALIASES["usa"] = REGION_ALIASES["united states"] = REGION_ALIASES["us"]

NO_SPONSOR = re.compile(
    r"(not|unable to|cannot|can't|won't|will not|does not|do not)\s+(be able to\s+)?(provide|offer|support)?\s*"
    r"(visa\s+|immigration\s+|employment\s+)?sponsor"
    r"|citizenship\s+(is\s+)?required|must\s+be\s+a\s+u\.?s\.?\s+citizen|security\s+clearance\s+(is\s+)?required",
    re.I,
)
SIMPLIFY_NO_SPONSOR = {"does not offer sponsorship", "u.s. citizenship is required"}


@dataclass
class Verdict:
    keep: bool
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    rejected_by: str = ""


class Matcher:
    def __init__(self, search: dict, now: datetime | None = None):
        self.cfg = search
        self.now = now or utcnow()
        self.title_keywords = compile_keywords(search.get("title_keywords"))
        self.field_keywords = compile_keywords(search.get("field_keywords"))
        self.exclude_title = compile_keywords(search.get("exclude_title"))
        self.exclude_keywords = compile_keywords(search.get("exclude_keywords"))
        self.skills = compile_keywords(search.get("skills"))
        self.exclude_companies = {norm(c) for c in search.get("exclude_companies") or []}
        self.preferred = {norm(c) for c in search.get("preferred_companies") or []}
        self.locations = []
        for loc in search.get("locations") or []:
            key = str(loc).strip().lower()
            if key == "remote":
                self.locations.append(("remote", None))
            elif key in REGION_ALIASES:
                self.locations.append((str(loc), REGION_ALIASES[key]))
            elif compiled := compile_keywords([loc]):
                self.locations.append(compiled[0])
        self.allow_remote = bool(search.get("allow_remote", True))
        self.remote_only = bool(search.get("remote_only", False))
        self.needs_sponsorship = bool(search.get("needs_sponsorship", False))
        self.max_age_days = search.get("max_age_days")
        self.min_score = float(search.get("min_score") or 0)

    # -- hard filters -------------------------------------------------------------------------------
    def _reject(self, job: Job) -> str:
        if not job.title or not job.url:
            return "missing title/url"
        if self.title_keywords and not first_match(self.title_keywords, job.title):
            return "title"
        if self.field_keywords and not first_match(self.field_keywords, job.title):
            return "field"
        if hit := first_match(self.exclude_title, job.title):
            return f"title excludes '{hit}'"
        if norm(job.company) in self.exclude_companies:
            return "company excluded"
        if hit := first_match(self.exclude_keywords, f"{job.title}\n{job.description}"):
            return f"keyword '{hit}'"
        if self.remote_only and not job.remote:
            return "not remote"
        if not self._location_ok(job):
            return "location"
        age = job.age_days(self.now)
        if self.max_age_days and age is not None and age > float(self.max_age_days):
            return "too old"
        if self.needs_sponsorship and self._no_sponsorship(job):
            return "no sponsorship"
        return ""

    def _location_ok(self, job: Job) -> bool:
        if not self.locations or not job.location:
            return True  # no preference, or unknown location: keep it
        if job.remote and (self.allow_remote or any(name == "remote" for name, _ in self.locations)):
            return True
        return any(pattern is not None and pattern.search(job.location) for _, pattern in self.locations)

    def _no_sponsorship(self, job: Job) -> bool:
        if str(job.extras.get("sponsorship", "")).lower() in SIMPLIFY_NO_SPONSOR:
            return True
        return bool(NO_SPONSOR.search(job.description or ""))

    # -- scoring ------------------------------------------------------------------------------------
    def evaluate(self, job: Job) -> Verdict:
        reason = self._reject(job)
        if reason:
            return Verdict(False, rejected_by=reason)

        score, reasons = 0.0, []
        if self.title_keywords:
            score += 3
            reasons.append(f"title: {first_match(self.title_keywords, job.title)}")

        in_title = all_matches(self.skills, job.title)
        in_body = [s for s in all_matches(self.skills, job.text) if s not in in_title]
        score += 3 * len(in_title) + min(len(in_body), 5)
        if in_title or in_body:
            reasons.append("skills: " + ", ".join(in_title + in_body))

        if norm(job.company) in self.preferred:
            score += 3
            reasons.append("preferred company")

        if self.locations and job.location:
            named = [
                name
                for name, pattern in self.locations
                if pattern is not None and pattern.search(job.location)
            ]
            if named:
                score += 1
                reasons.append(f"location: {named[0]}")
            elif job.remote:
                reasons.append("remote")

        age = job.age_days(self.now)
        if age is not None:
            if age <= 2:
                score += 2
                reasons.append("posted in last 2 days")
            elif age <= 7:
                score += 1
                reasons.append("posted this week")

        if self.needs_sponsorship and str(job.extras.get("sponsorship", "")).lower() == "offers sponsorship":
            score += 2
            reasons.append("offers sponsorship")

        if score < self.min_score:
            return Verdict(False, score, reasons, rejected_by="score")
        return Verdict(True, score, reasons)

    def apply(self, jobs: list[Job]) -> tuple[list[Job], dict[str, int]]:
        """Filter + score + de-duplicate. Returns kept jobs (best first) and rejection counts."""
        kept: list[Job] = []
        rejected: dict[str, int] = {}
        seen_ids, seen_fp = set(), set()
        for job in jobs:
            if job.id in seen_ids or job.fingerprint in seen_fp:
                rejected["duplicate"] = rejected.get("duplicate", 0) + 1
                continue
            seen_ids.add(job.id)
            seen_fp.add(job.fingerprint)
            verdict = self.evaluate(job)
            if not verdict.keep:
                key = verdict.rejected_by.split(" '")[0]
                rejected[key] = rejected.get(key, 0) + 1
                continue
            job.score, job.reasons = verdict.score, verdict.reasons
            kept.append(job)
        kept.sort(key=lambda j: (j.score, j.posted_at.timestamp() if j.posted_at else 0), reverse=True)
        return kept, rejected
