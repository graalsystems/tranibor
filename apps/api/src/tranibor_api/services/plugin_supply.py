# SPDX-License-Identifier: Apache-2.0
"""Where the installer obtains a loaded plugin (ADR 0093, S43-04, S43-05).

The installer does not fetch: it asks a `PluginSupply` for the plugin `name` at `version` from
`source`, and receives a plugin that `tranibor_core.plugins` has already loaded and validated.

- `SourcesSupply` is the deployment's: every declared source of `TRANIBOR_PLUGINS_CONFIG` and the
  offline directory, through `plugin_sources.fetch_plugin`, so every install and upgrade passes the
  supply-chain checks (index, signature, git pin, digest, lock, content, core range). It is what the
  routes and the start-up reconcile use as soon as a configuration file or an offline directory is set.
- `OfflineDirectory` reads plugin directories (`<name>/` or `<name>/<version>/`) with no index, lock or
  signature: the tests' supply, installed with `use_plugin_supply`.

A new version a source publishes reaches an organisation's plugin list in three ways: the list reads a
remote index kept ten minutes and refreshed behind it; `index_refresh_loop` reads every remote index
when the API starts and every ten minutes after, so the copy is fresh whether or not anybody looked; and
an administrator's "Check for updates" (`recheck`) reads the indexes at once.

The second approval a plugin with a server needs (ADR 0050) is not the supply's: the routes assess every
plugin they obtain, whatever the supply (`plugin_sources.assess_plugin`).
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncIterator, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

import yaml
from tranibor_core.agent_catalogue import IMAGE_OFFLINE
from tranibor_core.plugins import MANIFEST, Plugin, PluginError, opened
from tranibor_core.plugins.sources import Index, PluginsConfig, SourceError

from ..config import Settings, get_settings
from ..logging import get_logger

if TYPE_CHECKING:
    from .plugin_sources import PluginGate

log = get_logger(__name__)

OFFLINE = "offline"
#: The plugins the image's bundled directory serves when the operator's `offline` source does not carry them
#: (S63-86, S63-95): the house assistant, nothing else.
BUNDLED_FALLBACK = frozenset({"ask"})
_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


@dataclass(frozen=True)
class Shipped:
    """A plugin of a source that ships an agent."""

    source: str
    name: str
    version: str


class PluginNotFoundError(LookupError):
    """No such source, plugin or version."""


class PluginVersionUnsupportedError(ValueError):
    """A version this supply cannot resolve (a range, before the sources of S43-03)."""


class PluginSupply(Protocol):
    """Obtains loaded plugins; the plugin's directory lives as long as the context."""

    def obtain(self, source: str, name: str, version: str | None) -> AbstractAsyncContextManager[Plugin]:
        """`version` is exact, or `None` for the newest one. Raises `PluginNotFoundError`,
        `PluginVersionUnsupportedError` or `tranibor_core.plugins.PluginError`."""
        ...

    async def latest(self, source: str, name: str, *, wait: bool = True) -> str | None:
        """The newest version `source` offers for `name`, or `None`. `wait=False` never waits for a
        source: what is not known yet is answered `None`, and learnt behind the reader."""
        ...

    async def offered(self, source: str, name: str, wanted: str) -> str | None:
        """The newest version of `name` inside the range `wanted` (`*`: any) that `source` offers for this
        core, or `None`: what a plugin's `requires.plugins` entry would install (S102-20). Never raises."""
        ...

    async def shipping(self, slugs: set[str], *, wait: bool = True) -> dict[str, Shipped]:
        """For each slug some source's newest plugin ships as an agent, that plugin (ADR 0111 §2).
        Never raises: a source that cannot be read says nothing. `wait=False` never waits for a
        source: what is not known yet is answered empty, and learnt behind the reader."""
        ...

    async def recheck(self, sources: Iterable[str] | None = None) -> None:
        """Reads the index of each remote source in `sources` (every declared one when `None`) now,
        rather than when its kept copy expires, so that `latest` answers what it offers today. Never
        raises: a source that cannot be read is remembered as such, as `latest` would."""
        ...


def bundled_config(settings: Settings | None = None) -> PluginsConfig | None:
    """The image's plugin directory (`Settings.plugins_bundled`, else `IMAGE_OFFLINE`) as an offline source,
    or `None` when the image has none. Read like any offline source: `plugins.lock`, digest and core range
    apply."""
    settings = settings or get_settings()
    bundled = Path(settings.plugins_bundled) if settings.plugins_bundled else IMAGE_OFFLINE
    return PluginsConfig(offline=bundled) if bundled.is_dir() else None


