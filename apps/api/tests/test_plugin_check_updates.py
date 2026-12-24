"""An administrator sees a plugin's new version now, not when the API's copy of the index expires.

The organisation's plugin list answers from each source's index as last read, kept ten minutes per
replica, and never waits for a source (`test_plugin_list_speed.py`). A version published a minute ago
showed on no list for up to ten minutes, differently on each replica, and the page had nothing to press.
`POST /orgs/{org}/plugins/check-updates` reads the indexes of the installed plugins' sources at once and
answers the list; `index_refresh_loop` reads every remote index when the API starts and every ten
minutes after, so that the copy is fresh whether or not anybody opened the page.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.config import Settings
from tranibor_api.services import plugin_sources
from tranibor_api.services import plugin_supply as supply_module
from tranibor_api.services.plugin_supply import (
    OfflineDirectory,
    SourcesSupply,
    index_refresh_loop,
    use_plugin_supply,
)
from tranibor_core.plugins.sources import PluginsConfig, SourceConfig, Trust

from .agent_scopes_kit import add_member, make_project
from .catalogue_kit import project_only
from .test_plugin_installer import _version

ORG = "/api/v1/orgs/northwind"
NORTHWIND = SourceConfig("northwind", "oci://registry.invalid/agents/index:latest", Trust("none"))
CONTOSO = SourceConfig("contoso", "oci://registry.invalid/contoso/index:latest", Trust("none"))


# ───────────────────────────── the route ─────────────────────────────


class _KeptCopy(OfflineDirectory):
    """The offline directory behind a kept copy, as the deployment's remote sources are: `latest` answers
    the version known when the copy was last refreshed, and only `recheck` refreshes it."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.kept: dict[str, str | None] = {}
        self.rechecked: list[set[str] | None] = []

    async def latest(self, source: str, name: str, *, wait: bool = True) -> str | None:
        if name not in self.kept:
            self.kept[name] = await super().latest(source, name)
        return self.kept[name]

    async def recheck(self, sources: Iterable[str] | None = None) -> None:
        self.rechecked.append(None if sources is None else set(sources))
        for name in self.kept:
            self.kept[name] = await super().latest(self.source, name)


@pytest.fixture
def kept(tmp_path: Path) -> Iterator[_KeptCopy]:
    root = tmp_path / "plugins"
    _version(root, "1.0.0", server=False)
    supply = _KeptCopy(root)
    use_plugin_supply(supply)
    yield supply
    use_plugin_supply(None)


async def _listed(client: AsyncClient, answer: Any) -> dict[str, Any]:
    assert answer.status_code == 200, answer.text
    return dict(next(p for p in answer.json()["items"] if p["name"] == "hello"))


async def test_checking_shows_a_version_the_kept_copy_does_not_know_yet(
    client: AsyncClient, admin: str, kept: _KeptCopy
) -> None:
    installed = await client.post(
        f"{ORG}/plugins/install", json={"source": "offline", "name": "hello", "version": "1.0.0"}
    )
    assert installed.status_code == 201, installed.text
    _version(kept.root, "1.1.0", "Greet the author warmly.", server=False)

    listed = await _listed(client, await client.get(f"{ORG}/plugins"))
    assert listed["latest"] is None, "the list read the source: the kept copy is no proof here"

    checked = await _listed(client, await client.post(f"{ORG}/plugins/check-updates"))
    assert checked["version"] == "1.0.0"
    assert checked["latest"] == "1.1.0"
    assert kept.rechecked == [{"offline"}], "the check read other sources than the installed plugins'"
    assert (await _listed(client, await client.get(f"{ORG}/plugins")))["latest"] == "1.1.0"


async def test_only_the_administrator_checks_for_updates(
    client: AsyncClient, admin: str, kept: _KeptCopy
) -> None:
    await make_project(client, "billing")
    await add_member(client, "dev@northwind.dev", "contributor", "billing")
    await project_only(client, "dev@northwind.dev")
    assert (await client.get(f"{ORG}/plugins")).status_code == 200
    assert (await client.post(f"{ORG}/plugins/check-updates")).status_code == 403
    await project_only(client, "stranger@elsewhere.dev")
    assert (await client.post(f"{ORG}/plugins/check-updates")).status_code == 403
    assert kept.rechecked == []


