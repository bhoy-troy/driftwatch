import pytest
import respx
from httpx import Response

from backend.services import packages as pkg_mod
from backend.services.packages import fetch_eln_overrides

SAMPLE_YAML = """\
components:
  autopackagelist:
    view: [eln]
  overrides:
    fips-provider-next:
      upstream_name: fips-provider
    ipa:
      upstream_name: freeipa
    restore:
      upstream_name: dump
"""


@pytest.fixture(autouse=True)
def _clear_cache():
    """Reset module-level cache between tests."""
    pkg_mod._eln_overrides_cache = None
    yield
    pkg_mod._eln_overrides_cache = None


class TestFetchElnOverrides:
    @respx.mock
    async def test_parses_overrides(self):
        respx.get("https://example.com/config.yaml").mock(return_value=Response(200, text=SAMPLE_YAML))
        result = await fetch_eln_overrides("https://example.com/config.yaml")
        assert result == {
            "fips-provider-next": "fips-provider",
            "ipa": "freeipa",
            "restore": "dump",
        }

    @respx.mock
    async def test_caches_result(self):
        route = respx.get("https://example.com/config.yaml").mock(return_value=Response(200, text=SAMPLE_YAML))
        await fetch_eln_overrides("https://example.com/config.yaml")
        await fetch_eln_overrides("https://example.com/config.yaml")
        assert route.call_count == 1

    @respx.mock
    async def test_returns_empty_on_failure(self):
        respx.get("https://example.com/config.yaml").mock(return_value=Response(500))
        result = await fetch_eln_overrides("https://example.com/config.yaml")
        assert result == {}

    async def test_returns_empty_for_blank_url(self):
        result = await fetch_eln_overrides("")
        assert result == {}