def semver_key(version: str) -> tuple[int, int, int, int, str]:
    """Sorts semantic versions: a pre-release comes before its release. Not semver: sorts first."""
    found = _SEMVER.match(version)
    if found is None:
        return (-1, -1, -1, 0, version)
    major, minor, patch, pre = found.groups()
    return (int(major), int(minor), int(patch), 0 if pre else 1, pre or "")


def is_exact(version: str) -> bool:
    return _SEMVER.match(version) is not None


def newest_inside(versions: Iterable[str], wanted: str) -> str | None:
    """The newest of `versions` inside the range `wanted` (`*` or empty: any); `None` when none is, or when
    the range cannot be read."""
    from tranibor_core.plugins.versions import VersionError, admits

    def inside(version: str) -> bool:
        if wanted.strip() in {"", "*"}:
            return True
        try:
            return admits(wanted, version)
        except VersionError:
            return False

    found = [v for v in versions if inside(v)]
    return max(found, key=semver_key) if found else None


class OfflineDirectory:
    """Plugin directories under one folder, at any depth up to two (`<name>/` or `<name>/<version>/`),
    served as the source `offline`."""

    def __init__(self, root: Path, source: str = OFFLINE) -> None:
        self.root = root
        self.source = source

    def _versions(self, source: str, name: str) -> dict[str, Path]:
        if source != self.source:
            raise PluginNotFoundError(f"no plugin source `{source}`")
        found: dict[str, Path] = {}
        if not self.root.is_dir():
            return found
        for manifest in sorted([*self.root.glob(f"*/{MANIFEST}"), *self.root.glob(f"*/*/{MANIFEST}")]):
            try:
                metadata = (yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}).get("metadata") or {}
            except (yaml.YAMLError, UnicodeDecodeError, AttributeError):
                continue
            if metadata.get("name") == name and isinstance(metadata.get("version"), str):
                found.setdefault(metadata["version"], manifest.parent)
        return found

    @asynccontextmanager
    async def _obtain(self, source: str, name: str, version: str | None) -> AsyncIterator[Plugin]:
        if version is not None and not is_exact(version):
            raise PluginVersionUnsupportedError(
                f"`{version}` is a range: the offline directory installs an exact version"
            )
        versions = self._versions(source, name)
        if not versions:
            raise PluginNotFoundError(f"`{source}` offers no plugin `{name}`")
        chosen = version or max(versions, key=semver_key)
        if chosen not in versions:
            raise PluginNotFoundError(
                f"`{source}` offers `{name}` in {', '.join(sorted(versions))}, not {chosen}"
            )
        with opened(versions[chosen]) as plugin:
            yield plugin

    def obtain(self, source: str, name: str, version: str | None) -> AbstractAsyncContextManager[Plugin]:
        return self._obtain(source, name, version)

    async def latest(self, source: str, name: str, *, wait: bool = True) -> str | None:
        try:
            versions = self._versions(source, name)
        except PluginNotFoundError:
            return None
        return max(versions, key=semver_key) if versions else None

    async def offered(self, source: str, name: str, wanted: str) -> str | None:
        try:
            return newest_inside(self._versions(source, name), wanted)
        except PluginNotFoundError:
            return None

    async def shipping(self, slugs: set[str], *, wait: bool = True) -> dict[str, Shipped]:
        newest: dict[str, tuple[str, Path]] = {}
        for manifest in sorted([*self.root.glob(f"*/{MANIFEST}"), *self.root.glob(f"*/*/{MANIFEST}")]):
            try:
                metadata = (yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}).get("metadata") or {}
            except (yaml.YAMLError, UnicodeDecodeError, AttributeError, OSError):
                continue
            name, version = str(metadata.get("name") or ""), str(metadata.get("version") or "")
            if name and version and (name not in newest or semver_key(version) > semver_key(newest[name][0])):
                newest[name] = (version, manifest.parent)
        found: dict[str, Shipped] = {}
        for name, (version, folder) in sorted(newest.items()):
            try:
                with opened(folder) as plugin:
                    for slug in slugs & set(plugin.agents):
                        found.setdefault(slug, Shipped(self.source, name, version))
            except PluginError:
                continue
        return found

    async def recheck(self, sources: Iterable[str] | None = None) -> None:
        """Nothing is kept: every `latest` reads the directory."""


