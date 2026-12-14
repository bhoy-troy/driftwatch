import httpx
import pytest
import respx

from backend.services.anitya import AnityaClient
from backend.services.report import build_package_row, compute_status, package_row_found, summarize


class FakeKoji:
    async def get_versions_for_package(self, name: str, **kwargs):
        return {
            "rawhide": "4.1.8",
            "f45": "4.1.8",
            "epel10": None,
            "eln": "4.1.8",
        }


@pytest.fixture
def anitya():
    return AnityaClient(base_url="https://release-monitoring.org")


class TestComputeStatus:
    def test_unmapped(self):
        assert compute_status(None, {"eln": "1.0"}) == "unmapped"

    def test_current_via_eln(self):
        assert compute_status("1.0", {"eln": "1.0", "rawhide": "0.9"}) == "current"

    def test_current_via_rawhide(self):
        assert compute_status("1.0", {"eln": None, "rawhide": "1.0"}) == "current"

    def test_behind(self):
        assert compute_status("2.0", {"eln": "1.0", "rawhide": "1.0"}) == "behind"

    def test_behind_no_eln_or_rawhide(self):
        assert compute_status("1.0", {"eln": None, "rawhide": None}) == "behind"


class TestPackageRowFound:
    def test_has_upstream(self):
        assert package_row_found({"upstream": "1.0", "versions": {}}) is True

    def test_has_distro_version(self):
        assert package_row_found({"upstream": None, "versions": {"eln": "1.0"}}) is True

    def test_nothing(self):
        assert package_row_found({"upstream": None, "versions": {"eln": None}}) is False

    def test_empty_string_version(self):
        assert package_row_found({"upstream": None, "versions": {"eln": ""}}) is False


class TestSummarize:
    def test_counts(self):
        rows = [
            {"status": "current", "mapped": True},
            {"status": "current", "mapped": True},
            {"status": "behind", "mapped": False},
            {"status": "unmapped", "mapped": False},
        ]
        s = summarize(rows)
        assert s == {
            "total": 4,
            "current": 2,
            "behind": 1,
            "unmapped": 1,
            "no_fedora_mapping": 2,
        }


@respx.mock
async def test_build_package_row_no_fedora_mapping_ignores_same_name_project(anitya):
    """No Fedora mapping ⇒ do not attach a same-named release-monitoring project (crontabs)."""

    class CrontabsKoji:
        async def get_versions_for_package(self, name: str, **kwargs):
            return {
                "rawhide": "1.11^20190603git9e74d6c",
                "f45": "1.11^20190603git9e74d6c",
                "epel10": None,
                "eln": "1.11^20190603git9e74d6c",
            }

    respx.get(
        "https://release-monitoring.org/api/v2/packages/",
        params={"name": "crontabs", "distribution": "Fedora"},
    ).mock(return_value=httpx.Response(200, json={"items": [], "total_items": 0}))
    respx.get("https://release-monitoring.org/api/v2/packages/").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "distribution": "openSUSE",
                        "name": "crontabs",
                        "project": "crontabs",
                        "stable_version": "0.2.2",
                        "version": "0.2.2",
                    }
                ],
                "total_items": 1,
            },
        )
    )
    respx.get("https://release-monitoring.org/api/v2/projects/").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": 157689,
                        "name": "crontabs",
                        "version": "0.2.2",
                        "stable_versions": ["0.2.2"],
                    }
                ],
                "total_items": 1,
            },
        )
    )

    row = await build_package_row("crontabs", anitya, CrontabsKoji())
    assert row["name"] == "crontabs"
    assert row["mapped"] is False
    assert row["upstream"] is None
    assert row["upstream_source"] is None
    assert row["anitya_project"] is None
    assert row["anitya_project_id"] is None
    assert row["status"] == "unmapped"
    assert row["versions"]["rawhide"] == "1.11^20190603git9e74d6c"
    assert row["versions"]["eln"] == "1.11^20190603git9e74d6c"


