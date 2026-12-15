from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx


class UnsupportedURIError(ValueError):
    pass


def fetch_bytes(uri: str, *, timeout: float = 60.0) -> bytes:
    """Fetch raw bytes from a local path, file://, http(s)://, or s3:// URI."""
    raw = uri.strip()
    if not raw:
        raise UnsupportedURIError("empty report cache URI")

    parsed = urlparse(raw)
    scheme = (parsed.scheme or "").lower()

    if scheme in ("", "file"):
        path = Path(raw) if scheme == "" else Path(unquote(parsed.path))
        return path.read_bytes()

    if scheme in ("http", "https"):
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(raw)
            resp.raise_for_status()
            return resp.content

    raise UnsupportedURIError(f"unsupported report cache URI scheme: {scheme!r}")