class _Nothing:
    """No source configured: every request is answered `PluginNotFoundError`."""

    @asynccontextmanager
    async def _obtain(self, source: str, name: str, version: str | None) -> AsyncIterator[Plugin]:
        raise PluginNotFoundError(f"no plugin source `{source}` is configured on this deployment")
        yield  # pragma: no cover - unreachable, makes this a generator

    def obtain(self, source: str, name: str, version: str | None) -> AbstractAsyncContextManager[Plugin]:
        return self._obtain(source, name, version)

    async def latest(self, source: str, name: str, *, wait: bool = True) -> str | None:
        return None

    async def offered(self, source: str, name: str, wanted: str) -> str | None:
        return None

    async def shipping(self, slugs: set[str], *, wait: bool = True) -> dict[str, Shipped]:
        return {}

    async def recheck(self, sources: Iterable[str] | None = None) -> None:
        return None


#: What the sources' indexes say each plugin ships. The workflow library reads it on every listing, and
#: reading it pulls every source's index (OCI and signatures, or every offline archive): the library took
#: seconds to load (S55-04). It is kept ten minutes, and an expired copy is served at once while ONE
#: refresh runs behind it. A reader that asks not to wait (the library's listing) is answered at once
#: even before the first read, and the API starts that first read when it starts (`warm_shipping`).
_SHIPPING_TTL_SECONDS = 600.0
_shipping_cache: dict[str, tuple[float, dict[str, Shipped]]] = {}
_shipping_refresh: dict[str, asyncio.Task[tuple[float, dict[str, Shipped]]]] = {}

#: Each remote source's index as `latest` last read it, or `None` when it could not be read, by source
#: name. An organisation's plugin list asked every installed plugin's source for its newest version, one
#: pull and signature check per plugin: with a source the deployment cannot reach, 20 s per plugin, and
#: the list of four plugins answered after 80 s, past the ingress's minute. A read is now kept ten
#: minutes, an unreadable source included (with the reason it could not be read, which the list of sources
#: shows), and the list never waits for one. The list of sources reads this copy too: it pulled and verified
#: every index at each visit of the page, seven seconds on a real deployment (OR-1204-13). The offline
#: directory is not kept here: `plugin_sources.cached_offline_index` reads it again when its files change.
_index_cache: dict[str, tuple[float, Index | SourceError | None]] = {}
_index_refresh: dict[str, asyncio.Task[tuple[float, Index | SourceError | None]]] = {}

#: A source whose index was read this recently is not read again by `recheck`: an administrator who
#: presses "Check for updates" twice, or two administrators at once, pull and verify it once.
_RECHECK_MIN_AGE_SECONDS = 30.0


