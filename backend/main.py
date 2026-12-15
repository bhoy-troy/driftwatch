import asyncio
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.api.routes import router
from backend.config import Settings
from backend.services.anitya import AnityaClient
from backend.services.cache import TTLCache
from backend.services.koji import KojiClient

STATIC_DIR = Path(__file__).parent.parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.services.report_refresh import periodic_report_refresh_loop
    from backend.services.report_seed import seed_report_cache_from_url

    seed_report_cache_from_url(app.state.settings, only_if_missing=True)
    refresh_task = asyncio.create_task(periodic_report_refresh_loop(app))
    try:
        yield
    finally:
        refresh_task.cancel()
        with suppress(asyncio.CancelledError):
            await refresh_task
        await app.state.anitya.close()
        await app.state.koji.close()
        app.state.cache.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        settings = Settings()

    app = FastAPI(title=settings.title, lifespan=lifespan)

    app.state.cache = TTLCache(uri=settings.mongo_uri, ttl_seconds=settings.cache_ttl_minutes * 60)
    app.state.anitya = AnityaClient(base_url=settings.anitya_base_url)
    app.state.koji = KojiClient(url=settings.koji_url, cs_url=settings.cs_koji_url)
    app.state.settings = settings
    app.state.refresh_running = False
    app.state.refresh_error = None
    app.state.cache_lock = asyncio.Lock()
    app.state.refresh_lock = asyncio.Lock()

    app.include_router(router)

    if STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True))

    return app


if __name__ == "__main__":
    import uvicorn

    s = Settings()
    uvicorn.run(
        "backend.main:create_app",
        factory=True,
        host=s.host,
        port=s.port,
        reload=True,
    )
