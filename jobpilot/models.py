"""The Job record every source produces."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from jobpilot.util import utcnow

_TRACKING = re.compile(r"^(utm_.*|ref|referrer|source|src|gh_src|lever-.*|trk.*|fbclid|gclid)$", re.I)


def canonical_url(url: str) -> str:
    """Normalise a URL so the same posting found twice gets the same id."""
    url = (url or "").strip()
    if not url:
        return ""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not _TRACKING.match(k)]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path, urlencode(query), ""))


def norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@dataclass
class Job:
    source: str
    company: str
    title: str
    url: str
    location: str = ""
    remote: bool = False
    posted_at: datetime | None = None
    description: str = ""
    job_type: str = ""
    salary: str = ""
    apply_url: str = ""
    tags: list[str] = field(default_factory=list)
    extras: dict = field(default_factory=dict)
    # Filled in by the matcher
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.url = canonical_url(self.url)
        self.apply_url = canonical_url(self.apply_url)
        self.title = " ".join((self.title or "").split())
        self.company = " ".join((self.company or "").split())
        self.location = " ".join((self.location or "").split())
        if self.posted_at is not None and self.posted_at.tzinfo is None:
            self.posted_at = self.posted_at.replace(tzinfo=timezone.utc)
        if not self.remote and re.search(r"\bremote\b", self.location, re.I):
            self.remote = True

    @property
    def id(self) -> str:
        return hashlib.sha1(self.url.encode()).hexdigest()[:12]

    @property
    def fingerprint(self) -> str:
        """Cross-source duplicate key: the same role at the same company and place."""
        return f"{norm(self.company)}|{norm(self.title)}|{norm(self.location)}"

    def age_days(self, now: datetime | None = None) -> float | None:
        if self.posted_at is None:
            return None
        return max(0.0, ((now or utcnow()) - self.posted_at).total_seconds() / 86400)

    @property
    def text(self) -> str:
        """Everything searchable about the job, for keyword matching."""
        return " ".join(
            [self.title, self.company, self.location, self.job_type, " ".join(self.tags), self.description]
        )