class SourcesSupply:
    """The deployment's sources (`TRANIBOR_PLUGINS_CONFIG`, `TRANIBOR_PLUGINS_OFFLINE`) through
    `fetch_plugin`: a refusal is a `SourceError` naming the check."""

    async def _bundled(self, source: str, name: str) -> PluginsConfig | None:
        """The image's directory, when `name` is one it serves (`BUNDLED_FALLBACK`) and the operator's
        `offline` source does not carry it (S63-95): an `ask` installed from the image records the source
        `offline`, and its upgrades must find it where it was found. The operator's copy wins whenever it
        exists."""
        from .plugin_sources import plugins_config, read_index

        if source != OFFLINE or name not in BUNDLED_FALLBACK:
            return None
        try:
            config = plugins_config()
            if name in (await read_index(config.source(source), config)).releases:
                return None
        except SourceError:
            pass  # no offline source on this deployment, or none that can be read: the image's one serves
        return bundled_config()

    @asynccontextmanager
    async def _obtain(self, source: str, name: str, version: str | None) -> AsyncIterator[Plugin]:
        async with self._obtain_gated(source, name, version) as (plugin, _gate):
            yield plugin

    def obtain(self, source: str, name: str, version: str | None) -> AbstractAsyncContextManager[Plugin]:
        return self._obtain(source, name, version)

    @asynccontextmanager
    async def _obtain_gated(
        self, source: str, name: str, version: str | None
    ) -> AsyncIterator[tuple[Plugin, PluginGate]]:
        from .plugin_sources import fetch_plugin

        async with fetch_plugin(
            source, name, version or "*", config=await self._bundled(source, name)
        ) as fetched:
            yield fetched.plugin, fetched.gate

    def obtain_gated(
        self, source: str, name: str, version: str | None
    ) -> AbstractAsyncContextManager[tuple[Plugin, PluginGate]]:
        """`obtain`, with the gate the source's release earned (ADR 0231 option A may have waived the
        server reasons of a listed, signed OCI release)."""
        return self._obtain_gated(source, name, version)

    async def latest(self, source: str, name: str, *, wait: bool = True) -> str | None:
        return await self._resolved(source, name, "*", wait=wait)

    async def offered(self, source: str, name: str, wanted: str) -> str | None:
        return await self._resolved(source, name, wanted, wait=True)

    async def _resolved(self, source: str, name: str, wanted: str, *, wait: bool) -> str | None:
        """The release `fetch_plugin` would choose for `wanted`, read from the index, or `None`."""
        from tranibor_core.plugins.sources import resolve
        from tranibor_core.plugins.versions import core_version

        from .plugin_sources import plugins_config, read_index

        try:
            config = await self._bundled(source, name) or plugins_config()
            declared = config.source(source)
            if declared.offline:
                index: Index | None = await read_index(declared, config)
            else:
                index = await self._index(source, wait=wait)
            if index is None:
                return None
            return resolve(index, name, wanted or "*", core_version()).version
        except SourceError:
            return None

    async def _index(self, source: str, *, wait: bool) -> Index | None:
        """A remote source's index from the ten-minute copy, refreshed behind the reader; `None` when
        it could not be read, or, not waiting, when it was never read."""
        cached = _index_cache.get(source)
        if cached is None:
            refresh = self._refresh_index(source)
            if not wait:
                return None
            cached = await asyncio.shield(refresh)
        elif time.monotonic() - cached[0] > _SHIPPING_TTL_SECONDS:
            self._refresh_index(source)
        return cached[1] if isinstance(cached[1], Index) else None

    async def source_index(self, source: str) -> Index:
        """A remote source's index for the list of sources, from the same ten-minute copy: waits only when
        the source was never read; raises the `SourceError` of a source that could not be read."""
        cached = _index_cache.get(source)
        if cached is None:
            cached = await asyncio.shield(self._refresh_index(source))
        elif time.monotonic() - cached[0] > _SHIPPING_TTL_SECONDS:
            self._refresh_index(source)
        if isinstance(cached[1], Index):
            return cached[1]
        raise cached[1] if cached[1] is not None else SourceError("fetch", f"`{source}` could not be read")

    async def recheck(self, sources: Iterable[str] | None = None) -> None:
        from .plugin_sources import plugins_config

        try:
            declared = {s.name for s in plugins_config().all_sources() if not s.offline}
        except SourceError:
            return
        wanted = declared if sources is None else declared & set(sources)
        now = time.monotonic()
        reads = []
        for source in sorted(wanted):
            cached = _index_cache.get(source)
            if cached is not None and now - cached[0] < _RECHECK_MIN_AGE_SECONDS:
                continue
            reads.append(asyncio.shield(self._refresh_index(source)))
        for failed in await asyncio.gather(*reads, return_exceptions=True):
            if isinstance(failed, Exception):
                log.warning("plugin_index.recheck_failed", detail=str(failed))

    def _refresh_index(self, source: str) -> asyncio.Task[tuple[float, Index | SourceError | None]]:
        """The one read of `source` in flight, started if there is none."""
        running = _index_refresh.get(source)
        if running is None or running.done():
            running = _index_refresh[source] = asyncio.get_running_loop().create_task(
                self._read_index(source)
            )
        return running

    async def _read_index(self, source: str) -> tuple[float, Index | SourceError | None]:
        from .plugin_sources import plugins_config, read_index

        try:
            config = plugins_config()
            index: Index | SourceError | None = await read_index(config.source(source), config)
        except SourceError as exc:
            index = exc
        read = _index_cache[source] = (time.monotonic(), index)
        return read

    async def shipping(self, slugs: set[str], *, wait: bool = True) -> dict[str, Shipped]:
        cached = _shipping_cache.get("sources")
        if cached is None:
            refresh = self._refresh()
            if not wait:
                # The library's listing: a cold read of every source took 20 s on a real deployment
                # (S55-04). The list goes out now, without the plugin hints; the next one has them.
                return {}
            # Nothing to serve yet: wait, but share the read with whoever else is waiting.
            cached = await asyncio.shield(refresh)
        elif time.monotonic() - cached[0] > _SHIPPING_TTL_SECONDS:
            self._refresh()
        return {slug: shipped for slug, shipped in cached[1].items() if slug in slugs}

    def _refresh(self) -> asyncio.Task[tuple[float, dict[str, Shipped]]]:
        """The one refresh in flight, started if there is none."""
        running = _shipping_refresh.get("sources")
        if running is None or running.done():
            running = _shipping_refresh["sources"] = asyncio.get_running_loop().create_task(self._read())
        return running

    async def _read(self) -> tuple[float, dict[str, Shipped]]:
        read = _shipping_cache["sources"] = (time.monotonic(), await self._every_agent())
        return read

    async def _every_agent(self) -> dict[str, Shipped]:
        """Each agent slug the newest admissible release of each plugin ships, by its index."""
        from tranibor_core.plugins.sources import resolve
        from tranibor_core.plugins.versions import core_version

        from .plugin_sources import plugins_config, read_index

        found: dict[str, Shipped] = {}
        try:
            config = plugins_config()
        except SourceError:
            return found
        for source in config.all_sources():
            try:
                index = await read_index(source, config)
            except SourceError:
                continue
            for name in sorted(index.releases):
                try:
                    release = resolve(index, name, "*", core_version())
                except SourceError:
                    continue
                for slug in release.agents:
                    found.setdefault(slug, Shipped(source.name, name, release.version))
        return found


