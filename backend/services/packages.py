import logging
from pathlib import Path

import httpx
import yaml

logger = logging.getLogger(__name__)

_eln_overrides_cache = None
_package_names_cache: list[str] | None = None

DEFAULT_PACKAGES_URL = "https://tiny.distro.builders/view-all-source-package-name-list--view-eln.txt"


def _read_names(path: Path) -> list[str]:
    if not path.is_file():
        return []
    return parse_package_names(path.read_text())


def parse_package_names(text: str) -> list[str]:
    logger.info("Parsing package names")
    names: list[str] = []
    seen: set[str] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line in seen:
            continue
        seen.add(line)
        names.append(line)
        logger.info("Parsed %s names", len(names))
    return names


def load_package_names(packages_file: Path, ignore_file: Path) -> list[str]:
    logger.info("Loading package names")
    ignored = set(_read_names(ignore_file))
    return [n for n in _read_names(packages_file) if n not in ignored]


def write_packages_file(path: Path, names: list[str], source_url: str) -> None:
    logger.info("Writing packages file at %s", path)
    path.parent.mkdir(parents=True, exist_ok=True)
    header = f"# ELN source packages from content-resolver\n# Source: {source_url}\n# Count: {len(names)}\n"
    path.write_text(header + "\n".join(names) + "\n")


async def get_package_names(url: str, ignore_file: Path) -> list[str]:
    """Fetch ELN package names from URL (cached in-process), minus ignore list."""
    global _package_names_cache
    if _package_names_cache is not None:
        return _package_names_cache
    names = await fetch_package_names(url)
    ignored = set(_read_names(ignore_file))
    result = [n for n in names if n not in ignored]
    _package_names_cache = result
    logger.info("Loaded %d ELN package names from %s", len(result), url)
    return result


async def fetch_eln_overrides(url: str) -> dict[str, str]:
    """Fetch ELN→Fedora package rename map from elnbuildsync-config YAML.

    Returns ``{eln_name: fedora_name}`` for packages that differ between ELN
    and Fedora (e.g. ``{"ipa": "freeipa"}``).  Result is cached in-process.
    """
    global _eln_overrides_cache
    if _eln_overrides_cache is not None:
        return _eln_overrides_cache
    if not url:
        return {}
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
        data = yaml.safe_load(resp.text)
        overrides = (data.get("components") or {}).get("overrides") or {}
        result = {
            eln_name: entry["upstream_name"]
            for eln_name, entry in overrides.items()
            if isinstance(entry, dict) and "upstream_name" in entry
        }
        _eln_overrides_cache = result
        logger.info("Loaded %d ELN overrides: %s", len(result), result)
        return result
    except Exception:
        logger.warning("Failed to fetch ELN overrides from %s", url, exc_info=True)
        return {}


async def fetch_package_names(url: str) -> list[str]:
    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        logger.info("Fetching %s", url)
        resp = await client.get(url)
        resp.raise_for_status()
    names = parse_package_names(resp.text)
    if not names:
        raise ValueError(f"No package names found at {url}")
    return names


async def refresh_packages_file(packages_file: Path, url: str) -> dict[str, int | str]:
    logger.info(f"Refreshing {url}")
    names = await fetch_package_names(url)
    write_packages_file(packages_file, names, url)
    logger.info("Refreshed %s, found %s", url, len(names))
    return {"count": len(names), "path": str(packages_file), "source_url": url}
