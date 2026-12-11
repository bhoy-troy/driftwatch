# Driftwatch

Web app that reports **Fedora ELN package freshness** versus upstream.

It compares [Anitya](https://release-monitoring.org/) upstream versions to [Koji](https://koji.fedoraproject.org/koji/) builds for:

| Column | Koji tag |
| --- | --- |
| Rawhide | `rawhide` |
| F45 | `f45-updates` |
| EPEL10 | `epel10` |
| ELN | `eln` |

The package list comes from [Content Resolver](https://tiny.distro.builders/) ELN source packages (~2.2k names in `data/packages.txt`):

https://tiny.distro.builders/view-all-source-package-name-list--view-eln.txt

**Driftwatch only tracks that ELN set** — packages not on the Content Resolver list are not added by search or live refresh.

## How versions are resolved

Each row uses the **Fedora / ELN package name**. Upstream and distro columns are filled independently:

| Column | Source | How |
| --- | --- | --- |
| **Upstream** | [Anitya](https://release-monitoring.org/) | **Fedora package mapping only** (ecosystem used to pick the correct project id) |
| **Rawhide / F45 / EPEL10 / ELN** | [Koji](https://koji.fedoraproject.org/koji/) | Latest build for that package name on each tag |

If Anitya has no Fedora mapping for a package, Upstream stays blank (`unmapped`) — Driftwatch does **not** guess via same-named projects or other distros (that wrongly attached e.g. rust `curl` or PyPI `crontabs`).

### Links in the table

| UI element | Destination |
| --- | --- |
| Package name | Anitya project page when the Fedora mapping’s project id is known; plain text otherwise |
| Upstream cell (version or `—`) | Fedora dist-git: `https://src.fedoraproject.org/rpms/<name>` |

## Features

- Freshness table populated via paginated API calls (30 packages per request)
- Status filter: **All / Current / Behind**
- Dedicated page for packages with no Rawhide Anitya mapping (`/#/unmapped`)
- Search / suggest; per-row refresh and full report rebuild

## Requirements

- Python **3.14+**
- Node.js **22+** (frontend build / Vite + [Tailwind CSS](https://tailwindcss.com/) v4)
- [Podman](https://podman.io/) + Compose (optional, for container runs)

## Quick start (container)

```bash
podman compose build
podman compose up driftwatch
```

Open [http://localhost:8000](http://localhost:8000).

`./data` is mounted into the container so `packages.txt`, `ignore.txt`, and `report-cache.json` persist.

Optional one-shot refresh service:

```bash
podman compose run --rm refresh
```

Cron-oriented publish (ephemeral `/tmp/driftwatch` → S3 → cleanup):

```bash
DRIFTWATCH_S3_URI=s3://my-bucket/driftwatch/ ./scripts/publish_report.sh
```

See `ansible/README.md` for installing the refresh cron via the `driftwatch_refresh` role.

## Deploy on Railway

Railway can run the existing multi-stage `Dockerfile`. Persist the report cache on a **mounted volume** (no S3 required). 0.5 GB is plenty for `report-cache.json`.

The web process itself rebuilds the cache on a timer (`DRIFTWATCH_REFRESH_INTERVAL_HOURS`, default **6**) and writes to the volume path. There is no separate worker.

### Dashboard steps

1. **New project** → **Deploy from GitHub** → select this repo (branch `main`).
2. Railway should detect the `Dockerfile`. Deploy the web service.
3. **Volumes** → add a volume, mount path **`/data`** (size within Free plan limits, e.g. 0.5 GB).
4. **Variables** → set at least:

| Variable | Value |
| --- | --- |
| `DRIFTWATCH_REPORT_CACHE_FILE` | `/data/report-cache.json` |

Recommended (optional) on a small instance:

| Variable | Example | Notes |
| --- | --- | --- |
| `DRIFTWATCH_REFRESH_INTERVAL_HOURS` | `6` | `0` disables in-process rebuilds |
| `DRIFTWATCH_REPORT_BATCH_SIZE` | `5` | Rate-limit friendliness |
| `DRIFTWATCH_REPORT_BATCH_CONCURRENCY` | `1` | |
| `DRIFTWATCH_REPORT_BATCH_PAUSE_SECONDS` | `5` | |

`PORT` is set by Railway automatically; the container listens on `$PORT` (falls back to `8000` locally).

`DRIFTWATCH_REPORT_CACHE_URL` is **optional** and unused for a volume-only deploy. If set, it can still seed the local file when the cache is missing/empty (e.g. bootstrap from an HTTPS JSON URL). Prefer leaving it unset and letting the in-process refresh populate the volume.

5. **Settings → Networking** → **Generate domain**.

On first boot with an empty volume, the app starts a full rebuild into `/data/report-cache.json`. Later deploys/restarts reuse the volume file and only rebuild on the interval (or via `POST /api/report/refresh`).

### Honest caveats (volume-only / free tier)

- A full rebuild covers ~2k ELN packages (Anitya + Koji) and can take a **long** time — often longer than a Railway free-tier boot/health window on a cold empty volume.
- While the first rebuild runs, the UI may show an empty or partial cache (partial JSON is written after each batch).
- Interval refresh is similarly heavy; a sleeping free-tier service will not keep the cache “fresh” while asleep.
- Still workable for occasional browsing once a complete `report-cache.json` exists on the volume.

## Local development

### Backend

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m backend.main
```

API + (after a frontend build) static UI: [http://localhost:8000](http://localhost:8000).

### Frontend (Vite, hot reload)

```bash
cd frontend
npm install
npm run dev
```

Vite serves on [http://localhost:5173](http://localhost:5173) and proxies `/api` to the backend on `:8000`.

### Tests and lint

```bash
source .venv/bin/activate
python -m pytest -v
ruff check .
ruff format .
ruff format --check .
```

Frontend:

```bash
cd frontend
npm run lint
npm run format:check
npm run build
```

GitHub Actions (`.github/workflows/ci.yml`) runs ruff, pytest, and the frontend build on pushes/PRs to `main`.

## Refresh data

The UI reads **`data/report-cache.json`** (or `DRIFTWATCH_REPORT_CACHE_FILE`). Ways to populate it:

1. **In-process (Railway / single container):** with `DRIFTWATCH_REFRESH_INTERVAL_HOURS` > 0 (default 6), the FastAPI lifespan rebuilds on startup if the cache is empty/missing, then on that interval. Uses the same batched `build_report` path as the CLI.
2. **CLI / cron:**

```bash
# 1) Update ELN source package names from Content Resolver
python scripts/refresh_packages.py

# 2) Rebuild the JSON report (batched; prefer CLI/cron for full runs)
python scripts/refresh_report.py
python scripts/refresh_report.py --batch-size 5 --concurrency 1 --pause 5
```

3. **API** (background rebuild; poll status; single-flight with the interval loop):

```bash
curl -X POST http://localhost:8000/api/report/refresh
curl http://localhost:8000/api/report/refresh/status
```

## API (overview)

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/api/report?offset=0&limit=30` | Page from on-disk report cache |
| `GET` | `/api/report?q=zip` | Search cache by package name substring |
| `GET` | `/api/report?mapped=false` | Packages with no Rawhide Anitya mapping |
| `GET` | `/api/report?status=current\|behind` | Filter by freshness status |
| `GET` | `/api/suggest?q=zip` | Name suggestions for the search box |
| `GET` | `/api/config` | Distro columns and UI config |
| `POST` | `/api/report/package/{name}` | Live-refresh one ELN package row |
| `POST` | `/api/report/refresh` | Start batched report rebuild (`202`) |
| `GET` | `/api/report/refresh/status` | Rebuild running flag + progress |

## Configuration

All settings use the `DRIFTWATCH_` prefix (see `backend/config.py`).

| Variable | Default | Description |
| --- | --- | --- |
| `DRIFTWATCH_CACHE_TTL_MINUTES` | `20` | In-memory cache TTL |
| `DRIFTWATCH_ANITYA_BASE_URL` | `https://release-monitoring.org` | Anitya base URL |
| `DRIFTWATCH_KOJI_URL` | `https://koji.fedoraproject.org/kojihub` | Koji XML-RPC URL |
| `DRIFTWATCH_PACKAGES_FILE` | `data/packages.txt` | Package list |
| `DRIFTWATCH_IGNORE_FILE` | `data/ignore.txt` | Packages to skip |
| `DRIFTWATCH_REPORT_CACHE_FILE` | `data/report-cache.json` | Persisted report JSON (on Railway: `/data/report-cache.json` on a volume) |
| `DRIFTWATCH_REPORT_CACHE_URL` | _(empty)_ | Optional HTTPS/S3/file URL to seed `REPORT_CACHE_FILE` when missing/empty. Not required for volume-only Railway deploys. |
| `DRIFTWATCH_REFRESH_INTERVAL_HOURS` | `6` | In-process periodic rebuild of `REPORT_CACHE_FILE`. On startup, also rebuilds if the cache is empty/missing. `0` disables. |
| `DRIFTWATCH_PACKAGES_URL` | Content Resolver ELN list URL | Package list source |
| `DRIFTWATCH_REPORT_BATCH_SIZE` | `10` | Packages per refresh batch |
| `DRIFTWATCH_REPORT_BATCH_CONCURRENCY` | `2` | Parallelism within a batch |
| `DRIFTWATCH_REPORT_BATCH_PAUSE_SECONDS` | `3` | Pause between batches |
| `DRIFTWATCH_HOST` | `0.0.0.0` | Bind host |
| `DRIFTWATCH_PORT` | `8000` | Bind port (`PORT` is also honored when `DRIFTWATCH_PORT` is unset — Railway) |

`compose.yaml` also accepts `REFRESH_INTERVAL` for the optional one-shot refresh service (default `6h`).

## Data layout

| Path | Purpose |
| --- | --- |
| `data/packages.txt` | ELN source package names to report |
| `data/ignore.txt` | Names excluded from the report |
| `data/report-cache.json` | Cached rows served by the UI |

## Related links

- [Fedora ELN documentation](https://docs.fedoraproject.org/en-US/eln/)
- [Content Resolver](https://tiny.distro.builders/)
- [Content Resolver ELN SRPM name list](https://tiny.distro.builders/view-all-source-package-name-list--view-eln.txt)
- [Release Monitoring (Anitya)](https://release-monitoring.org/)
- [Fedora Koji](https://koji.fedoraproject.org/koji/)
- [Fedora dist-git (src)](https://src.fedoraproject.org/)
- [Fedora Project](https://fedoraproject.org/)
