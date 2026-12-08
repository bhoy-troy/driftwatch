# Design: URI-backed report cache with in-memory TTL

**Date:** 2026-12-08  
**Status:** Approved for implementation planning  
**Repo:** Driftwatch

## Goal

Separate **serving** the freshness report from **building** it.

- The web app loads the full report JSON from a configurable URI (local path, HTTP(S), or S3).
- It keeps that snapshot in memory for a configurable TTL (hours).
- A cron job (or other external process) regenerates the file periodically.
- The web process does not rebuild from Anitya/Koji and has no force-refresh / reload API.

## Decisions (from brainstorming)

| Topic | Choice |
| --- | --- |
| App vs cache writes | **Read-only** web app; cron owns updates |
| Who fetches the URI | **Backend** (not the browser) |
| Force refresh | **None** — TTL only |
| Approach | URI loader + in-memory TTL (approach A) |

## Architecture

```
[cron / scripts/refresh_report.py] --> writes report JSON
        |                              (local path, or s3:// via `aws s3 cp`)
        v
 DRIFTWATCH_REPORT_CACHE_URI  (file path | file:// | https:// | s3://)
        |
        v
[Driftwatch backend] --fetch once--> in-memory snapshot
        |                              valid for TTL hours
        v
 GET /api/report*, suggest, config  --> frontend (unchanged read UX)
```

### Config

| Env var | Default | Meaning |
| --- | --- | --- |
| `DRIFTWATCH_REPORT_CACHE_URI` | project `data/report-cache.json` (path form) | Source of the report JSON |
| `DRIFTWATCH_REPORT_CACHE_TTL_HOURS` | `6` | How long the in-memory snapshot is reused |

Remove reliance on `DRIFTWATCH_REPORT_CACHE_FILE` for the API serve path (migrate callers/docs to `REPORT_CACHE_URI`). Refresh CLI may still accept a local output path for writing.

Plain paths are treated as local filesystem URIs (same as `file://`).

### Load behavior

1. On first read that needs report data, acquire a lock and fetch the **entire** JSON from the URI.
2. Parse, sort packages, recompute summary (existing `report_cache` normalization).
3. Store `{ data, fetched_at }` in process memory (replace path-coupled load/save on the request path).
4. While `now - fetched_at < TTL`, all reads use the snapshot.
5. After TTL expiry, the next read re-fetches the URI under the same lock.

Startup eager fetch is optional; **lazy on first request** is enough.

## Components

### URI fetcher

Small helper used by the in-memory loader:

| Scheme | Behavior |
| --- | --- |
| path / `file://` | Read local file |
| `http://` / `https://` | HTTP GET, expect JSON body |
| `s3://bucket/key` | `GetObject` via default AWS credential chain |

Unsupported schemes → clear configuration error on load.

S3: use standard env/instance role credentials; no UI for keys. Optional dependency or `boto3` only if S3 is configured (implementation detail left to the plan — prefer not requiring boto3 when URI is never `s3://`).

### In-memory store

- Single snapshot per process (multi-replica: each pod caches independently).
- Concurrent first load / refresh: one fetch; waiters share the result.
- Existing in-memory `cache_ttl_minutes` for generic API memoization should not fight this: report serving should key off the URI snapshot TTL, not a second divergent clock. Prefer one source of truth for report data age (`fetched_at` + `REPORT_CACHE_TTL_HOURS`).

### API (read)

Unchanged shapes:

- `GET /api/report` (pagination, `q`, `mapped`, `status`)
- Suggest endpoint(s) as today
- `GET /api/config`

All filter/paginate the in-memory snapshot.

### API (remove write/rebuild from the app)

Disable or remove:

- `POST /api/report/refresh`
- `GET /api/report/refresh/status` (if only used for full rebuild)
- `POST /api/report/package/{name}` (per-row live rebuild + disk upsert)
- Search **live-fetch upsert** when a package is missing from cache

Frontend: remove controls that call those endpoints (per-row refresh, full rebuild). Empty/missing cache messaging should point at regenerating the URI via cron/`scripts/refresh_report.py`, not at an in-app rebuild.

### External writer (cron)

Keep `scripts/refresh_report.py` (and package-list refresh) as the builder. The cron script **owns** writing the finished report to the destination the app will read.

**Output destination** (`--output` / `DRIFTWATCH_REPORT_CACHE_OUTPUT`, defaulting to the local report cache path):

| Destination | How it is written |
| --- | --- |
| Local path | Atomic write to that file (existing `.tmp` + replace behavior); partial writes after each batch stay on disk |
| `s3://bucket/key` | Stage locally (temp file), then publish with the **AWS CLI** (`aws s3 cp …`). No boto3 in the writer. Partial batches update the staging file; upload after each batch (and at the end) so the object stays usable mid-run |

Requires `aws` on `PATH` and normal AWS credentials/config when the destination is S3.

`compose.yaml` refresh service remains optional for local/dev (file output into the mounted volume). Production cron can set output to `s3://…` and point `DRIFTWATCH_REPORT_CACHE_URI` at the same object (or an HTTPS URL to it).

## Error handling

| Situation | Behavior |
| --- | --- |
| First fetch fails (missing, HTTP/S3 error, invalid JSON) | Read APIs return **502/503** with a short message; UI error banner |
| TTL re-fetch fails but prior snapshot exists | **Keep serving stale** snapshot; log warning |
| Unsupported URI scheme | Fail load with explicit config error |
| Concurrent load | Single flight under lock |

No force-refresh env flag. No manual reload endpoint.

## Testing

- Unit: URI parsing (path, `file://`, `https://`, `s3://`); TTL reuse vs expiry; stale-on-refresh-failure.
- Route: report reads from injected snapshot; write/refresh endpoints absent or **405/410**.
- CI: mock fetcher; use `file://` or temp path fixtures. No live S3.

## Out of scope

- Browser-direct fetch of the cache URI
- Force-refresh / bypass-TTL API or env flag
- Changing packages.txt / ignore.txt to URIs (report cache only)
- Implementing S3 upload via boto3 in the writer (AWS CLI only)

## Migration notes

- Document rename: `DRIFTWATCH_REPORT_CACHE_FILE` → `DRIFTWATCH_REPORT_CACHE_URI`.
- Local default path keeps current developer workflow (`data/report-cache.json`).
- Update README / CLAUDE.md / compose env examples.
