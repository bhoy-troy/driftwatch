# URI Report Cache Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Serve the report JSON from a configurable URI (path / file / https / s3) with an in-memory TTL; stop in-app Anitya/Koji rebuilds so cron owns regeneration.

**Architecture:** A URI fetcher loads the full report into a process-local `ReportStore` (single-flight + TTL). Routes read only from that store. Write/rebuild HTTP endpoints and frontend refresh controls are removed. `scripts/refresh_report.py` remains the offline writer to a local path.

**Tech Stack:** FastAPI, httpx, pydantic-settings, optional boto3 for `s3://`, Vue frontend, pytest + respx + freezegun.

**Spec:** `docs/superpowers/specs/2026-12-08-uri-report-cache-design.md`

---

## File map

| File | Responsibility |
| --- | --- |
| `backend/services/uri_fetch.py` | Resolve URI → bytes (`path`, `file://`, `http(s)://`, `s3://`) |
| `backend/services/report_store.py` | In-memory snapshot + TTL + single-flight fetch/parse |
| `backend/services/report_cache.py` | Keep parse/normalize/query helpers; `load`/`save` stay for CLI only |
| `backend/config.py` | `report_cache_uri`, `report_cache_ttl_hours`; keep `report_cache_file` for CLI default output |
| `backend/main.py` | Attach `ReportStore`; drop refresh flags; drop Anitya/Koji from app if unused |
| `backend/api/routes.py` | Async load via store; remove report refresh / package refresh / live-fetch |
| `backend/api/schemas.py` | Drop unused refresh report schemas; expose TTL hours on config |
| `scripts/refresh_report.py` | Cron builder; `--output` local path or `s3://` (AWS CLI upload) |
| `backend/services/report_output.py` | Save report JSON to path or `aws s3 cp` to S3 |
| `tests/test_report_output.py` | Local save + mocked `aws` S3 publish |
| `tests/test_uri_fetch.py` | URI scheme unit tests |
| `tests/test_report_store.py` | TTL / stale / single-flight tests |
| `tests/test_routes.py`, `tests/conftest.py` | Read path + removed endpoints |
| `frontend/src/*` | Remove per-row refresh UI and `refreshPackage` |
| `README.md`, `CLAUDE.md`, `compose.yaml` | Document URI + TTL; drop in-app rebuild docs |

---

### Task 1: URI fetcher

**Files:**
- Create: `backend/services/uri_fetch.py`
- Create: `tests/test_uri_fetch.py`
- Modify: `pyproject.toml` (optional `[project.optional-dependencies] s3 = ["boto3>=1.34"]`)

- [ ] **Step 1: Write failing tests**

```python
# tests/test_uri_fetch.py
import json
from pathlib import Path

import httpx
import pytest

from backend.services.uri_fetch import UnsupportedURIError, fetch_bytes


def test_plain_path(tmp_path: Path):
    p = tmp_path / "cache.json"
    p.write_text('{"ok": true}')
    assert fetch_bytes(str(p)) == b'{"ok": true}'


def test_file_uri(tmp_path: Path):
    p = tmp_path / "cache.json"
    p.write_text("hi")
    assert fetch_bytes(p.as_uri()) == b"hi"


def test_https(respx_mock):
    respx_mock.get("https://example.test/report.json").mock(
        return_value=httpx.Response(200, content=b'{"packages":[]}')
    )
    assert json.loads(fetch_bytes("https://example.test/report.json"))["packages"] == []


def test_unsupported_scheme():
    with pytest.raises(UnsupportedURIError):
        fetch_bytes("ftp://example.test/x")


def test_missing_local_file(tmp_path: Path):
    with pytest.raises(FileNotFoundError):
        fetch_bytes(str(tmp_path / "missing.json"))
```

- [ ] **Step 2: Run tests — expect FAIL (module missing)**

Run: `pytest tests/test_uri_fetch.py -v`  
Expected: `ModuleNotFoundError` or import error for `uri_fetch`

- [ ] **Step 3: Implement fetcher**

