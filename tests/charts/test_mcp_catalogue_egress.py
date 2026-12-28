"""The deployment tells the API which hosts it may reach and mounts the operator's own MCP catalogue.

`tranibor-api.egressHosts` becomes `TRANIBOR_API_EGRESS_HOSTS` (a JSON list);
`tranibor-api.mcpCatalogueExtra` names a ConfigMap, mounted read-only, whose `catalogue.yaml` is
merged after the shipped catalogue (ADR 0065). Both empty: nothing is set and the catalogue answers
`unknown` for egress. `tranibor-api.mcpCatalogue.feed` turns on the signed feed (ADR 0263): its URL
and key reach the API, and its host joins a declared egress list.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml
from tranibor_core.publishing import PUBLISHING

from .conftest import chart_paths, etc_mounts

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _api_pod(*overrides: str) -> dict[str, Any]:
    command = ["helm", "template", "choregos", str(CHART)]
    for override in overrides:
        command += ["--set", override]
    rendered = subprocess.run(command, capture_output=True, text=True, check=False)
    assert rendered.returncode == 0, rendered.stderr
    documents: list[dict[str, Any]] = [d for d in yaml.safe_load_all(rendered.stdout) if d]
    (api,) = [
        d for d in documents if d.get("kind") == "Deployment" and d["metadata"]["name"] == "tranibor-api"
    ]
    pod: dict[str, Any] = api["spec"]["template"]["spec"]
    return pod


def _env(pod: dict[str, Any]) -> dict[str, str]:
    (container,) = [c for c in pod["containers"] if c["name"] == "api"]
    return {e["name"]: e.get("value", "") for e in container.get("env", []) if "value" in e}


def test_nothing_is_set_by_default() -> None:
    pod = _api_pod()
    env = _env(pod)
    assert "TRANIBOR_API_EGRESS_HOSTS" not in env and "TRANIBOR_MCP_CATALOGUE_EXTRA" not in env
    assert "mcp-catalogue" not in {v["name"] for v in pod["volumes"]}


def test_the_egress_hosts_reach_the_api_as_a_json_list() -> None:
    env = _env(_api_pod("tranibor-api.egressHosts={api.githubcopilot.com,*.notion.com}"))
    assert json.loads(env["TRANIBOR_API_EGRESS_HOSTS"]) == ["api.githubcopilot.com", "*.notion.com"]


def test_the_feed_is_off_by_default() -> None:
    env = _env(_api_pod())
    assert not {"TRANIBOR_MCP_CATALOGUE_FEED_URL", "TRANIBOR_MCP_CATALOGUE_FEED_PUBLIC_KEY"} & set(env)


def test_the_feed_reaches_the_api_with_its_key_and_its_hosts_join_a_declared_list() -> None:
    env = _env(
        _api_pod(
            "tranibor-api.mcpCatalogue.feed.enabled=true",
            "tranibor-api.mcpCatalogue.feed.publicKey=HdUyvQOUhkD78voyHQii5zv4w/rvdcrkaqymCCCWF/8=",
            "tranibor-api.egressHosts={api.githubcopilot.com}",
        )
    )
    assert env["TRANIBOR_MCP_CATALOGUE_FEED_URL"] == (
        f"{PUBLISHING.source_repository}/releases/download/catalogue-feed/mcp-catalogue.tar.gz"
    )
    assert env["TRANIBOR_MCP_CATALOGUE_FEED_PUBLIC_KEY"] == "HdUyvQOUhkD78voyHQii5zv4w/rvdcrkaqymCCCWF/8="
    assert json.loads(env["TRANIBOR_API_EGRESS_HOSTS"]) == [
        "api.githubcopilot.com",
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    ]


def test_a_mirror_s_host_joins_alone_and_an_undeclared_list_stays_undeclared() -> None:
    mirror = "https://mirror.internal.example/feed/mcp-catalogue.tar.gz"
    env = _env(
        _api_pod(
            "tranibor-api.mcpCatalogue.feed.enabled=true",
            f"tranibor-api.mcpCatalogue.feed.url={mirror}",
            "tranibor-api.egressHosts={api.githubcopilot.com}",
        )
    )
    assert env["TRANIBOR_MCP_CATALOGUE_FEED_URL"] == mirror
    assert json.loads(env["TRANIBOR_API_EGRESS_HOSTS"]) == [
        "api.githubcopilot.com",
        "mirror.internal.example",
    ]
    # No declared list: adding the feed's host would turn every catalogue entry `undeclared`.
    assert "TRANIBOR_API_EGRESS_HOSTS" not in _env(_api_pod("tranibor-api.mcpCatalogue.feed.enabled=true"))


def test_the_other_products_documentation_reaches_the_api_and_its_hosts_join_a_declared_list() -> None:
    address = "https://warehouse.internal.example/documentation.json"
    named = f"tranibor-api.productDocs.warehouse={address}"
    env = _env(_api_pod(named, "tranibor-api.egressHosts={api.githubcopilot.com}"))
    assert json.loads(env["TRANIBOR_PRODUCT_DOCS"]) == {"warehouse": address}
    assert json.loads(env["TRANIBOR_API_EGRESS_HOSTS"]) == [
        "api.githubcopilot.com",
        "warehouse.internal.example",
    ]
    assert "TRANIBOR_API_EGRESS_HOSTS" not in _env(_api_pod(named))
    assert "TRANIBOR_PRODUCT_DOCS" not in _env(_api_pod())


def test_the_site_catalogue_is_mounted_read_only_and_named_by_the_environment() -> None:
    pod = _api_pod("tranibor-api.mcpCatalogueExtra=site-mcp-catalogue")
    assert _env(pod)["TRANIBOR_MCP_CATALOGUE_EXTRA"] == "/etc/tranibor/mcp-catalogue/catalogue.yaml"
    (volume,) = [v for v in pod["volumes"] if v["name"] == "mcp-catalogue"]
    assert volume["configMap"]["name"] == "site-mcp-catalogue"
    (container,) = [c for c in pod["containers"] if c["name"] == "api"]
    assert etc_mounts(container, "mcp-catalogue") == chart_paths("/etc/tranibor/mcp-catalogue")