_override: PluginSupply | None = None


async def warm_shipping(settings: Settings) -> None:
    """Reads the sources' index once at start-up, so that the first listing of the library already
    names the plugins that ship its missing agents. In the background: a slow source never holds the
    readiness probe, and `shipping` never raises."""
    await plugin_supply(settings).shipping(set())


async def index_refresh_loop(settings: Settings, interval: float = _SHIPPING_TTL_SECONDS) -> None:
    """Reads every remote source's index when the API starts, then every `interval` seconds: a new
    version shows on the plugin list within that time even when nobody opened it, and the first list after
    a start already knows what the sources offer. Each replica reads for itself. A failed round is logged
    and the next one runs. The offline directory's index is read too (kept until its files change), so the
    first plugin list after a start does not pay for it (OR-1204-13)."""
    while True:
        try:
            await plugin_supply(settings).recheck()
            await _warm_offline()
        except Exception as exc:  # a background loop outlives one bad round
            log.warning("plugin_index.refresh_failed", detail=str(exc))
        await asyncio.sleep(interval)


async def _warm_offline() -> None:
    from .plugin_sources import plugins_config, read_index

    try:
        config = plugins_config()
        if config.offline is not None:
            await read_index(config.source(OFFLINE), config)
    except SourceError as exc:
        log.warning("plugin_index.offline_unreadable", check=exc.check, detail=exc.message)


@asynccontextmanager
async def obtain_gated(
    supply: PluginSupply, source: str, name: str, version: str | None
) -> AsyncIterator[tuple[Plugin, PluginGate]]:
    """The plugin and its gate. A supply that knows how a release was trusted (the deployment's sources)
    answers its own gate, with ADR 0231's waiver where it applies; any other (the offline directory, a
    test's) answers the plain gate, which waives nothing."""
    gated = getattr(supply, "obtain_gated", None)
    if gated is not None:
        async with gated(source, name, version) as pair:
            yield pair
        return
    from .plugin_sources import assess_plugin

    async with supply.obtain(source, name, version) as plugin:
        yield plugin, assess_plugin(plugin)


def plugin_supply(settings: Settings) -> PluginSupply:
    from .plugin_git import GitSupply

    if _override is not None:
        return GitSupply(_override, settings)
    if settings.plugins_config or settings.plugins_offline:
        return GitSupply(SourcesSupply(), settings)
    return GitSupply(_Nothing(), settings)


def use_plugin_supply(supply: PluginSupply | None) -> None:
    """Replaces the supply (tests), or forgets it: the deployment's sources then serve again."""
    global _override  # noqa: PLW0603 - one supply per process, like the object store
    _override = supply


__all__ = [
    "BUNDLED_FALLBACK",
    "OFFLINE",
    "OfflineDirectory",
    "PluginNotFoundError",
    "PluginSupply",
    "PluginVersionUnsupportedError",
    "SourceError",
    "SourcesSupply",
    "bundled_config",
    "index_refresh_loop",
    "is_exact",
    "newest_inside",
    "obtain_gated",
    "plugin_supply",
    "semver_key",
    "use_plugin_supply",
]