```python
# backend/services/uri_fetch.py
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
```

Add to `pyproject.toml` under optional-dependencies:

```toml
s3 = [
  "boto3>=1.34",
]
```

- [ ] **Step 4: Run tests — expect PASS**

Run: `pytest tests/test_uri_fetch.py -v`  
Expected: all PASS (https test needs `respx` fixture — add `@pytest.fixture` or use `respx.mock` context if project already uses respx; if `respx_mock` fixture missing, wrap with `with respx.mock:` instead)

- [ ] **Step 5: Commit**

```bash
git add backend/services/uri_fetch.py tests/test_uri_fetch.py pyproject.toml
git commit -m "feat: add report cache URI fetcher (path/http/s3)"
```

---

### Task 2: In-memory ReportStore

**Files:**
- Create: `backend/services/report_store.py`
- Create: `tests/test_report_store.py`
- Modify: `backend/services/report_cache.py` — export a `parse_report_cache(raw: bytes | str | dict) -> dict` used by store (normalize packages + summary); keep `load_report_cache(path)` / `save_report_cache(path)` for CLI

- [ ] **Step 1: Add parse helper + failing store tests**

In `report_cache.py`, add:

```python
def parse_report_cache(raw: bytes | str | dict) -> dict[str, Any]:
    if isinstance(raw, dict):
        data = raw
    else:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        data = json.loads(text)
    packages = data.get("packages") or []
    packages.sort(key=lambda p: p.get("name", "").lower())
    data["packages"] = packages
    data["summary"] = _summarize(packages)
    return data
```

Refactor `load_report_cache` to use `parse_report_cache` after `read_text`.

Tests:

```python
# tests/test_report_store.py
import json
from pathlib import Path

import pytest

from backend.services.report_store import ReportStore, ReportStoreError


def _write_cache(path: Path, names: list[str]) -> None:
    path.write_text(
        json.dumps(
            {
                "generated_at": "2026-01-01T00:00:00Z",
                "packages": [{"name": n, "upstream": None, "mapped": True, "versions": {}, "status": "unmapped"} for n in names],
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
    store = ReportStore(uri=str(path), ttl_seconds=10, time_func=lambda: times[0])
    times = [1000.0]
    await store.get()
    _write_cache(path, ["b"])
    times[0] = 1011.0
    data = await store.get()
    assert data["packages"][0]["name"] == "b"


@pytest.mark.asyncio
async def test_stale_on_refetch_failure(tmp_path, monkeypatch):
    path = tmp_path / "c.json"
    _write_cache(path, ["ok"])
    store = ReportStore(uri=str(path), ttl_seconds=1, time_func=lambda: times[0])
    times = [0.0]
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
```

- [ ] **Step 2: Run — expect FAIL**

Run: `pytest tests/test_report_store.py -v`  
Expected: import error for `ReportStore`

- [ ] **Step 3: Implement ReportStore**

```python
# backend/services/report_store.py
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Callable

from backend.services.report_cache import parse_report_cache
from backend.services.uri_fetch import UnsupportedURIError, fetch_bytes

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
        self._fetch = fetch or fetch_bytes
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
                raw = await asyncio.to_thread(self._fetch, self._uri)
                data = parse_report_cache(raw)
            except Exception as exc:
                if self._data is not None:
                    logger.warning(
                        "Report cache re-fetch failed; serving stale snapshot: %s",
                        exc,
                    )
                    return self._data
                raise ReportStoreError(f"Failed to load report cache from {self._uri!r}: {exc}") from exc
            self._data = data
            self._fetched_at = self._time()
            return data
```

Fix the TTL test: `times` list must exist before `time_func` closure — initialize `times = [1000.0]` before constructing the store.

- [ ] **Step 4: Run — expect PASS**

Run: `pytest tests/test_report_store.py tests/test_report_cache.py -v`

- [ ] **Step 5: Commit**

```bash
git add backend/services/report_store.py backend/services/report_cache.py tests/test_report_store.py
git commit -m "feat: add in-memory report store with URI TTL"
```

