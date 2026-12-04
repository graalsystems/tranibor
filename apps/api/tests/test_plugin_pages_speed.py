"""Library → Plugins answers without reading every plugin again (OR-1204-13).

On the operator's production, the organisation's plugin list took six seconds: each plugin installed from
the offline directory asked for its newest version, and each such question read the whole directory again
(every plugin opened, validated and digested, about a second). The list of sources pulled and verified
every remote index at each visit, seven seconds. The offline directory's index is now kept until one of
its files changes, and the list of sources reads the remote index the plugin list already keeps.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from httpx import AsyncClient
from tranibor_api.services import plugin_sources
from tranibor_api.services.plugin_sources import FakePluginSource, set_backend
from tranibor_api.services.plugin_supply import SourcesSupply
from tranibor_core.plugins import digest, pack
from tranibor_core.plugins.sources import Index, PluginsConfig, parse_config

ZERO = "sha256:" + "0" * 64
KEY = {"key": "/k.pub"}
HELLO = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "hello"


@pytest.fixture
def offline(tmp_path: Path) -> Path:
    directory = tmp_path / "offline"
    directory.mkdir()
    pack(HELLO, directory / "hello-1.0.0.tar.gz")
    return directory


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Every time the offline directory is really read."""
    seen: list[Path] = []
    real = plugin_sources.offline_index

    def counted(directory: Path) -> Index:
        seen.append(directory)
        return real(directory)

    monkeypatch.setattr(plugin_sources, "offline_index", counted)
    return seen


@pytest.fixture
def fake() -> Iterator[FakePluginSource]:
    backend = FakePluginSource()
    set_backend(backend)
    yield backend
    set_backend(None)


async def test_a_list_of_offline_plugins_reads_the_directory_once(
    offline: Path, reads: list[Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    config: PluginsConfig = parse_config({}, offline=str(offline))
    monkeypatch.setattr(plugin_sources, "plugins_config", lambda: config)
    supply = SourcesSupply()
    answers = [await supply.latest("offline", "hello", wait=False) for _ in range(6)]
    assert answers == ["1.0.0"] * 6
    assert len(reads) == 1, f"the offline directory was read {len(reads)} times for one list of six plugins"


async def test_a_changed_offline_directory_is_read_again(offline: Path, reads: list[Path]) -> None:
    config = parse_config({}, offline=str(offline))
    source = config.source("offline")
    first = await plugin_sources.read_index(source, config)
    assert set(first.releases["hello"]) == {"1.0.0"}
    assert len(reads) == 1
    (offline / "plugins.lock").write_text(
        yaml.safe_dump({"plugins": {"hello": {"version": "1.0.0", "digest": digest(HELLO)}}})
    )
    await plugin_sources.read_index(source, config)
    await plugin_sources.read_index(source, config)
    assert len(reads) == 2, "a file of the offline directory changed and its kept index was served"


async def test_the_list_of_sources_reads_a_remote_index_once(
    client: AsyncClient,
    admin: str,
    fake: FakePluginSource,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import reset_settings_cache

    fake.publish_index(
        "https://acme.example/index.yaml",
        yaml.safe_dump(
            {
                "apiVersion": "tranibor/v1",
                "kind": "PluginIndex",
                "plugins": {
                    "hello": {
                        "versions": {"1.0.0": {"digest": ZERO, "core": ">=0.1.0", "oci": "ghcr.io/a/h:1"}}
                    }
                },
            }
        ),
    )
    path = tmp_path / "plugins.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "sources": [
                    {"name": "acme", "index": "https://acme.example/index.yaml", "trust": KEY},
                    {"name": "broken", "index": "https://down.example/index.yaml", "trust": KEY},
                ]
            }
        )
    )
    monkeypatch.setenv("TRANIBOR_PLUGINS_CONFIG", str(path))
    reset_settings_cache()
    for _ in range(3):
        response = await client.get("/api/v1/orgs/northwind/plugin-sources")
        assert response.status_code == 200, response.text
        by_name = {s["name"]: s for s in response.json()["sources"]}
        assert by_name["acme"]["plugins"][0]["name"] == "hello"
        assert by_name["broken"]["error"], "an unreadable source lost the reason it could not be read"
    index_reads = [url for kind, url in fake.calls if kind == "index"]
    assert index_reads.count("https://acme.example/index.yaml") == 1, index_reads
    assert index_reads.count("https://down.example/index.yaml") == 1, index_reads
