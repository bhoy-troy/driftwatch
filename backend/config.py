from pathlib import Path

from pydantic_settings import BaseSettings

_PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    title: str = "Driftwatch"
    cache_ttl_minutes: int = 20
    anitya_base_url: str = "https://release-monitoring.org"
    koji_url: str = "https://koji.fedoraproject.org/kojihub"
    packages_file: str = str(_PROJECT_ROOT / "data" / "packages.txt")
    ignore_file: str = str(_PROJECT_ROOT / "data" / "ignore.txt")
    report_cache_file: str = str(_PROJECT_ROOT / "data" / "report-cache.json")
    report_cache_url: str = ""
    packages_url: str = "https://tiny.distro.builders/view-all-source-package-name-list--view-eln.txt"
    # Report refresh throttling (Anitya/Koji)
    report_batch_size: int = 10
    report_batch_concurrency: int = 2
    report_batch_pause_seconds: float = 3.0
    host: str = "0.0.0.0"
    port: int = 8000

    model_config = {"env_prefix": "DRIFTWATCH_"}