---

### Task 3: Config + app wiring

**Files:**
- Modify: `backend/config.py`
- Modify: `backend/main.py`
- Modify: `tests/conftest.py`
- Modify: `backend/api/schemas.py` (`ConfigResponse`)

- [ ] **Step 1: Update settings**

```python
# backend/config.py (relevant fields)
report_cache_uri: str = str(_PROJECT_ROOT / "data" / "report-cache.json")
report_cache_ttl_hours: float = 6.0
# CLI / offline writer output (local path only)
report_cache_file: str = str(_PROJECT_ROOT / "data" / "report-cache.json")
# Keep cache_ttl_minutes only if still used elsewhere; otherwise remove in a later cleanup.
# Prefer report serving to use report_cache_ttl_hours exclusively.
```

`ConfigResponse`:

```python
class ConfigResponse(BaseModel):
    distros: list[DistroInfo]
    report_cache_ttl_hours: float
    page_size: int = 30
```

Remove `cache_ttl_minutes` from the response (or keep temporarily deprecated — prefer remove and update tests).

- [ ] **Step 2: Wire ReportStore in `create_app`**

```python
from backend.services.report_store import ReportStore

# inside create_app:
app.state.settings = settings
app.state.report_store = ReportStore(
    uri=settings.report_cache_uri,
    ttl_seconds=settings.report_cache_ttl_hours * 3600,
)
app.state.cache_lock = asyncio.Lock()  # only if still needed; else drop
# Remove: refresh_running, refresh_error, TTLCache for report_json if unused
# Remove AnityaClient / KojiClient from app.state if no route uses them after Task 4
```

If Anitya/Koji are only used by removed routes, stop creating them and simplify lifespan (no `anitya.close()`). Keep clients only if `POST /api/packages/refresh` stays and needs nothing from them (it does not — safe to remove from app).

- [ ] **Step 3: Update conftest**

```python
@pytest.fixture
def settings(tmp_path):
    cache = tmp_path / "report-cache.json"
    cache.write_text(
        '{"generated_at": null, "packages": [], "summary": {"total": 0, "current": 0, "behind": 0, "unmapped": 0, "no_fedora_mapping": 0}, "columns": [], "packages_source": null}'
    )
    return Settings(
        anitya_base_url="https://release-monitoring.org",
        report_cache_uri=str(cache),
        report_cache_file=str(cache),
        report_cache_ttl_hours=6,
        packages_file=str(tmp_path / "packages.txt"),
        ignore_file=str(tmp_path / "ignore.txt"),
    )
```

Empty valid JSON file → 200 empty report. Missing file → 503 (covered in route tests).

- [ ] **Step 4: Fix config route tests for new field**

Update `tests/test_routes.py` `TestConfigEndpoint` to assert `report_cache_ttl_hours == 6` instead of `cache_ttl_minutes`.

- [ ] **Step 5: Run unit/config-related tests**

Run: `pytest tests/test_routes.py::TestConfigEndpoint -v`  
Expected: PASS after route `get_config` updated in Task 4 if not yet — if config endpoint still returns old field, update `get_config` in this task:

```python
return ConfigResponse(
    distros=[...],
    report_cache_ttl_hours=settings.report_cache_ttl_hours,
    page_size=PAGE_SIZE,
)
```

- [ ] **Step 6: Commit**

```bash
git add backend/config.py backend/main.py backend/api/schemas.py tests/conftest.py
git commit -m "feat: configure report_cache_uri and TTL hours"
```

---

### Task 4: Read-only API routes

**Files:**
- Modify: `backend/api/routes.py`
- Modify: `backend/api/schemas.py` (remove `RefreshReportResponse`, `RefreshStatusResponse` if unused; keep `RefreshPackagesResponse`)
- Modify: `tests/test_routes.py`

- [ ] **Step 1: Write/adjust failing route tests**

