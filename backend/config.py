import os
from pathlib import Path
from typing import Any

from pydantic import model_validator
from pydantic_settings import BaseSettings

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    title: str = "Driftwatch"
    cache_ttl_minutes: int = 20
    anitya_base_url: str = "https://release-monitoring.org"
    koji_url: str = "https://koji.fedoraproject.org/kojihub"
    cs_koji_url: str = "https://kojihub.stream.centos.org/kojihub"
    packages_file: str = str(_PROJECT_ROOT / "data" / "packages.txt")
    ignore_file: str = str(_PROJECT_ROOT / "data" / "ignore.txt")
    report_cache_file: str = str(_PROJECT_ROOT / "data" / "report-cache.json")
    report_cache_url: str = ""
    packages_url: str = "https://tiny.distro.builders/view-all-source-package-name-list--view-eln.txt"
    # Report refresh throttling (release-monitoring/Koji)
    report_batch_size: int = 10
    report_batch_concurrency: int = 2
    report_batch_pause_seconds: float = 3.0
    # In-process periodic rebuild of report_cache_file (0 = disabled)
    refresh_interval_hours: float = 6.0
    eln_overrides_url: str = (
        "https://raw.githubusercontent.com/fedora-eln/elnbuildsync-config/production/elnbuildsync_dynamic.yaml"
    )
    mongo_uri: str = ""
    host: str = "0.0.0.0"
    port: int = 8000

    model_config = {"env_prefix": "DRIFTWATCH_"}

    @model_validator(mode="before")
    @classmethod
    def _port_from_platform(cls, data: Any) -> Any:
        """Prefer DRIFTWATCH_PORT; else honor bare PORT (Railway / PaaS)."""
        if not isinstance(data, dict):
            data = {}
        if "port" in data or "DRIFTWATCH_PORT" in os.environ:
            return data
        platform_port = os.environ.get("PORT")
        if platform_port:
            data = {**data, "port": platform_port}
        return data
