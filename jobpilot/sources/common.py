"""Helpers shared by the source modules."""

from __future__ import annotations


def entries(value, key: str = "token") -> list[dict]:
    """Accept `[a, b]`, `{a: Name}`, `{a: {name: Name, region: eu}}` or `[{token: a, name: Name}]`."""
    if not value:
        return []
    if isinstance(value, dict):
        return [
            {"name": v or "", key: k} if not isinstance(v, dict) else {"name": "", **v, key: k}
            for k, v in value.items()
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