```python
class TestReportEndpoint:
    async def test_report_empty_cache(self, client):
        resp = await client.get("/api/report")
        assert resp.status_code == 200
        assert resp.json()["packages"] == []

    async def test_report_missing_uri_returns_503(self, tmp_path):
        from backend.config import Settings
        from backend.main import create_app
        from httpx import ASGITransport, AsyncClient

        settings = Settings(
            report_cache_uri=str(tmp_path / "nope.json"),
            report_cache_file=str(tmp_path / "nope.json"),
            packages_file=str(tmp_path / "packages.txt"),
            ignore_file=str(tmp_path / "ignore.txt"),
        )
        app = create_app(settings=settings)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/report")
        assert resp.status_code == 503


class TestRemovedRefreshEndpoints:
    async def test_report_refresh_gone(self, client):
        resp = await client.post("/api/report/refresh")
        assert resp.status_code in (404, 405, 410)

    async def test_report_refresh_status_gone(self, client):
        resp = await client.get("/api/report/refresh/status")
        assert resp.status_code in (404, 405, 410)

    async def test_package_refresh_gone(self, client):
        resp = await client.post("/api/report/package/curl")
        assert resp.status_code in (404, 405, 410)
```

Delete `TestRefreshStatusEndpoint` success case.

- [ ] **Step 2: Run — expect FAIL on 503 / still-200 refresh routes**

Run: `pytest tests/test_routes.py -v`

- [ ] **Step 3: Rewrite route load path**

Replace `_load_cache_data` and report handlers:

```python
from backend.services.report_store import ReportStoreError

async def _load_cache_data(request: Request) -> dict:
    try:
        data = await request.app.state.report_store.get()
    except ReportStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    allowed = _eln_package_names(request.app.state.settings)
    data, _ = _prune_non_eln_packages(data, allowed)
    return data
```

`get_report`:
- Remove live-fetch block entirely
- `data = await _load_cache_data(request)`
- `live_fetched=False` always (or drop field later; keep `False` for schema compat)

Remove functions/endpoints:
- `_run_report_refresh`
- `refresh_report`
- `refresh_status`
- `refresh_one_package`

Keep `POST /api/packages/refresh` (package list only).

Stop importing `build_report`, `build_package_row`, `save_report_cache`, `upsert_package`, `load_report_cache` if unused.

Prune should **not** write back to URI (read-only). Only filter in memory for the response — do not mutate the store snapshot in place. Copy before prune:

```python
data = copy.deepcopy(await store.get())
data, _ = _prune_non_eln_packages(data, allowed)
```

Or prune into a shallow copy of packages list without saving.

- [ ] **Step 4: Run route tests — expect PASS**

Run: `pytest tests/test_routes.py -v`

- [ ] **Step 5: Commit**

```bash
git add backend/api/routes.py backend/api/schemas.py tests/test_routes.py
git commit -m "feat: serve report from URI store; remove in-app rebuild APIs"
```

---

### Task 5: Frontend — remove refresh controls

**Files:**
- Modify: `frontend/src/components/VersionTable.vue`
- Modify: `frontend/src/App.vue`
- Modify: `frontend/src/composables/useApi.js`

- [ ] **Step 1: Remove `refreshPackage` from `useApi.js`**

Delete the `refreshPackage` function entirely.

- [ ] **Step 2: Strip refresh UI from `VersionTable.vue`**

- Remove the first `<td>` with the ↻ button
- Remove matching empty `<th>` if present
- Remove props `refreshing` and emit `refresh`

- [ ] **Step 3: Strip refresh logic from `App.vue`**

- Remove `refreshPackage` import/usage
- Remove `refreshingPackages`, `refreshRow`
- Remove `:refreshing` / `@refresh` bindings
- In search select path, remove “force live refresh” fallback that calls `refreshPackage`
- Keep empty message pointing at `scripts/refresh_report.py` / cron

- [ ] **Step 4: Lint + build**

Run:

```bash
cd frontend && npm run lint && npm run format:check && npm run build
```

Expected: PASS (warnings OK if pre-existing attribute-order only)

- [ ] **Step 5: Commit**

