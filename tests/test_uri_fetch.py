import json
from pathlib import Path

import httpx
import pytest
import respx

from backend.services.uri_fetch import UnsupportedURIError, fetch_bytes


def test_plain_path(tmp_path: Path):
    p = tmp_path / "cache.json"
    p.write_text('{"ok": true}')
    assert fetch_bytes(str(p)) == b'{"ok": true}'


def test_file_uri(tmp_path: Path):
    p = tmp_path / "cache.json"
    p.write_text("hi")
    assert fetch_bytes(p.as_uri()) == b"hi"


@respx.mock
def test_https():
    respx.get("https://example.test/report.json").mock(
        return_value=httpx.Response(200, content=b'{"packages":[]}')
    )
    assert json.loads(fetch_bytes("https://example.test/report.json"))["packages"] == []


def test_unsupported_scheme():
    with pytest.raises(UnsupportedURIError):
        fetch_bytes("ftp://example.test/x")


def test_missing_local_file(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        fetch_bytes(str(tmp_path / "missing.json"))
