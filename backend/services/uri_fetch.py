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

    if scheme == "s3":
        return _fetch_s3(parsed)

    raise UnsupportedURIError(f"unsupported report cache URI scheme: {scheme!r}")


def _fetch_s3(parsed) -> bytes:
    try:
        import boto3
    except ImportError as exc:
        raise UnsupportedURIError(
            "s3:// URIs require boto3 (pip install 'Driftwatch[s3]')"
        ) from exc
    bucket = parsed.netloc
    key = parsed.path.lstrip("/")
    if not bucket or not key:
        raise UnsupportedURIError(f"invalid s3 URI: {parsed.geturl()!r}")
    client = boto3.client("s3")
    obj = client.get_object(Bucket=bucket, Key=key)
    return obj["Body"].read()