@respx.mock
async def test_build_package_row_no_fedora_mapping_ignores_other_distro(anitya):
    """No Fedora mapping ⇒ do not fill upstream from another distro's release-monitoring package."""
    respx.get(
        "https://release-monitoring.org/api/v2/packages/",
        params={"name": "accel-config", "distribution": "Fedora"},
    ).mock(return_value=httpx.Response(200, json={"items": [], "total_items": 0}))
    respx.get(
        "https://release-monitoring.org/api/v2/packages/",
        params={"name": "accel-config"},
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "distribution": "openSUSE",
                        "name": "accel-config",
                        "project": "idxd-config",
                        "stable_version": "4.1.9",
                        "version": "4.1.9",
                    }
                ],
                "total_items": 1,
            },
        )
    )

    row = await build_package_row("accel-config", anitya, FakeKoji())
    assert row["mapped"] is False
    assert row["upstream"] is None
    assert row["upstream_source"] is None
    assert row["anitya_project"] is None
    assert row["anitya_project_id"] is None
    assert row["status"] == "unmapped"
    assert row["versions"]["rawhide"] == "4.1.8"


@respx.mock
async def test_build_package_row_fedora_mapping_disambiguates_curl_project(anitya):
    """Fedora maps C curl; never attach crates.io curl (16813) by same name."""
    respx.get(
        "https://release-monitoring.org/api/v2/packages/",
        params={"name": "curl", "distribution": "Fedora"},
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "distribution": "Fedora",
                        "ecosystem": "https://curl.se",
                        "name": "curl",
                        "project": "curl",
                        "stable_version": "8.23.0",
                        "version": "8.23.0",
                    }
                ],
                "total_items": 1,
            },
        )
    )
    # Ambiguous name lookup without ecosystem would return rust curl first.
    respx.get(
        "https://release-monitoring.org/api/v2/projects/",
        params={"name": "curl", "items_per_page": "25"},
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": 16813,
                        "name": "curl",
                        "ecosystem": "crates.io",
                        "version": "0.4.51",
                    },
                    {
                        "id": 381,
                        "name": "curl",
                        "ecosystem": "https://curl.se",
                        "version": "8.23.0",
                    },
                ],
                "total_items": 2,
            },
        )
    )
    respx.get(
        "https://release-monitoring.org/api/v2/projects/",
        params={
            "name": "curl",
            "ecosystem": "https://curl.se",
            "items_per_page": "25",
        },
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": 381,
                        "name": "curl",
                        "ecosystem": "https://curl.se",
                        "version": "8.23.0",
                    }
                ],
                "total_items": 1,
            },
        )
    )

    row = await build_package_row("curl", anitya, FakeKoji())
    assert row["mapped"] is True
    assert row["upstream"] == "8.23.0"
    assert row["upstream_source"] == "fedora_mapping"
    assert row["anitya_project"] == "curl"
    assert row["anitya_project_id"] == 381


@respx.mock
async def test_build_package_row_fedora_mapping_includes_project_id(anitya):
    respx.get(
        "https://release-monitoring.org/api/v2/packages/",
        params={"name": "curl", "distribution": "Fedora"},
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "distribution": "Fedora",
                        "ecosystem": "https://curl.se",
                        "name": "curl",
                        "project": "curl",
                        "stable_version": "8.12.1",
                        "version": "8.12.1",
                    }
                ],
                "total_items": 1,
            },
        )
    )
    respx.get(
        "https://release-monitoring.org/api/v2/projects/",
        params={
            "name": "curl",
            "ecosystem": "https://curl.se",
            "items_per_page": "25",
        },
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": 381,
                        "name": "curl",
                        "ecosystem": "https://curl.se",
                        "version": "8.12.1",
                    }
                ],
                "total_items": 1,
            },
        )
    )

    row = await build_package_row("curl", anitya, FakeKoji())
    assert row["mapped"] is True
    assert row["upstream_source"] == "fedora_mapping"
    assert row["anitya_project"] == "curl"
    assert row["anitya_project_id"] == 381