```bash
git add frontend/src/App.vue frontend/src/components/VersionTable.vue frontend/src/composables/useApi.js
git commit -m "feat: remove in-app package refresh from UI"
```

---

### Task 6: Cron writer — local file or S3 via AWS CLI

**Files:**
- Create: `backend/services/report_output.py`
- Create: `tests/test_report_output.py`
- Modify: `backend/services/report.py` (batch progress callback / `cache_path` becomes destination-aware via `save_report_output`)
- Modify: `scripts/refresh_report.py`
- Modify: `backend/config.py` — add `report_cache_output` (default same as local cache path)
- Modify: `README.md`, `CLAUDE.md`, `compose.yaml`

- [ ] **Step 1: Failing tests for output helper**

```python
# tests/test_report_output.py
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from backend.services.report_output import save_report_output


def test_save_local_atomic(tmp_path: Path):
    dest = tmp_path / "out" / "report-cache.json"
    data = {"packages": [], "generated_at": "2026-01-01T00:00:00Z"}
    save_report_output(str(dest), data)
    assert json.loads(dest.read_text())["generated_at"] == "2026-01-01T00:00:00Z"
    assert not dest.with_suffix(dest.suffix + ".tmp").exists()


def test_save_s3_uses_aws_cli(tmp_path: Path, monkeypatch):
    calls = []

    def fake_run(cmd, check, capture_output=True, text=True):
        calls.append(cmd)
        return MagicMock(returncode=0, stdout="", stderr="")

    monkeypatch.setattr("backend.services.report_output.subprocess.run", fake_run)
    data = {"packages": [{"name": "curl", "status": "unmapped", "upstream": None, "mapped": True, "versions": {}}]}
    save_report_output("s3://my-bucket/driftwatch/report-cache.json", data, staging_dir=tmp_path)
    assert calls, "expected aws s3 cp"
    assert calls[0][0] == "aws"
    assert calls[0][1:3] == ["s3", "cp"]
    assert calls[0][-1] == "s3://my-bucket/driftwatch/report-cache.json"
    # staging file was written
    staged = list(tmp_path.glob("*.json"))
    assert staged
```

- [ ] **Step 2: Run — expect FAIL**

Run: `pytest tests/test_report_output.py -v`

- [ ] **Step 3: Implement `save_report_output`**

```python
# backend/services/report_output.py
from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from backend.services.report_cache import save_report_cache

logger = logging.getLogger(__name__)


def save_report_output(
    destination: str,
    data: dict[str, Any],
    *,
    staging_dir: Path | None = None,
) -> None:
    """Write report JSON to a local path or publish to s3:// via AWS CLI."""
    dest = destination.strip()
    parsed = urlparse(dest)
    if parsed.scheme == "s3":
        _save_s3(dest, data, staging_dir=staging_dir)
        return
    if parsed.scheme in ("", "file"):
        path = Path(dest) if parsed.scheme == "" else Path(parsed.path)
        save_report_cache(path, data)
        return
    raise ValueError(f"unsupported report output destination: {dest!r}")


def _save_s3(s3_uri: str, data: dict[str, Any], *, staging_dir: Path | None) -> None:
    if staging_dir is None:
        staging_dir = Path(tempfile.mkdtemp(prefix="driftwatch-report-"))
        cleanup_dir = True
    else:
        staging_dir = Path(staging_dir)
        staging_dir.mkdir(parents=True, exist_ok=True)
        cleanup_dir = False
    stage = staging_dir / "report-cache.json"
    try:
        save_report_cache(stage, data)
        cmd = ["aws", "s3", "cp", str(stage), s3_uri]
        logger.info("Publishing report cache → %s", s3_uri)
        subprocess.run(cmd, check=True, capture_output=True, text=True)
    finally:
        if cleanup_dir:
            stage.unlink(missing_ok=True)
            staging_dir.rmdir()
```

Wire `build_report(..., cache_destination=...)` so each batch calls `save_report_output` instead of `save_report_cache(Path)`. Keep a stable staging dir for the whole run when destination is S3 (pass one temp dir into `build_report`).

