import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.api.routes import router
from backend.config import Settings
from backend.services.anitya import AnityaClient
from backend.services.cache import TTLCache
from backend.services.koji import KojiClient

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent.parent / "static"


def _seed_cache_from_url(settings: Settings) -> None:
    """Download report-cache.json from a remote URL if no local copy exists."""
    path = Path(settings.report_cache_file)
    if path.is_file() or not settings.report_cache_url:
        return
    try:
        from backend.services.uri_fetch import fetch_bytes

        logger.info("Seeding report cache from %s", settings.report_cache_url)
        raw = fetch_bytes(settings.report_cache_url)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        logger.info("Seeded report cache → %s", path)
    except Exception as exc:
        logger.warning("Failed to seed report cache: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    _seed_cache_from_url(app.state.settings)
    yield
    await app.state.anitya.close()
    await app.state.koji.close()


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        settings = Settings()

    app = FastAPI(title=settings.title, lifespan=lifespan)

    app.state.cache = TTLCache(ttl_seconds=settings.cache_ttl_minutes * 60)
    app.state.anitya = AnityaClient(base_url=settings.anitya_base_url)
    app.state.koji = KojiClient(url=settings.koji_url)
    app.state.settings = settings
    app.state.refresh_running = False
    app.state.refresh_error = None
    app.state.cache_lock = asyncio.Lock()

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
