from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable

from backend.services.report_cache import parse_report_cache
from backend.services.uri_fetch import fetch_bytes

logger = logging.getLogger(__name__)


class ReportStoreError(RuntimeError):
    """Raised when the report cache cannot be loaded and no snapshot exists."""


class ReportStore:
    def __init__(
        self,
        uri: str,
        ttl_seconds: float,
        *,
        time_func: Callable[[], float] | None = None,
        fetch: Callable[..., bytes] | None = None,
    ):
        self._uri = uri
        self._ttl = ttl_seconds
        self._time = time_func or time.time
        self._fetch = fetch
        self._lock = asyncio.Lock()
        self._data: dict[str, Any] | None = None
        self._fetched_at: float | None = None

    def _fresh(self) -> bool:
        return (
            self._data is not None
            and self._fetched_at is not None
            and (self._time() - self._fetched_at) < self._ttl
        )

    async def get(self) -> dict[str, Any]:
        if self._fresh():
            return self._data  # type: ignore[return-value]
        async with self._lock:
            if self._fresh():
                return self._data  # type: ignore[return-value]
            try:
                fetch_fn = self._fetch or fetch_bytes
                raw = await asyncio.to_thread(fetch_fn, self._uri)
                data = parse_report_cache(raw)
            except Exception as exc:
                if self._data is not None:
                    logger.warning(
                        "Report cache re-fetch failed; serving stale snapshot: %s",
                        exc,
                    )
                    return self._data
                raise ReportStoreError(
                    f"Failed to load report cache from {self._uri!r}: {exc}"
                ) from exc
            self._data = data
            self._fetched_at = self._time()
            return data
