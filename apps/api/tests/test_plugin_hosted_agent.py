"""A plugin may ship a hosted agent (ADR 0080, ADR 0093): its image is pinned at install AND at upgrade.

The install path pinned it; the two upgrade paths (the plugin's and the catalogue's) wrote the version as the
plugin's file gives it, without a digest, and the orchestrator refuses every step of such a version
(`hosted_image_unpinned`): the agent worked until its plugin's first update.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeRegistryClient
from tranibor_core.agent_catalogue import CatalogueEntry, entry

from .test_agent_catalogue_service import _replace_entry
from .test_plugin_installer import ORG, _edit, _version, _versions

REPOSITORY = "ghcr.io/acme/greeter"


@pytest.fixture
def registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeRegistryClient]:
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services.hosted_images import set_image_services

    monkeypatch.setenv("TRANIBOR_HOSTED_REGISTRIES", json.dumps(["ghcr.io/acme"]))
    reset_settings_cache()
    client = FakeRegistryClient(strict=True)
    set_image_services(client)
    yield client
    set_image_services(None)
    reset_settings_cache()


def _hosted(root: Path, version: str, ref: str, catalogue_version: int) -> None:
    """`hello` at `version`, its greeter written in code and run from the image `ref`."""

    def change(doc: dict[str, Any]) -> None:
        doc["catalogue"]["version"] = catalogue_version
        spec = doc["agent"]["spec"]
        for key in ("backend", "skills"):
            spec.pop(key, None)
        spec["runtime"] = {"kind": "hosted", "source": {"type": "image", "ref": ref}}

    _edit(_version(root, version, server=False) / "agents" / "greeter.yaml", change)


@pytest.fixture
def offline(tmp_path: Path, registry: FakeRegistryClient) -> Iterator[dict[str, str]]:
    """`hello` 1.0.0, 1.1.0 (another image) and 1.2.0 (the image of 1.1.0): the digest of each."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    digests = {v: registry.push(f"{REPOSITORY}:{v}", v) for v in ("1.0.0", "1.1.0")}
    root = tmp_path / "plugins"
    _hosted(root, "1.0.0", f"{REPOSITORY}@{digests['1.0.0']}", 1)
    _hosted(root, "1.1.0", f"{REPOSITORY}@{digests['1.1.0']}", 2)
    _hosted(root, "1.2.0", f"{REPOSITORY}@{digests['1.1.0']}", 2)
    use_plugin_supply(OfflineDirectory(root))
    yield digests
    use_plugin_supply(None)


async def _digest(client: AsyncClient, version: int) -> str | None:
    found = (await client.get(f"{ORG}/agents/greeter/versions/{version}")).json()
    digest: str | None = found["spec"]["runtime"]["source"]["digest"]
    return digest


async def test_the_upgrade_of_a_plugin_pins_its_hosted_agent(
    client: AsyncClient, admin: str, offline: dict[str, str]
) -> None:
    installed = await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "hello", "version": "1.0.0"}
    )
    assert installed.status_code in (200, 201), installed.text
    assert await _digest(client, 1) == offline["1.0.0"]

    upgraded = await client.post(f"{ORG}/plugins/hello/upgrade", json={"version": "1.1.0"})
    assert upgraded.status_code == 200, upgraded.text
    assert await _digest(client, 2) == offline["1.1.0"], "the upgraded version is pinned, as the first was"

    same = await client.post(f"{ORG}/plugins/hello/upgrade", json={"version": "1.2.0"})
    assert same.status_code == 200, same.text
    assert len(await _versions("greeter")) == 2, "the same image and text: no new version"


async def test_the_upgrade_of_a_plugin_refuses_an_image_the_registry_does_not_hold(
    client: AsyncClient, admin: str, offline: dict[str, str], registry: FakeRegistryClient
) -> None:
    await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "hello", "version": "1.0.0"}
    )
    registry.removed.add(f"{REPOSITORY}@{offline['1.1.0']}")
    refused = await client.post(f"{ORG}/plugins/hello/upgrade", json={"version": "1.1.0"})
    assert refused.status_code == 422, refused.text
    assert len(await _versions("greeter")) == 1


async def test_the_upgrade_from_the_catalogue_pins_a_hosted_agent(
    client: AsyncClient, admin: str, registry: FakeRegistryClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = entry("triager")
    assert found is not None

    def hosted(tag: str, version: int) -> CatalogueEntry:
        spec = {k: v for k, v in found.document["spec"].items() if k not in ("backend", "skills")}
        spec["runtime"] = {"kind": "hosted", "source": {"type": "image", "ref": f"{REPOSITORY}:{tag}"}}
        return dataclasses.replace(
            found, version=version, skills=(), document={**found.document, "spec": spec}
        )

    digests = [registry.push(f"{REPOSITORY}:{tag}", tag) for tag in ("1", "2")]
    _replace_entry(monkeypatch, hosted("1", 1))
    assert (await client.post(f"{ORG}/agent-catalogue/triager/install")).status_code == 201
    _replace_entry(monkeypatch, hosted("2", 2))
    published = await client.post(f"{ORG}/agent-catalogue/triager/install", json={"upgrade": True})
    assert published.status_code == 200, published.text
    versions = published.json()["versions"]
    assert [v["spec"]["runtime"]["source"]["digest"] for v in versions] == digests[::-1]

    same = await client.post(f"{ORG}/agent-catalogue/triager/install", json={"upgrade": True})
    assert same.json()["latest_version"] == 2, "nothing changed: nothing published"
