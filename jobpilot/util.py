"""Small helpers shared by the sources: HTML to text, date parsing, keyword matching."""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone

_SCRIPT = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.I | re.S)
_BLOCK = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr|section|article)\b[^>]*>", re.I)
_TAG = re.compile(r"<[^>]+>")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def html_to_text(raw: str | None, limit: int = 8000) -> str:
    """Convert (possibly entity-escaped) HTML into readable plain text."""
    if not raw:
        return ""
    text = html.unescape(raw)  # Greenhouse sends HTML-escaped HTML
    text = _SCRIPT.sub(" ", text)
    text = _BLOCK.sub("\n", text)
    text = _TAG.sub(" ", text)
    text = html.unescape(text)
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)[:limit]


def from_epoch(value) -> datetime | None:
    """Epoch seconds or milliseconds -> aware UTC datetime."""
    if value in (None, "", 0):
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    if seconds > 1e12:  # milliseconds
        seconds /= 1000
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def from_iso(value) -> datetime | None:
    """Parse ISO-8601-ish strings ("2024-05-01", "...T12:00:00Z", offsets, fractions)."""
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    dt = None
    for candidate in (text, text[:19], text[:10]):
        try:
            dt = datetime.fromisoformat(candidate)
            break
        except ValueError:
            continue
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def days_ago(days: float, now: datetime | None = None) -> datetime:
    return (now or utcnow()) - timedelta(days=days)


def keyword_pattern(keyword: str) -> re.Pattern:
    """Compile a forgiving, whole-word, case-insensitive pattern for a keyword.

    - "new grad" also matches "New-Grad" and "newgrad"
    - a trailing plural "s" is allowed ("intern" matches "Interns" but not "Internal")
    - prefix with "re:" to supply a raw regular expression
    """
    keyword = keyword.strip()
    if keyword.lower().startswith("re:"):
        return re.compile(keyword[3:], re.I)
    parts = [re.escape(p) for p in re.split(r"[\s\-_]+", keyword) if p]
    body = r"[\s\-_/]*".join(parts)
    return re.compile(rf"(?<![a-z0-9]){body}s?(?![a-z0-9])", re.I)


def compile_keywords(keywords) -> list[tuple[str, re.Pattern]]:
    return [(k, keyword_pattern(k)) for k in (keywords or []) if str(k).strip()]


def first_match(patterns: list[tuple[str, re.Pattern]], text: str) -> str | None:
    for label, pattern in patterns:
        if pattern.search(text):
            return label
    return None


def all_matches(patterns: list[tuple[str, re.Pattern]], text: str) -> list[str]:
    return [label for label, pattern in patterns if pattern.search(text)]
