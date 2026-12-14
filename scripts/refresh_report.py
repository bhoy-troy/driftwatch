#!/usr/bin/env python3
"""Rebuild data/report-cache.json from data/packages.txt (release-monitoring + Koji).

Runs in batches with pauses to avoid overloading upstream APIs.
Partial JSON is written after every batch.

Usage:
  python scripts/refresh_report.py
  python scripts/refresh_report.py --batch-size 5 --concurrency 1 --pause 5

Cron example (daily after package list refresh):
  30 6 * * * cd /path/to/checkrel && .venv/bin/python scripts/refresh_report.py
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path


# ⏺ 0 6 * * * . /path/to/.env && cd /path/to/driftwatch && .venv/bin/python scripts/refresh_packages.py && .venv/bin/python scripts/refresh_report.py


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import Settings  # noqa: E402
from backend.services.anitya import AnityaClient  # noqa: E402
from backend.services.cache import TTLCache  # noqa: E402
from backend.services.koji import KojiClient  # noqa: E402
from backend.services.packages import fetch_eln_overrides, load_package_names  # noqa: E402
from backend.services.report import build_report  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("refresh_report")


async def main() -> int:
    settings = Settings()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=int, default=settings.report_batch_size)
    parser.add_argument("--concurrency", type=int, default=settings.report_batch_concurrency)
    parser.add_argument("--pause", type=float, default=settings.report_batch_pause_seconds)
    args = parser.parse_args()

    names = load_package_names(Path(settings.packages_file), Path(settings.ignore_file))
    logger.info(
        "Building report for %s packages (batch=%s concurrency=%s pause=%ss)",
        len(names),
        args.batch_size,
        args.concurrency,
        args.pause,
    )
    anitya = AnityaClient(base_url=settings.anitya_base_url)
    koji = KojiClient(url=settings.koji_url)
    path = Path(settings.report_cache_file)
    eln_overrides = await fetch_eln_overrides(settings.eln_overrides_url)
    try:
        raw = await build_report(
            names,
            anitya,
            koji,
            packages_source=settings.packages_file,
            batch_size=args.batch_size,
            concurrency=args.concurrency,
            pause_seconds=args.pause,
            cache_path=path,
            eln_overrides=eln_overrides,
        )
    finally:
        await anitya.close()

    cache = TTLCache(uri=settings.mongo_uri, ttl_seconds=settings.cache_ttl_minutes * 60)
    try:
        cache.clear()
        cache.set("report_json", raw)
        logger.info("Saved report to MongoDB")
    finally:
        cache.close()

    logger.info(
        "Wrote %s (%s current, %s behind, %s unmapped) → %s",
        raw["summary"]["total"],
        raw["summary"]["current"],
        raw["summary"]["behind"],
        raw["summary"]["unmapped"],
        path,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
