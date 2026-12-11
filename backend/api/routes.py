import logging
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request

from backend.api.schemas import (
    ConfigResponse,
    DistroInfo,
    PackageRow,
    RefreshPackagesResponse,
    RefreshReportResponse,
    RefreshStatusResponse,
    ReportPageResponse,
    ReportSummary,
    SuggestItem,
    SuggestResponse,
)
from backend.services.koji import KOJI_COLUMNS
from backend.services.packages import load_package_names, refresh_packages_file
from backend.services.report import build_package_row, build_report, package_row_found
from backend.services.report_cache import (
    find_package,
    load_report_cache,
    query_packages,
    save_report_cache,
    suggest_packages,
    upsert_package,
)
from backend.services.report_seed import ensure_report_cache_seeded

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

PAGE_SIZE = 30


def _eln_package_names(settings) -> set[str]:
    """Allowed package names: Content Resolver ELN list minus ignore.txt."""
    return set(load_package_names(Path(settings.packages_file), Path(settings.ignore_file)))


def _prune_non_eln_packages(data: dict, allowed: set[str]) -> tuple[dict, int]:
    """Drop cache rows that are not on the ELN package list.

    If the allow-list is empty (e.g. packages.txt missing from the image),
    skip pruning so a seeded HTTPS cache is not wiped to zero rows.
    """
    from backend.services.report_cache import _summarize

    packages = data.get("packages") or []
    if not allowed:
        return {**data, "summary": _summarize(packages)}, 0
    kept = [p for p in packages if p.get("name") in allowed]
    removed = len(packages) - len(kept)
    if removed:
        data = {**data, "packages": kept, "summary": _summarize(kept)}
    else:
        data = {**data, "summary": _summarize(packages)}
    return data, removed


def _finalize_cache_data(data: dict, cache_path: Path, allowed: set[str], mem) -> dict:
    data, removed = _prune_non_eln_packages(data, allowed)
    if removed:
        save_report_cache(cache_path, data)
    if data.get("packages"):
        mem.set("report_json", data)
    return data


def _load_cache_data(request: Request):
    settings = request.app.state.settings
    cache_path = Path(settings.report_cache_file)
    mem = request.app.state.cache
    allowed = _eln_package_names(settings)

    if request.app.state.refresh_running:
        data = load_report_cache(cache_path)
        data = ensure_report_cache_seeded(settings, data)
        return _finalize_cache_data(data, cache_path, allowed, mem), cache_path

    data = mem.get("report_json")
    if data is None:
        data = load_report_cache(cache_path)
        data = ensure_report_cache_seeded(settings, data)
        data = _finalize_cache_data(data, cache_path, allowed, mem)
    else:
        data = _finalize_cache_data(data, cache_path, allowed, mem)
    return data, cache_path


@router.get("/report", response_model=ReportPageResponse)
async def get_report(
    request: Request,
    offset: int = Query(0, ge=0),
    limit: int = Query(PAGE_SIZE, ge=1, le=100),
    q: str | None = Query(None, description="Substring match on package name"),
    mapped: bool | None = Query(None, description="Filter by Anitya Fedora mapping (false = no Fedora mapping)"),
    status: str | None = Query(
        None,
        pattern="^(current|behind|unmapped)$",
        description="Filter by freshness status",
    ),
):
    """Serve a page (or search hits) from the on-disk JSON report cache.

    Live-fetch is only for ELN package names (packages.txt) missing from the
    cache mid-refresh — never for arbitrary search strings.
    """
    data, cache_path = _load_cache_data(request)
    live_fetched = False
    settings = request.app.state.settings
    allowed = _eln_package_names(settings)

    needle = (q or "").strip()
    # Only live-fetch ELN packages missing from cache (e.g. mid-batch refresh).
    min_live = 2
    if len(needle) >= min_live and needle in allowed and find_package(data, needle) is None:
        async with request.app.state.cache_lock:
            data = load_report_cache(cache_path)
            data, _ = _prune_non_eln_packages(data, allowed)
            if find_package(data, needle) is None:
                logger.info("Live-fetching ELN package missing from cache: %s", needle)
                row = await build_package_row(needle, request.app.state.anitya, request.app.state.koji)
                if package_row_found(row):
                    data = upsert_package(data, row)
                    save_report_cache(cache_path, data)
                    request.app.state.cache.set("report_json", data)
                    live_fetched = True

    page = query_packages(data, offset=offset, limit=limit, q=q, mapped=mapped, status=status)
    if live_fetched and needle:
        exact = find_package(data, needle)
        if exact and (mapped is None or exact.get("mapped") is mapped):
            if status is None or exact.get("status") == status:
                if not any(p.get("name", "").lower() == needle.lower() for p in page["packages"]):
                    page["packages"] = sorted(
                        [*page["packages"], exact],
                        key=lambda p: p["name"].lower(),
                    )
                    page["total"] = max(page["total"], len(page["packages"]))

    return ReportPageResponse(
        generated_at=page["generated_at"],
        summary=ReportSummary(**page["summary"]),
        offset=page["offset"],
        limit=page["limit"],
        total=page["total"],
        has_more=page["has_more"],
        query=page["query"],
        packages=[PackageRow(**p) for p in page["packages"]],
        warning=None,
        live_fetched=live_fetched,
    )


