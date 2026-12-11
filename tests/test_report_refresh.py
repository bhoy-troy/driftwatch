"""Tests for in-process report refresh / interval loop."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.config import Settings
from backend.services.report_refresh import periodic_report_refresh_loop, run_report_refresh


def _empty_report():
    return {
        "generated_at": "2026-01-01T00:00:00Z",
        "packages": [],
        "summary": {
            "total": 0,
            "current": 0,
            "behind": 0,
            "unmapped": 0,
            "no_fedora_mapping": 0,
        },
    }


def _make_app(settings: Settings, *, build_report: AsyncMock):
    cache = SimpleNamespace(
        clear=lambda: None,
        set=lambda *a, **k: None,
    )
    state = SimpleNamespace(
        settings=settings,
        anitya=SimpleNamespace(),
        koji=SimpleNamespace(),
        cache=cache,
        cache_lock=asyncio.Lock(),
        refresh_lock=asyncio.Lock(),
        refresh_running=False,
        refresh_error=None,
    )
    app = SimpleNamespace(state=state)
    return app, build_report


@pytest.mark.asyncio
async def test_run_report_refresh_calls_build_report(tmp_path, monkeypatch):
    packages = tmp_path / "packages.txt"
    packages.write_text("curl\nzip\n")
    (tmp_path / "ignore.txt").write_text("")
    cache_path = tmp_path / "report-cache.json"

    settings = Settings(
        report_cache_file=str(cache_path),
        packages_file=str(packages),
        ignore_file=str(tmp_path / "ignore.txt"),
        refresh_interval_hours=0,
        report_batch_size=5,
        report_batch_concurrency=1,
        report_batch_pause_seconds=0.0,
    )
    build = AsyncMock(return_value=_empty_report())
    monkeypatch.setattr("backend.services.report_refresh.build_report", build)
    app, _ = _make_app(settings, build_report=build)

    assert await run_report_refresh(app) is True
    build.assert_awaited_once()
    kwargs = build.await_args.kwargs
    assert kwargs["batch_size"] == 5
    assert kwargs["concurrency"] == 1
    assert kwargs["pause_seconds"] == 0.0
    assert kwargs["cache_path"] == Path(cache_path)
    assert app.state.refresh_running is False
    assert app.state.refresh_error is None


@pytest.mark.asyncio
async def test_run_report_refresh_single_flight(tmp_path, monkeypatch):
    packages = tmp_path / "packages.txt"
    packages.write_text("curl\n")
    (tmp_path / "ignore.txt").write_text("")
    settings = Settings(
        report_cache_file=str(tmp_path / "report-cache.json"),
        packages_file=str(packages),
        ignore_file=str(tmp_path / "ignore.txt"),
        refresh_interval_hours=0,
    )

    started = asyncio.Event()
    release = asyncio.Event()

    async def slow_build(*args, **kwargs):
        started.set()
        await release.wait()
        return _empty_report()

    monkeypatch.setattr("backend.services.report_refresh.build_report", slow_build)
    app, _ = _make_app(settings, build_report=AsyncMock())

    first = asyncio.create_task(run_report_refresh(app))
    await started.wait()
    assert app.state.refresh_running is True
    assert await run_report_refresh(app) is False
    release.set()
    assert await first is True
    assert app.state.refresh_running is False


@pytest.mark.asyncio
async def test_periodic_loop_disabled_when_interval_zero(tmp_path, monkeypatch):
    settings = Settings(
        report_cache_file=str(tmp_path / "report-cache.json"),
        packages_file=str(tmp_path / "packages.txt"),
        ignore_file=str(tmp_path / "ignore.txt"),
        refresh_interval_hours=0,
    )
    build = AsyncMock(return_value=_empty_report())
    monkeypatch.setattr("backend.services.report_refresh.build_report", build)
    app, _ = _make_app(settings, build_report=build)

    await periodic_report_refresh_loop(app)
    build.assert_not_awaited()


@pytest.mark.asyncio
async def test_periodic_loop_rebuilds_empty_cache_then_waits(tmp_path, monkeypatch):
    packages = tmp_path / "packages.txt"
    packages.write_text("curl\n")
    (tmp_path / "ignore.txt").write_text("")
    cache_path = tmp_path / "report-cache.json"

    settings = Settings(
        report_cache_file=str(cache_path),
        packages_file=str(packages),
        ignore_file=str(tmp_path / "ignore.txt"),
        refresh_interval_hours=24,
    )
    calls = {"n": 0}

    async def fake_build(*args, **kwargs):
        calls["n"] += 1
        raw = {
            "generated_at": "2026-01-01T00:00:00Z",
            "packages": [{"name": "curl", "status": "current", "mapped": True, "upstream": "1", "versions": {}}],
            "summary": {
                "total": 1,
                "current": 1,
                "behind": 0,
                "unmapped": 0,
                "no_fedora_mapping": 0,
            },
        }
        cache_path.write_text(json.dumps(raw))
        return raw

    monkeypatch.setattr("backend.services.report_refresh.build_report", fake_build)

    sleep_calls: list[float] = []

    async def fake_sleep(seconds: float):
        sleep_calls.append(seconds)
        raise asyncio.CancelledError()

    monkeypatch.setattr("backend.services.report_refresh.asyncio.sleep", fake_sleep)

    app, _ = _make_app(settings, build_report=AsyncMock())
    with pytest.raises(asyncio.CancelledError):
        await periodic_report_refresh_loop(app)

    assert calls["n"] == 1
    assert sleep_calls == [24 * 3600]


@pytest.mark.asyncio
async def test_periodic_loop_skips_initial_when_cache_present(tmp_path, monkeypatch):
    packages = tmp_path / "packages.txt"
    packages.write_text("curl\n")
    (tmp_path / "ignore.txt").write_text("")
    cache_path = tmp_path / "report-cache.json"
    cache_path.write_text(
        json.dumps(
            {
                "generated_at": "2026-01-01T00:00:00Z",
                "packages": [{"name": "curl", "status": "current", "mapped": True}],
            }
        )
    )

    settings = Settings(
        report_cache_file=str(cache_path),
        packages_file=str(packages),
        ignore_file=str(tmp_path / "ignore.txt"),
        refresh_interval_hours=6,
    )
    build = AsyncMock(return_value=_empty_report())
    monkeypatch.setattr("backend.services.report_refresh.build_report", build)

    async def fake_sleep(seconds: float):
        raise asyncio.CancelledError()

    monkeypatch.setattr("backend.services.report_refresh.asyncio.sleep", fake_sleep)

    app, _ = _make_app(settings, build_report=build)
    with pytest.raises(asyncio.CancelledError):
        await periodic_report_refresh_loop(app)

    build.assert_not_awaited()


def test_refresh_interval_hours_env(monkeypatch):
    monkeypatch.setenv("DRIFTWATCH_REFRESH_INTERVAL_HOURS", "12")
    assert Settings().refresh_interval_hours == 12.0