# ───────────────────────────── the supply ─────────────────────────────


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    supply_module._index_cache.clear()
    supply_module._index_refresh.clear()
    monkeypatch.setattr(plugin_sources, "plugins_config", lambda: PluginsConfig(sources=(NORTHWIND, CONTOSO)))
    yield
    supply_module._index_cache.clear()
    supply_module._index_refresh.clear()


class _CountingSource(SourcesSupply):
    """Every read of a source is counted and answers an index that cannot be read."""

    def __init__(self) -> None:
        self.reads: list[str] = []

    async def _read_index(self, source: str) -> tuple[float, Any]:
        self.reads.append(source)
        read = supply_module._index_cache[source] = (time.monotonic(), None)
        return read


@pytest.mark.usefixtures("remote")
async def test_a_recheck_reads_a_copy_that_has_not_expired() -> None:
    supply = _CountingSource()
    supply_module._index_cache["northwind"] = (time.monotonic() - 120, None)
    await supply.latest("northwind", "hello", wait=False)
    assert supply.reads == [], "a two-minute-old copy was read again by the list: the test proves nothing"
    await supply.recheck({"northwind"})
    assert supply.reads == ["northwind"]


@pytest.mark.usefixtures("remote")
async def test_a_recheck_reads_only_the_sources_asked_and_never_twice_within_thirty_seconds() -> None:
    supply = _CountingSource()
    await supply.recheck({"northwind", "offline", "nowhere"})
    assert supply.reads == ["northwind"], "the offline directory or an undeclared source was read"
    await supply.recheck({"northwind"})
    assert supply.reads == ["northwind"], "a source read a moment ago was pulled and verified again"
    await supply.recheck()
    assert supply.reads == ["northwind", "contoso"]


@pytest.mark.usefixtures("remote")
async def test_two_rechecks_at_once_share_one_read() -> None:
    release = asyncio.Event()

    class _Held(_CountingSource):
        async def _read_index(self, source: str) -> tuple[float, Any]:
            await release.wait()
            return await super()._read_index(source)

    supply = _Held()
    both = asyncio.gather(supply.recheck({"northwind"}), supply.recheck({"northwind"}))
    await asyncio.sleep(0)
    release.set()
    await both
    assert supply.reads == ["northwind"]


async def _until(reached: Callable[[], bool]) -> None:
    """Waits for the rounds themselves, 30 seconds at most, and leaves the verdict to the assertion that
    follows: a fixed wait was too short for a second round on a loaded machine."""
    deadline = time.monotonic() + 30
    while not reached() and time.monotonic() < deadline:
        await asyncio.sleep(0.01)


async def _until_read(supply: _CountingSource, expected: list[str]) -> None:
    await _until(lambda: len(supply.reads) >= len(expected))
    assert sorted(supply.reads) == expected


@pytest.mark.usefixtures("remote")
async def test_the_loop_reads_every_index_at_start() -> None:
    supply = _CountingSource()
    use_plugin_supply(supply)
    # An hour between two rounds: what is read is read by the first, at the start.
    loop = asyncio.create_task(index_refresh_loop(Settings(), interval=3600))
    try:
        await _until_read(supply, ["contoso", "northwind"])
    finally:
        loop.cancel()
        use_plugin_supply(None)


@pytest.mark.usefixtures("remote")
async def test_the_loop_reads_every_index_again_after_its_interval() -> None:
    supply = _CountingSource()
    use_plugin_supply(supply)
    loop = asyncio.create_task(index_refresh_loop(Settings(), interval=0.05))
    try:
        await _until_read(supply, ["contoso", "northwind"])
        for source in ("northwind", "contoso"):
            supply_module._index_cache[source] = (time.monotonic() - 600, None)
        await _until_read(supply, ["contoso", "contoso", "northwind", "northwind"])
    finally:
        loop.cancel()
        use_plugin_supply(None)


async def test_the_loop_outlives_a_round_that_fails() -> None:
    class _Broken(OfflineDirectory):
        rounds = 0

        async def recheck(self, sources: Iterable[str] | None = None) -> None:
            type(self).rounds += 1
            raise RuntimeError("the registry answered nonsense")

    use_plugin_supply(_Broken(Path("/nonexistent")))
    loop = asyncio.create_task(index_refresh_loop(Settings(), interval=0.01))
    try:
        await _until(lambda: _Broken.rounds >= 2 or loop.done())
        assert _Broken.rounds >= 2, "one failed round stopped the refresh for the life of the replica"
        assert not loop.done()
    finally:
        loop.cancel()
        use_plugin_supply(None)
