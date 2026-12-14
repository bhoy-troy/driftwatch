import asyncio
import logging

import httpx

logger = logging.getLogger(__name__)


class AnityaClient:
    def __init__(self, base_url: str, *, max_retries: int = 4):
        self._base_url = base_url.rstrip("/")
        self._max_retries = max_retries
        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=30.0)

    async def _get_json(self, path: str, params: dict) -> dict:
        last_exc: Exception | None = None
        for attempt in range(self._max_retries):
            try:
                resp = await self._client.get(path, params=params)
                if resp.status_code in {429, 500, 502, 503, 504}:
                    last_exc = httpx.HTTPStatusError(
                        f"release-monitoring HTTP {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                    wait = 2**attempt
                    logger.warning(
                        "release-monitoring %s for %s — retry in %ss",
                        resp.status_code,
                        params,
                        wait,
                    )
                    await asyncio.sleep(wait)
                    continue
                resp.raise_for_status()
                return resp.json()
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                wait = 2**attempt
                logger.warning(
                    "release-monitoring transport error %s — retry in %ss: %s",
                    params,
                    wait,
                    exc,
                )
                await asyncio.sleep(wait)
        if last_exc:
            raise last_exc
        return {}

    async def get_package_mapping(self, package_name: str, distribution: str | None = "Fedora") -> dict | None:
        """Look up a package→project mapping for a distribution (default Fedora)."""
        params: dict = {"name": package_name}
        if distribution is not None:
            params["distribution"] = distribution
        data = await self._get_json("/api/v2/packages/", params)
        items = data.get("items", [])
        return items[0] if items else None

    async def get_project_by_name(
        self, name: str, *, ecosystem: str | None = None
    ) -> dict | None:
        """Look up a release-monitoring project by name (and ecosystem when known).

        Multiple release-monitoring projects can share a name (e.g. curl C library vs crates.io).
        Prefer passing ``ecosystem`` from the Fedora package mapping so we never
        attach an unrelated same-name project.
        """
        params: dict = {"name": name, "items_per_page": 25}
        if ecosystem:
            params["ecosystem"] = ecosystem
        data = await self._get_json("/api/v2/projects/", params)
        items = data.get("items") or []
        needle = name.lower()
        for item in items:
            if item.get("name", "").lower() != needle:
                continue
            if ecosystem and item.get("ecosystem") != ecosystem:
                continue
            return item
        return None

    async def get_upstream_version(self, package_name: str) -> str | None:
        """Upstream version from the Fedora package mapping only.

        No same-name project or other-distro fallbacks — those attach the wrong
        upstream for packages like crontabs / ambiguous names like curl.
        """
        mapping = await self.get_package_mapping(package_name, "Fedora")
        if mapping is None:
            return None
        return mapping.get("stable_version") or mapping.get("version")

    async def close(self):
        await self._client.aclose()
