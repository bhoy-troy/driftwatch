"""In-process report rebuild and optional periodic refresh loop."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from backend.services.packages import fetch_eln_overrides, get_package_names
from backend.services.report import build_report
from backend.services.report_cache import load_report_cache
from backend.services.report_seed import report_cache_is_empty

logger = logging.getLogger(__name__)


async def run_report_refresh(app) -> bool:
    """Rebuild report-cache.json using existing ``build_report`` batching.

    Single-flight: if a refresh is already running, returns False immediately.
    Otherwise runs the rebuild and returns True when finished (success or error
    recorded on ``app.state.refresh_error``).
    """
    lock = getattr(app.state, "refresh_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        app.state.refresh_lock = lock

    async with lock:
        if app.state.refresh_running:
            return False
        app.state.refresh_running = True
        app.state.refresh_error = None

    settings = app.state.settings
    path = Path(settings.report_cache_file)
    try:
        names = await get_package_names(settings.packages_url, Path(settings.ignore_file))
        if not names:
            app.state.refresh_error = "No packages to report on"
            return True
        eln_overrides = await fetch_eln_overrides(settings.eln_overrides_url)
        logger.info("Background report refresh starting (%s packages)", len(names))
        mem = app.state.cache

        def on_batch(partial: dict) -> None:
            """Update in-memory cache so users see progress during refresh."""
            mem.set("report_json", partial)

        raw = await build_report(
            names,
            app.state.anitya,
            app.state.koji,
            packages_source=settings.packages_url,
            batch_size=settings.report_batch_size,
            concurrency=settings.report_batch_concurrency,
            pause_seconds=settings.report_batch_pause_seconds,
            cache_path=path,
            cache_lock=app.state.cache_lock,
            eln_overrides=eln_overrides,
            on_batch_saved=on_batch,
        )
        mem.set("report_json", raw)
        logger.info("Background report refresh complete → %s", path)
        return True
    except Exception as exc:
        logger.exception("Background report refresh failed")
        app.state.refresh_error = str(exc)
        return True
    finally:
        app.state.refresh_running = False


async def periodic_report_refresh_loop(app) -> None:
    """On empty cache, rebuild once; then rebuild on ``refresh_interval_hours``.

    Set ``DRIFTWATCH_REFRESH_INTERVAL_HOURS=0`` to disable the loop (tests / CLI).
    """
    settings = app.state.settings
    hours = float(getattr(settings, "refresh_interval_hours", 0) or 0)
    if hours <= 0:
        return

    path = Path(settings.report_cache_file)
    data = load_report_cache(path)
    if report_cache_is_empty(data):
        logger.info(
            "Report cache empty or missing at %s; starting initial rebuild",
            path,
        )
        await run_report_refresh(app)

    interval_seconds = hours * 3600.0
    while True:
        await asyncio.sleep(interval_seconds)
        logger.info("Periodic report refresh (every %s hours)", hours)
        await run_report_refresh(app)