- [ ] **Step 4: Update `scripts/refresh_report.py`**

```python
parser.add_argument(
    "--output",
    default=settings.report_cache_output,
    help="Local path or s3://bucket/key (S3 uses `aws s3 cp`)",
)
# ...
await build_report(..., cache_destination=args.output)
```

Config:

```python
report_cache_output: str = str(_PROJECT_ROOT / "data" / "report-cache.json")
```

Env: `DRIFTWATCH_REPORT_CACHE_OUTPUT`.

Cron examples in docstring:

```text
# local
0 6 * * * cd /path/to/driftwatch && .venv/bin/python scripts/refresh_report.py

# S3 (requires aws CLI + credentials)
0 6 * * * cd /path/to/driftwatch && .venv/bin/python scripts/refresh_report.py --output s3://bucket/driftwatch/report-cache.json
```

- [ ] **Step 5: Docs + compose**

README/CLAUDE:

| `DRIFTWATCH_REPORT_CACHE_URI` | read source for the web app |
| `DRIFTWATCH_REPORT_CACHE_TTL_HOURS` | in-memory TTL |
| `DRIFTWATCH_REPORT_CACHE_OUTPUT` | cron writer destination (path or `s3://`) |

Note: for S3 deploys set URI and OUTPUT to the same `s3://…` (app reads via fetcher/boto3 or HTTPS; writer uses AWS CLI).

Remove in-app rebuild API docs.

compose: pass `DRIFTWATCH_REPORT_CACHE_OUTPUT` for the refresh service (default `/app/data/report-cache.json`).

- [ ] **Step 6: Tests PASS + commit**

```bash
pytest tests/test_report_output.py tests/test_report.py -v
git add backend/services/report_output.py backend/services/report.py scripts/refresh_report.py backend/config.py tests/test_report_output.py README.md CLAUDE.md compose.yaml
git commit -m "feat: refresh script writes local path or S3 via aws CLI"
```

---

### Task 7: Full verification

- [ ] **Step 1: Backend tests**

Run: `pytest -v`  
Expected: all PASS

- [ ] **Step 2: Frontend CI parity**

Run: `cd frontend && npm run lint && npm run format:check && npm run build`  
Expected: PASS

- [ ] **Step 3: Manual smoke (local file URI)**

```bash
# ensure data/report-cache.json exists (or run scripts/refresh_report.py if feasible)
DRIFTWATCH_REPORT_CACHE_URI=data/report-cache.json \
DRIFTWATCH_REPORT_CACHE_TTL_HOURS=6 \
python -m backend.main
# curl http://localhost:8000/api/report?limit=1 → 200 with packages or empty list
# curl -X POST http://localhost:8000/api/report/refresh → 404/405
```

- [ ] **Step 4: Final commit only if leftover fixes**

```bash
git status
# commit any leftover test/doc fixes
```

---

## Spec coverage checklist

| Spec requirement | Task |
| --- | --- |
| `REPORT_CACHE_URI` path/file/https/s3 | 1, 3 |
| TTL hours in-memory snapshot | 2, 3 |
| Lazy fetch + single-flight | 2 |
| Stale serve on re-fetch failure | 2 |
| First-load failure → 503 | 2, 4 |
| Read APIs unchanged shapes | 4 |
| Remove report refresh / package row refresh / live-fetch | 4, 5 |
| Cron writer local path or s3:// via aws CLI | 6 |
| No force-refresh | (none added) |
| Docs migration | 6 |

## Self-review notes

- `parse_report_cache` name is consistent across Task 2+.
- `ReportStoreError` → HTTP 503 only.
- Prune must not write to remote URIs.
- `boto3` optional via `[s3]` extra; unsupported without install raises clear error.
- `POST /api/packages/refresh` intentionally kept (ELN list file, not report rebuild).
- Writer uses **AWS CLI** for S3, not boto3; app fetcher may still use boto3 for `s3://` reads.
