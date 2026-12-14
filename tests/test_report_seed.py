import json
from pathlib import Path

import pytest

from backend.config import Settings
from backend.services.report_seed import (
    ensure_report_cache_seeded,
    report_cache_is_empty,
    reset_seed_state,
    seed_report_cache_from_url,
)


def _pkg(name: str) -> dict:
    return {
        "name": name,
        "upstream": None,
        "mapped": True,
        "versions": {},
        "status": "unmapped",
    }


def _remote_bytes(names: list[str]) -> bytes:
    return json.dumps(
        {
            "generated_at": "2026-01-01T00:00:00Z",
            "packages": [_pkg(n) for n in names],
        }
    ).encode()


@pytest.fixture(autouse=True)
def _reset_seed():
    reset_seed_state()
    yield
    reset_seed_state()


def test_report_cache_is_empty():
    assert report_cache_is_empty({"generated_at": None, "packages": []})
    assert report_cache_is_empty({"packages": []})
    assert not report_cache_is_empty(
        {"generated_at": "2026-01-01T00:00:00Z", "packages": [_pkg("curl")]}
    )
    assert not report_cache_is_empty(
        {"generated_at": "2026-01-01T00:00:00Z", "packages": []}
    )


def test_empty_cache_with_url_fetches_and_serves(tmp_path):
    dest = tmp_path / "report-cache.json"
    settings = Settings(
        report_cache_file=str(dest),
        report_cache_url="https://example.test/report-cache.json",
    )
    calls = {"n": 0}

    def fetch(uri: str, **kw) -> bytes:
        calls["n"] += 1
        assert uri == settings.report_cache_url
        return _remote_bytes(["curl"])

    empty = {"generated_at": None, "packages": []}
    data = ensure_report_cache_seeded(settings, empty, fetch=fetch)
    assert data["packages"][0]["name"] == "curl"
    assert data["generated_at"] == "2026-01-01T00:00:00Z"
    assert dest.is_file()
    assert calls["n"] == 1

    # Populated cache must not re-download on every call.
    again = ensure_report_cache_seeded(settings, data, fetch=fetch)
    assert again["packages"][0]["name"] == "curl"
    assert calls["n"] == 1


def test_empty_cache_fetch_fail_stays_empty_without_crash(tmp_path):
    dest = tmp_path / "report-cache.json"
    settings = Settings(
        report_cache_file=str(dest),
        report_cache_url="https://example.test/missing.json",
    )

    def boom(uri: str, **kw) -> bytes:
        raise RuntimeError("404 Not Found")

    empty = {"generated_at": None, "packages": []}
    data = ensure_report_cache_seeded(settings, empty, fetch=boom)
    assert data["packages"] == []
    assert data.get("generated_at") is None
    assert not dest.exists()


def test_nonempty_skips_download_even_with_url(tmp_path):
    dest = tmp_path / "report-cache.json"
    settings = Settings(
        report_cache_file=str(dest),
        report_cache_url="https://example.test/report-cache.json",
    )
    calls = {"n": 0}

    def fetch(uri: str, **kw) -> bytes:
        calls["n"] += 1
        return _remote_bytes(["other"])

    populated = {
        "generated_at": "2026-01-01T00:00:00Z",
        "packages": [_pkg("curl")],
    }
    data = ensure_report_cache_seeded(settings, populated, fetch=fetch)
    assert data is populated
    assert calls["n"] == 0


def test_startup_only_if_missing_skips_existing_file(tmp_path):
    dest = tmp_path / "report-cache.json"
    dest.write_text("{}")
    settings = Settings(
        report_cache_file=str(dest),
        report_cache_url="https://example.test/report-cache.json",
    )
    calls = {"n": 0}

    def fetch(uri: str, **kw) -> bytes:
        calls["n"] += 1
        return _remote_bytes(["curl"])

    assert seed_report_cache_from_url(settings, only_if_missing=True, fetch=fetch) is False
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_report_route_reseeds_when_empty(tmp_path, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    from backend.main import create_app

    dest = tmp_path / "report-cache.json"
    settings = Settings(
        report_cache_file=str(dest),
        report_cache_url="https://example.test/report-cache.json",
        packages_file=str(tmp_path / "packages.txt"),
        ignore_file=str(tmp_path / "ignore.txt"),
        refresh_interval_hours=0,
    )
    (tmp_path / "packages.txt").write_text("curl\n")
    (tmp_path / "ignore.txt").write_text("")

    def fetch(uri: str, **kw) -> bytes:
        return _remote_bytes(["curl"])

    monkeypatch.setattr("backend.services.uri_fetch.fetch_bytes", fetch)
    monkeypatch.setattr("backend.services.report_seed.fetch_bytes", fetch)

    import mongomock

    from backend.services.cache import TTLCache

    app = create_app(settings=settings)
    app.state.cache = TTLCache(ttl_seconds=1200, collection=mongomock.MongoClient()["test"]["cache"])
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/report")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    assert body["packages"][0]["name"] == "curl"
