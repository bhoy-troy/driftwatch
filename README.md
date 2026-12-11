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

Railway can run the existing multi-stage `Dockerfile`. Free tier is enough for a read-mostly UI if you persist the report cache on a volume (0.5 GB is plenty for `report-cache.json`).

### Dashboard steps

1. **New project** → **Deploy from GitHub** → select this repo (branch `main`).
2. Railway should detect the `Dockerfile`. Deploy the web service (no separate worker needed for serving).
3. **Volumes** → add a volume, mount path **`/data`** (size within Free plan limits, e.g. 0.5 GB).
4. **Variables** → set at least:

| Variable | Value |
| --- | --- |
| `DRIFTWATCH_REPORT_CACHE_FILE` | `/data/report-cache.json` |
| `DRIFTWATCH_REPORT_CACHE_URL` | `https://tiny.distro.builders/driftwatch/report-cache.json` |

`PORT` is set by Railway automatically; the container listens on `$PORT` (falls back to `8000` locally).

5. **Settings → Networking** → **Generate domain**.

On first boot the app seeds `/data/report-cache.json` from `DRIFTWATCH_REPORT_CACHE_URL` if the volume file is missing or empty. Later deploys/restarts reuse the volume file.

### Notes

- **Sleep / cold start:** Free/hobby services may sleep when idle; the first request after sleep can be slow. That is fine for occasional browsing.
- **Seed URL:** Prefer the `driftwatch/` path above. If you still host the JSON on `tiny.distro.builders`, keep any Content Resolver (CloudFront) exclude/allow rules needed so anonymous HTTPS fetch works.
- Optional: lower batch settings if you use in-app full refresh on a small instance (`DRIFTWATCH_REPORT_BATCH_SIZE`, `DRIFTWATCH_REPORT_BATCH_CONCURRENCY`, `DRIFTWATCH_REPORT_BATCH_PAUSE_SECONDS`).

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

The UI reads **`data/report-cache.json`**. Populate or rebuild it with:

```bash
# 1) Update ELN source package names from Content Resolver
python scripts/refresh_packages.py

# 2) Rebuild the JSON report (batched; prefer CLI/cron for full runs)
python scripts/refresh_report.py
python scripts/refresh_report.py --batch-size 5 --concurrency 1 --pause 5
```

Via API (background rebuild; poll status):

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
| `DRIFTWATCH_REPORT_CACHE_FILE` | `data/report-cache.json` | Persisted report JSON |
| `DRIFTWATCH_REPORT_CACHE_URL` | _(empty)_ | Optional HTTPS/S3/file URL used to seed `REPORT_CACHE_FILE` at startup (if the local file is missing) and again when serving if the cache is still empty (e.g. startup 404 that later succeeds). Retries while empty use a single-flight lock and a short backoff after failures. |
| `DRIFTWATCH_PACKAGES_URL` | Content Resolver ELN list URL | Package list source |
| `DRIFTWATCH_REPORT_BATCH_SIZE` | `10` | Packages per refresh batch |
| `DRIFTWATCH_REPORT_BATCH_CONCURRENCY` | `2` | Parallelism within a batch |
| `DRIFTWATCH_REPORT_BATCH_PAUSE_SECONDS` | `3` | Pause between batches |
| `DRIFTWATCH_HOST` | `0.0.0.0` | Bind host |
| `DRIFTWATCH_PORT` | `8000` | Bind port (`PORT` is also honored when `DRIFTWATCH_PORT` is unset — Railway) |

`compose.yaml` also accepts `REFRESH_INTERVAL` for the optional refresh service (default `6h`).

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
