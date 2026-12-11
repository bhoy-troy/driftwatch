"""Seed local report-cache.json from DRIFTWATCH_REPORT_CACHE_URL."""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable

from backend.services.report_cache import load_report_cache
from backend.services.uri_fetch import fetch_bytes

logger = logging.getLogger(__name__)

_seed_lock = threading.Lock()
_last_fail_mono: float = 0.0
_FAIL_BACKOFF_SECONDS = 60.0


def reset_seed_state() -> None:
    """Clear single-flight backoff (tests)."""
    global _last_fail_mono
    with _seed_lock:
        _last_fail_mono = 0.0


def report_cache_is_empty(data: dict[str, Any]) -> bool:
    """True when there is nothing useful to serve (no packages and no generated_at)."""
    return not (data.get("packages") or []) and not data.get("generated_at")


def seed_report_cache_from_url(
    settings,
    *,
    only_if_missing: bool = False,
    fetch: Callable[..., bytes] | None = None,
) -> bool:
    """Download report JSON from ``report_cache_url`` into ``report_cache_file``.

    Returns True if a new file was written. Failures are logged and return False
    (no raise). Concurrent callers share a lock; after a failure, retries are
    skipped for ``_FAIL_BACKOFF_SECONDS`` so a persistent 404 does not hammer
    the remote on every request.
    """
    global _last_fail_mono

    url = (getattr(settings, "report_cache_url", None) or "").strip()
    if not url:
        return False

    path = Path(settings.report_cache_file)
    fetch_fn = fetch or fetch_bytes

    with _seed_lock:
        if only_if_missing and path.is_file():
            return False

        now = time.monotonic()
        if (
            not only_if_missing
            and _last_fail_mono
            and (now - _last_fail_mono) < _FAIL_BACKOFF_SECONDS
        ):
            return False

        # Another waiter may have populated the file while we queued.
        if not only_if_missing and path.is_file():
            existing = load_report_cache(path)
            if not report_cache_is_empty(existing):
                return False

        try:
            logger.info("Seeding report cache from %s", url)
            raw = fetch_fn(url)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            _last_fail_mono = 0.0
            logger.info("Seeded report cache → %s", path)
            return True
        except Exception as exc:
            _last_fail_mono = time.monotonic()
            logger.warning("Failed to seed report cache: %s", exc)
            return False


def ensure_report_cache_seeded(
    settings,
    data: dict[str, Any],
    *,
    fetch: Callable[..., bytes] | None = None,
) -> dict[str, Any]:
    """If *data* is empty and a URL is configured, re-fetch and reload from disk."""
    if not report_cache_is_empty(data):
        return data
    if not (getattr(settings, "report_cache_url", None) or "").strip():
        return data
    if seed_report_cache_from_url(settings, only_if_missing=False, fetch=fetch):
        return load_report_cache(Path(settings.report_cache_file))
    return data
