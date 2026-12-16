from __future__ import annotations

import asyncio
import http.client
import logging
import ssl
import threading
import time
import xmlrpc.client

logger = logging.getLogger(__name__)

KOJI_COLUMNS = [
    {"key": "rawhide", "label": "Rawhide", "tag": "rawhide"},
    {"key": "cs11", "label": "RHEL11/CS11", "tag": "c11s-candidate", "source": "centos-stream"},
    {"key": "epel10", "label": "EPEL10", "tag": "epel10"},
    {"key": "eln", "label": "ELN", "tag": "eln"},
]

_RETRY_EXC = (ssl.SSLError, OSError, http.client.HTTPException, ConnectionError, TimeoutError)


class PersistentSafeTransport(xmlrpc.client.SafeTransport):
    """HTTPS XML-RPC transport that keeps one connection alive (reusable session)."""

    def __init__(self, timeout: float = 60.0, **kwargs):
        super().__init__(**kwargs)
        self._timeout = timeout
        self._host: str | None = None
        self._conn: http.client.HTTPSConnection | None = None

    def make_connection(self, host):
        logger.debug("Connecting to koji host %s", host)
        if self._conn is not None and self._host == host:
            return self._conn

        self.close()
        chost, self._extra_headers, x509 = self.get_host_info(host)
        self._conn = http.client.HTTPSConnection(
            chost,
            timeout=self._timeout,
            context=self.context,
            **(x509 or {}),
        )
        self._host = host
        # Prefer keep-alive so the TLS session sticks around.
        self._extra_headers = [
            *(self._extra_headers or []),
            ("Connection", "keep-alive"),
        ]
        return self._conn

    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
        self._conn = None
        self._host = None


class _KojiBackend:
    """Single Koji XML-RPC backend with retry and keep-alive."""

    def __init__(self, url: str, *, max_retries: int = 4, timeout: float = 60.0):
        self._url = url
        self._max_retries = max_retries
        self._timeout = timeout
        self._transport = PersistentSafeTransport(timeout=timeout)
        self._proxy = xmlrpc.client.ServerProxy(url, allow_none=True, transport=self._transport)
        self._lock = threading.Lock()

    def _reset_session(self) -> None:
        logger.info("Resetting Koji keep-alive connection for %s", self._url)
        self._transport.close()
        self._transport = PersistentSafeTransport(timeout=self._timeout)
        self._proxy = xmlrpc.client.ServerProxy(self._url, allow_none=True, transport=self._transport)

    def get_version_sync(self, tag: str, package: str) -> str | None:
        with self._lock:
            last_exc: Exception | None = None
            for attempt in range(self._max_retries):
                try:
                    builds = self._proxy.getLatestBuilds(tag, None, package)
                    if not builds:
                        return None
                    return builds[0].get("version")
                except xmlrpc.client.Fault as exc:
                    msg = str(exc)
                    if "No such" in msg or "invalid" in msg.lower():
                        logger.debug("Koji fault for %s in %s: %s", package, tag, msg)
                        return None
                    last_exc = exc
                except _RETRY_EXC as exc:
                    last_exc = exc
                    self._reset_session()
                    wait = min(2**attempt, 8)
                    logger.warning(
                        "Koji transient error for %s in %s (attempt %s/%s): %s — retry in %ss",
                        package,
                        tag,
                        attempt + 1,
                        self._max_retries,
                        type(exc).__name__,
                        wait,
                    )
                    time.sleep(wait)
                    continue
                except Exception as exc:
                    last_exc = exc
                    self._reset_session()
                    logger.warning(
                        "Koji unexpected error for %s in %s: %s",
                        package,
                        tag,
                        exc,
                    )
                    return None
            if last_exc:
                logger.warning(
                    "Koji gave up for %s in %s after %s tries: %s",
                    package,
                    tag,
                    self._max_retries,
                    last_exc,
                )
            return None

    def close(self) -> None:
        self._transport.close()


class KojiClient:
    def __init__(
        self,
        url: str,
        *,
        cs_url: str = "",
        max_retries: int = 4,
        tag_pause: float = 0.15,
        timeout: float = 60.0,
    ):
        self._tag_pause = tag_pause
        self._fedora = _KojiBackend(url, max_retries=max_retries, timeout=timeout)
        self._cs = _KojiBackend(cs_url, max_retries=max_retries, timeout=timeout) if cs_url else None
        # Single lock serializes all Koji calls; if one backend is slow it blocks the other.
        # Split into per-backend locks if latency becomes a problem.
        self._async_lock = asyncio.Lock()

    def _backend_for(self, source: str) -> _KojiBackend:
        if source == "centos-stream" and self._cs is not None:
            return self._cs
        return self._fedora

    async def get_version(self, tag: str, package: str, *, source: str = "fedora") -> str | None:
        logger.debug("Getting version for %s in %s (%s)", package, tag, source)
        backend = self._backend_for(source)
        async with self._async_lock:
            return await asyncio.to_thread(backend.get_version_sync, tag, package)

    async def get_versions_for_package(self, package: str, *, eln_name: str | None = None) -> dict[str, str | None]:
        logger.info("Getting versions for %s", package)
        out: dict[str, str | None] = {}
        for i, col in enumerate(KOJI_COLUMNS):
            # Use the ELN-specific name for the eln tag when the package is renamed.
            name = eln_name if (eln_name and col["key"] == "eln") else package
            source = col.get("source", "fedora")
            out[col["key"]] = await self.get_version(col["tag"], name, source=source)
            if self._tag_pause and i < len(KOJI_COLUMNS) - 1:
                await asyncio.sleep(self._tag_pause)
        return out

    async def close(self) -> None:
        async with self._async_lock:
            await asyncio.to_thread(self._fedora.close)
            if self._cs is not None:
                await asyncio.to_thread(self._cs.close)
