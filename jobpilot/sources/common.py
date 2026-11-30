"""Helpers shared by the source modules."""

from __future__ import annotations


def entries(value, key: str = "token") -> list[dict]:
    """Accept `[a, b]`, `{a: Name, b: Name}` or `[{token: a, name: Name}]` and return a list of dicts."""
    if not value:
        return []
    if isinstance(value, dict):
        return [
            {key: k, "name": v if isinstance(v, str) else (v or {}).get("name", "")} for k, v in value.items()
        ]
    out = []
    for item in value:
        if isinstance(item, str):
            out.append({key: item, "name": ""})
        elif isinstance(item, dict) and item.get(key):
            out.append(item)
    return out


def pretty_company(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").title()


def as_list(value) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]
