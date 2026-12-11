import pytest
from httpx import ASGITransport, AsyncClient

from backend.config import Settings
from backend.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        anitya_base_url="https://release-monitoring.org",
        report_cache_file=str(tmp_path / "report-cache.json"),
        packages_file=str(tmp_path / "packages.txt"),
        ignore_file=str(tmp_path / "ignore.txt"),
        refresh_interval_hours=0,
    )


@pytest.fixture
def app(settings):
    return create_app(settings=settings)


@pytest.fixture
async def client(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
