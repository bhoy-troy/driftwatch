from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from backend.services.koji import KOJI_COLUMNS
from backend.services.report_cache import save_report_cache

logger = logging.getLogger(__name__)


def compute_status(upstream: str | None, versions: dict[str, str | None]) -> str:
    """Compute status for upstream and versions."""

    logger.info("Computing status for %s", upstream)
    if upstream is None:
        return "unmapped"
    candidate = versions.get("eln") or versions.get("rawhide")
    if candidate is None:
        return "behind"
    return "current" if candidate == upstream else "behind"


def summarize(rows: list[dict[str, Any]]) -> dict[str, int]:
    summary = {
        "total": len(rows),
        "current": 0,
        "behind": 0,
        "unmapped": 0,
        "no_fedora_mapping": 0,
    }
    for row in rows:
        key = row["status"]
        if key in summary:
            summary[key] += 1
        if row.get("mapped") is False:
            summary["no_fedora_mapping"] += 1
    return summary


async def build_package_row(name: str, anitya, koji, *, eln_overrides: dict[str, str] | None = None) -> dict[str, Any]:
    """Live-fetch one package (release-monitoring + Koji) into a report row.

    Upstream version and release-monitoring project links come only from the
    Fedora package mapping. Never fall back to same-name or other-distro
    release-monitoring projects (those attach unrelated upstreams, e.g. rust
    curl / PyPI crontabs).

    When *name* appears in *eln_overrides*, the Fedora name (``upstream_name``)
    is used for release-monitoring and non-ELN Koji tags, while the original
    ELN name is used for the ELN Koji tag.
    """
    checked_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    fedora_mapped = False
    upstream: str | None = None
    upstream_source: str | None = None
    anitya_project: str | None = None
    anitya_project_id: int | None = None

    # Renamed packages: Fedora name for release-monitoring + non-ELN Koji, ELN name for ELN Koji.
    fedora_name = (eln_overrides or {}).get(name)
    lookup_name = fedora_name or name
    eln_name = name if fedora_name else None

    try:
        mapping = await anitya.get_package_mapping(lookup_name, "Fedora")
        if mapping is not None:
            fedora_mapped = True
            upstream = mapping.get("stable_version") or mapping.get("version")
            upstream_source = "fedora_mapping"
            anitya_project = mapping.get("project")
            ecosystem = mapping.get("ecosystem")
            # Resolve project id with ecosystem so ambiguous names (curl) do not
            # attach the first same-named project (crates.io rust curl).
            if anitya_project:
                project = await anitya.get_project_by_name(anitya_project, ecosystem=ecosystem)
                if project is not None:
                    anitya_project_id = project.get("id")
                    if not anitya_project:
                        anitya_project = project.get("name")
    except Exception:
        logger.exception("release-monitoring failed for %s", lookup_name)

    try:
        versions = await koji.get_versions_for_package(lookup_name, eln_name=eln_name)
    except Exception:
        logger.exception("Koji failed for %s", lookup_name)
        versions = {col["key"]: None for col in KOJI_COLUMNS}

    return {
        "name": name,
        "upstream": upstream,
        "mapped": fedora_mapped,
        "upstream_source": upstream_source,
        "anitya_project": anitya_project,
        "anitya_project_id": anitya_project_id,
        "versions": versions,
        "status": compute_status(upstream, versions),
        "checked_at": checked_at,
    }


def package_row_found(row: dict[str, Any]) -> bool:
    """True if we have an upstream version and/or any distro version to show."""
    if row.get("upstream"):
        return True
    versions = row.get("versions") or {}
    return any(v is not None and v != "" for v in versions.values())


async def _build_one(name: str, anitya, koji, *, eln_overrides: dict[str, str] | None = None) -> dict[str, Any]:
    return await build_package_row(name, anitya, koji, eln_overrides=eln_overrides)


def _assemble(
    packages: list[dict[str, Any]],
    *,
    packages_source: str | None,
) -> dict[str, Any]:
    packages = sorted(packages, key=lambda p: p["name"].lower())
    return {
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "packages_source": packages_source,
        "columns": [{"key": c["key"], "label": c["label"], "tag": c["tag"]} for c in KOJI_COLUMNS],
        "packages": packages,
        "summary": summarize(packages),
        "build": {
            "complete": True,
            "processed": len(packages),
            "total": len(packages),
        },
    }


async def _save_partial(
    cache_path: Path,
    results: dict[str, dict[str, Any]],
    *,
    packages_source: str | None,
    build_meta: dict[str, Any],
    cache_lock: asyncio.Lock | None,
) -> dict[str, Any]:
    """Merge batch results into on-disk cache (preserves live-fetched rows)."""

    async def write() -> dict[str, Any]:
        from backend.services.report_cache import load_report_cache

        existing = load_report_cache(cache_path)
        by_name = {p["name"]: p for p in (existing.get("packages") or [])}
        by_name.update(results)
        partial = _assemble(
            list(by_name.values()),
            packages_source=packages_source or existing.get("packages_source"),
        )
        partial["build"] = build_meta
        save_report_cache(cache_path, partial)
        return partial

    if cache_lock is not None:
        async with cache_lock:
            return await write()
    return await write()


async def build_report(
    package_names: list[str],
    anitya,
    koji,
    *,
    packages_source: str | None = None,
    batch_size: int = 10,
    concurrency: int = 3,
    pause_seconds: float = 2.0,
    cache_path: Path | None = None,
    cache_lock: asyncio.Lock | None = None,
    eln_overrides: dict[str, str] | None = None,
    on_batch_saved: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Build report in batches to limit load on release-monitoring/Koji.

    After each batch, optionally writes `cache_path` so progress survives
    failures and the UI can show partial data. Merges with any packages
    live-fetched into the cache during the refresh.
    """
    total = len(package_names)
    batch_size = max(1, batch_size)
    concurrency = max(1, concurrency)
    results: dict[str, dict[str, Any]] = {}
    processed = 0
    final: dict[str, Any] | None = None

    for start in range(0, total, batch_size):
        batch = package_names[start : start + batch_size]
        batch_num = start // batch_size + 1
        batches_total = (total + batch_size - 1) // batch_size
        logger.info(
            "Report batch %s/%s (%s packages, concurrency=%s)",
            batch_num,
            batches_total,
            len(batch),
            concurrency,
        )

        sem = asyncio.Semaphore(concurrency)

        async def guarded(name: str, _sem: asyncio.Semaphore = sem) -> dict[str, Any]:
            async with _sem:
                return await _build_one(name, anitya, koji, eln_overrides=eln_overrides)

        rows = await asyncio.gather(*(guarded(n) for n in batch))
        for row in rows:
            results[row["name"]] = row
        processed += len(batch)

        build_meta = {
            "complete": processed >= total,
            "processed": processed,
            "total": total,
            "batch": batch_num,
            "batches_total": batches_total,
        }

        if cache_path is not None:
            final = await _save_partial(
                cache_path,
                results,
                packages_source=packages_source,
                build_meta=build_meta,
                cache_lock=cache_lock,
            )
            if on_batch_saved is not None:
                on_batch_saved(final)
            logger.info(
                "Saved partial cache %s/%s → %s",
                processed,
                total,
                cache_path,
            )

        if processed < total and pause_seconds > 0:
            logger.info("Pausing %.1fs before next batch", pause_seconds)
            await asyncio.sleep(pause_seconds)

    if final is not None:
        return final
    return _assemble(list(results.values()), packages_source=packages_source)