async def _run_report_refresh(app) -> None:
    settings = app.state.settings
    path = Path(settings.report_cache_file)
    app.state.refresh_running = True
    app.state.refresh_error = None
    try:
        names = load_package_names(Path(settings.packages_file), Path(settings.ignore_file))
        if not names:
            app.state.refresh_error = "No packages to report on"
            return
        logger.info("Background report refresh starting (%s packages)", len(names))
        raw = await build_report(
            names,
            app.state.anitya,
            app.state.koji,
            packages_source=settings.packages_file,
            batch_size=settings.report_batch_size,
            concurrency=settings.report_batch_concurrency,
            pause_seconds=settings.report_batch_pause_seconds,
            cache_path=path,
            cache_lock=app.state.cache_lock,
        )
        app.state.cache.clear()
        app.state.cache.set("report_json", raw)
        logger.info("Background report refresh complete → %s", path)
    except Exception as exc:
        logger.exception("Background report refresh failed")
        app.state.refresh_error = str(exc)
    finally:
        app.state.refresh_running = False


@router.post("/report/package/{name}", response_model=PackageRow)
async def refresh_one_package(name: str, request: Request):
    """Live-refresh a single ELN package and upsert it into the JSON cache."""
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Package name required")

    settings = request.app.state.settings
    if name not in _eln_package_names(settings):
        raise HTTPException(
            status_code=404,
            detail=(f"Package '{name}' is not on the ELN Content Resolver list (checkrel only tracks ELN packages)."),
        )

    cache_path = Path(settings.report_cache_file)

    try:
        row = await build_package_row(name, request.app.state.anitya, request.app.state.koji)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if not package_row_found(row):
        raise HTTPException(
            status_code=404,
            detail=(f"Package '{name}' was not found in Anitya or Koji (no mapping and no distro versions)."),
        )

    async with request.app.state.cache_lock:
        data = load_report_cache(cache_path)
        data, _ = _prune_non_eln_packages(data, _eln_package_names(settings))
        data = upsert_package(data, row)
        save_report_cache(cache_path, data)
        request.app.state.cache.set("report_json", data)

    return PackageRow(**row)


@router.post("/report/refresh", response_model=RefreshReportResponse, status_code=202)
async def refresh_report(request: Request, background_tasks: BackgroundTasks):
    """Start a batched rebuild of report-cache.json in the background.

    Returns immediately (202) so proxies don't 502 on long builds.
    Poll GET /api/report/refresh/status or watch the JSON file grow.
    """
    if request.app.state.refresh_running:
        return RefreshReportResponse(
            status="already_running",
            path=request.app.state.settings.report_cache_file,
            message="A report refresh is already in progress",
        )

    background_tasks.add_task(_run_report_refresh, request.app)
    return RefreshReportResponse(
        status="started",
        path=request.app.state.settings.report_cache_file,
        message=("Batched refresh started in background. Partial results are written after each batch."),
    )


@router.get("/report/refresh/status", response_model=RefreshStatusResponse)
async def refresh_status(request: Request):
    settings = request.app.state.settings
    path = Path(settings.report_cache_file)
    data = load_report_cache(path)
    summary = data.get("summary")
    return RefreshStatusResponse(
        running=bool(request.app.state.refresh_running),
        error=getattr(request.app.state, "refresh_error", None),
        path=str(path),
        generated_at=data.get("generated_at"),
        summary=ReportSummary(**summary) if summary else None,
        build=data.get("build"),
    )


@router.api_route(
    "/packages/refresh",
    methods=["GET", "POST"],
    response_model=RefreshPackagesResponse,
)
async def refresh_packages(request: Request):
    """Fetch ELN source package names from content-resolver and rewrite packages.txt."""
    settings = request.app.state.settings
    try:
        result = await refresh_packages_file(Path(settings.packages_file), settings.packages_url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    request.app.state.cache.clear()
    return RefreshPackagesResponse(
        count=int(result["count"]),
        path=str(result["path"]),
        source_url=str(result["source_url"]),
        cache_cleared=True,
    )


@router.get("/suggest", response_model=SuggestResponse)
async def suggest(
    request: Request,
    q: str = Query(..., min_length=1),
    limit: int = Query(12, ge=1, le=30),
):
    """Autocomplete suggestions from the report cache (ranked; light typo tolerance)."""
    data, _ = _load_cache_data(request)
    rows = suggest_packages(data, q, limit=limit)
    return SuggestResponse(
        query=q,
        suggestions=[
            SuggestItem(
                name=r["name"],
                upstream=r.get("upstream"),
                status=r.get("status"),
            )
            for r in rows
        ],
    )


@router.get("/config", response_model=ConfigResponse)
async def get_config(request: Request):
    settings = request.app.state.settings
    return ConfigResponse(
        distros=[DistroInfo(key=c["key"], label=c["label"], default_visible=True) for c in KOJI_COLUMNS],
        cache_ttl_minutes=settings.cache_ttl_minutes,
        page_size=PAGE_SIZE,
    )
