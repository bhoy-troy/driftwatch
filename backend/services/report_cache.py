from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def empty_cache() -> dict[str, Any]:
    return {
        "generated_at": None,
        "packages_source": None,
        "columns": [],
        "summary": {
            "total": 0,
            "current": 0,
            "behind": 0,
            "unmapped": 0,
            "no_fedora_mapping": 0,
        },
        "packages": [],
    }


def parse_report_cache(raw: bytes | str | dict) -> dict[str, Any]:
    if isinstance(raw, dict):
        data = raw
    else:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        data = json.loads(text)
    packages = data.get("packages") or []
    packages.sort(key=lambda p: p.get("name", "").lower())
    data["packages"] = packages
    data["summary"] = _summarize(packages)
    return data


def load_report_cache(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return empty_cache()
    return parse_report_cache(path.read_text())


def _summarize(packages: list[dict[str, Any]]) -> dict[str, int]:
    summary = {
        "total": len(packages),
        "current": 0,
        "behind": 0,
        "unmapped": 0,
        "no_fedora_mapping": 0,
    }
    for row in packages:
        key = row.get("status")
        if key in summary:
            summary[key] += 1
        if row.get("mapped") is False:
            summary["no_fedora_mapping"] += 1
    return summary


def save_report_cache(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    packages = sorted(data.get("packages") or [], key=lambda p: p["name"].lower())
    data = {**data, "packages": packages, "summary": _summarize(packages)}
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=False) + "\n")
    tmp.replace(path)


def find_package(data: dict[str, Any], name: str) -> dict[str, Any] | None:
    needle = name.strip().lower()
    for pkg in data.get("packages") or []:
        if pkg.get("name", "").lower() == needle:
            return pkg
    return None


def upsert_package(data: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """Insert or replace a package row; keep name order and refresh summary."""
    from datetime import UTC, datetime

    name = row["name"]
    lower = name.lower()
    packages = [p for p in (data.get("packages") or []) if p.get("name", "").lower() != lower]
    packages.append(row)
    packages.sort(key=lambda p: p["name"].lower())
    data = {**data, "packages": packages, "summary": _summarize(packages)}
    if not data.get("generated_at"):
        data["generated_at"] = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    return data


def query_packages(
    data: dict[str, Any],
    *,
    offset: int = 0,
    limit: int = 30,
    q: str | None = None,
    mapped: bool | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    packages = data.get("packages") or []
    if mapped is not None:
        packages = [p for p in packages if p.get("mapped") is mapped]
    if status is not None:
        packages = [p for p in packages if p.get("status") == status]
    if q:
        needle = q.strip().lower()
        packages = [p for p in packages if needle in p.get("name", "").lower()]
    total = len(packages)
    page = packages[offset : offset + limit]

    return {
        "generated_at": data.get("generated_at"),
        "summary": data.get("summary")
        or {
            "total": 0,
            "current": 0,
            "behind": 0,
            "unmapped": 0,
            "no_fedora_mapping": 0,
        },
        "offset": offset,
        "limit": limit,
        "total": total,
        "has_more": offset + len(page) < total,
        "query": q,
        "packages": page,
    }


def _edit_distance_le1(a: str, b: str) -> bool:
    """True if Levenshtein distance between a and b is at most 1."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b = b, a
        la, lb = lb, la
    # a shorter or equal
    i = j = diffs = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        diffs += 1
        if diffs > 1:
            return False
        if la == lb:
            i += 1
            j += 1
        else:
            j += 1  # insertion in b / deletion in a
    return True


def suggest_packages(
    data: dict[str, Any],
    q: str,
    *,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Ranked name suggestions for autocomplete (exact → prefix → contains → typo)."""
    needle = q.strip().lower()
    if not needle:
        return []

    packages = data.get("packages") or []
    exact: list[dict[str, Any]] = []
    prefix: list[dict[str, Any]] = []
    contains: list[dict[str, Any]] = []

    for pkg in packages:
        name = pkg.get("name", "")
        lower = name.lower()
        if lower == needle:
            exact.append(pkg)
        elif lower.startswith(needle):
            prefix.append(pkg)
        elif needle in lower:
            contains.append(pkg)

    seen = {p["name"].lower() for p in exact + prefix + contains}
    fuzzy: list[dict[str, Any]] = []
    # Light typo tolerance: jave → java* (compare query to name prefixes)
    if len(seen) < limit and len(needle) >= 3:
        for pkg in packages:
            lower = pkg.get("name", "").lower()
            if lower in seen:
                continue
            prefix_a = lower[: len(needle)]
            prefix_b = lower[: len(needle) + 1] if len(lower) > len(needle) else lower
            if _edit_distance_le1(needle, prefix_a) or _edit_distance_le1(needle, prefix_b):
                fuzzy.append(pkg)
                seen.add(lower)
            if len(exact) + len(prefix) + len(contains) + len(fuzzy) >= limit * 2:
                break

    ranked = exact + prefix + contains + fuzzy
    return ranked[:limit]
