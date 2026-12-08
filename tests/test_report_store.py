import json
from pathlib import Path

import pytest

from backend.services.report_store import ReportStore, ReportStoreError


def _write_cache(path: Path, names: list[str]) -> None:
    path.write_text(
        json.dumps(
            {
                "generated_at": "2026-01-01T00:00:00Z",
                "packages": [
                    {
                        "name": n,
                        "upstream": None,
                        "mapped": True,
                        "versions": {},
                        "status": "unmapped",
                    }
                    for n in names
                ],
            }
        )
    )


@pytest.mark.asyncio
async def test_loads_and_reuses(tmp_path, monkeypatch):
    path = tmp_path / "c.json"
    _write_cache(path, ["curl"])
    calls = {"n": 0}
    real = __import__("backend.services.uri_fetch", fromlist=["fetch_bytes"]).fetch_bytes

    def counted(uri, **kw):
        calls["n"] += 1
        return real(uri, **kw)

    monkeypatch.setattr("backend.services.report_store.fetch_bytes", counted)
    store = ReportStore(uri=str(path), ttl_seconds=3600)
    a = await store.get()
    b = await store.get()
    assert a["packages"][0]["name"] == "curl"
    assert a is b
    assert calls["n"] == 1


@pytest.mark.asyncio
async def test_refetch_after_ttl(tmp_path, monkeypatch):
    path = tmp_path / "c.json"
    _write_cache(path, ["a"])
    times = [1000.0]
    store = ReportStore(uri=str(path), ttl_seconds=10, time_func=lambda: times[0])
    await store.get()
    _write_cache(path, ["b"])
    times[0] = 1011.0
    data = await store.get()
    assert data["packages"][0]["name"] == "b"


@pytest.mark.asyncio
async def test_stale_on_refetch_failure(tmp_path, monkeypatch):
    path = tmp_path / "c.json"
    _write_cache(path, ["ok"])
    times = [0.0]
    store = ReportStore(uri=str(path), ttl_seconds=1, time_func=lambda: times[0])
    first = await store.get()
    times[0] = 10.0

    def boom(uri, **kw):
        raise FileNotFoundError("gone")

    monkeypatch.setattr("backend.services.report_store.fetch_bytes", boom)
    second = await store.get()
    assert second is first


@pytest.mark.asyncio
async def test_first_load_failure(tmp_path):
    store = ReportStore(uri=str(tmp_path / "missing.json"), ttl_seconds=60)
    with pytest.raises(ReportStoreError):
        await store.get()
