# SPDX-License-Identifier: Apache-2.0
"""A plugin found in a git repository, as a supply source (ADR 0260 point 5, S91-20c).

The source string `git:<https url>@<40-hex sha>#<folder>` names one commit and one folder of it. A
commit does not move, so the approving administrator obtains the same bytes the importer checked, and
the digest recorded in the request still decides. A git release is not a release of an operator's
source: the gate waives nothing here (ADR 0231 `approval.single` does not reach it).
"""

from __future__ import annotations

import io
import posixpath
import tarfile
import tempfile
from collections.abc import AsyncIterator, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path

from tranibor_core.plugins import Plugin, load_directory

from ..config import Settings
from .plugin_supply import PluginNotFoundError, PluginSupply, Shipped
from .skill_sources import SHA, SourceRefused, folder, get_fetcher, parse_repo_url

PREFIX = "git:"
MAX_FILES = 256
MAX_BYTES = 5 * 1024 * 1024


def source_of(url: str, sha: str, path: str) -> str:
    """The supply source naming `path` of the commit `sha` of the repository at `url`."""
    return f"{PREFIX}{parse_repo_url(url).url}@{sha}#{folder(path)}"


def is_git(source: str) -> bool:
    return source.startswith(PREFIX)


def parse(source: str) -> tuple[str, str, str]:
    """`(url, sha, folder)`, or a refusal."""
    head, _, path = source.removeprefix(PREFIX).partition("#")
    url, _, sha = head.rpartition("@")
    if not SHA.match(sha):
        raise SourceRefused("a git plugin source names a full commit SHA")
    return parse_repo_url(url).url, sha, folder(path)


def unpack(content: bytes, path: str, dest: Path) -> None:
    """Writes the regular files of `path` in the tarball under `dest`: bounded, a link or a special
    file refuses the plugin, nothing leaves `dest`."""
    base = folder(path)
    try:
        archive = tarfile.open(fileobj=io.BytesIO(content), mode="r:*")  # noqa: SIM115 - closed below
    except (tarfile.TarError, EOFError, OSError) as error:
        raise SourceRefused("the repository tarball could not be read") from error
    written = total = 0
    with archive:
        for info in archive:
            name = info.name.split("/", 1)[1] if "/" in info.name else ""
            normal = posixpath.normpath(name) if name else ""
            if not normal or normal.startswith(("../", "/")) or normal == "..":
                continue
            if base and normal != base and not normal.startswith(base + "/"):
                continue
            relative = normal[len(base) :].lstrip("/")
            if not relative or info.isdir():
                continue
            if not info.isfile():
                raise SourceRefused(f"`{normal}` is a link or a special file: refused")
            written, total = written + 1, total + info.size
            if written > MAX_FILES or total > MAX_BYTES:
                raise SourceRefused("the plugin folder is too large to be read")
            data = archive.extractfile(info)
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data.read() if data is not None else b"")
            if info.mode & 0o111:
                target.chmod(0o755)


class GitSupply:
    """`base`, and the `git:` sources on top of it."""

    def __init__(self, base: PluginSupply, settings: Settings) -> None:
        self._base, self._settings = base, settings

    @asynccontextmanager
    async def _obtain(self, source: str, name: str, version: str | None) -> AsyncIterator[Plugin]:
        url, sha, path = parse(source)
        fetcher = get_fetcher(self._settings.fakes)
        content = await fetcher.tarball(parse_repo_url(url), sha)
        with tempfile.TemporaryDirectory(prefix="tranibor-git-plugin-") as tmp:
            unpack(content, path, Path(tmp))
            plugin = load_directory(Path(tmp))
            if plugin.name != name or (version not in {None, "*"} and plugin.version != version):
                raise PluginNotFoundError(f"`{name}` {version or ''} is not what {source} holds")
            yield plugin

    def obtain(self, source: str, name: str, version: str | None) -> AbstractAsyncContextManager[Plugin]:
        if is_git(source):
            return self._obtain(source, name, version)
        return self._base.obtain(source, name, version)

    @asynccontextmanager
    async def obtain_gated(self, source: str, name: str, version: str | None):  # type: ignore[no-untyped-def]
        from .plugin_supply import obtain_gated

        if is_git(source):
            from .plugin_sources import assess_plugin

            async with self._obtain(source, name, version) as plugin:
                yield plugin, assess_plugin(plugin)
            return
        async with obtain_gated(self._base, source, name, version) as pair:
            yield pair

    async def latest(self, source: str, name: str, *, wait: bool = True) -> str | None:
        return None if is_git(source) else await self._base.latest(source, name, wait=wait)

    async def offered(self, source: str, name: str, wanted: str) -> str | None:
        """A git source holds one plugin at one commit: it offers nothing a plugin requires."""
        return None if is_git(source) else await self._base.offered(source, name, wanted)

    async def shipping(self, slugs: set[str], *, wait: bool = True) -> dict[str, Shipped]:
        return await self._base.shipping(slugs, wait=wait)

    async def recheck(self, sources: Iterable[str] | None = None) -> None:
        await self._base.recheck(None if sources is None else [s for s in sources if not is_git(s)])


__all__ = ["GitSupply", "is_git", "parse", "source_of", "unpack"]
