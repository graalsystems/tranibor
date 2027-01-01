# SPDX-License-Identifier: Apache-2.0
"""The files of an installed plugin, read: its row, its stored files materialised on disk, an assistant's
document, a file it ships.

Apart from `plugin_installer` because it reaches no plugin server: the MCP door and a conversation read an
assistant's manifest through it, and their import closure must not reach an organisation's connectors
(ADR 0105, `tests/licences/test_mcp_gateway_boundary.py`)."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections import OrderedDict
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.paths import inside
from tranibor_core.plugins import apps as app_files
from tranibor_core.plugins.profiles import profile_name

from ..db.models import OrgPlugin, OrgPluginFile
from ..logging import get_logger

log = get_logger("tranibor.plugin_files")

#: How many apps this process keeps read.
APPS_KEPT = 64


async def _row(session: AsyncSession, org_id: str, name: str) -> OrgPlugin | None:
    found = await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == org_id, OrgPlugin.name == name))
    return found.scalar_one_or_none()


async def installed_row(session: AsyncSession, org_id: str, name: str) -> OrgPlugin | None:
    return await _row(session, org_id, name)


def _cache_root() -> Path:
    """Where stored files are materialised: `TRANIBOR_PLUGIN_FILES_DIR` when set, else a directory of the
    process's own user under the temp directory (a fixed shared path breaks when another account made it)."""
    configured = os.environ.get("TRANIBOR_PLUGIN_FILES_DIR")
    if configured:
        return Path(configured)
    return Path(tempfile.gettempdir()) / f"choregos-plugin-files-{os.getuid()}"


async def _materialise(session: AsyncSession, row: OrgPlugin) -> Path:
    """The plugin's stored files on disk, once per content digest (they never change under a digest)."""
    target = _target_of(row.org_id, row.digest)
    if (target / ".complete").is_file():
        return target
    return _write_out(target, row.digest, await _stored(session, row.org_id, row.digest))


def _target_of(org_id: str, digest: str) -> Path:
    return _cache_root() / org_id / digest.removeprefix("sha256:")


async def _stored(session: AsyncSession, org_id: str, digest: str) -> list[OrgPluginFile]:
    found = await session.execute(
        select(OrgPluginFile).where(OrgPluginFile.org_id == org_id, OrgPluginFile.digest == digest)
    )
    return list(found.scalars())


def _write_out(target: Path, digest: str, files: list[OrgPluginFile]) -> Path:
    _cache_root().mkdir(mode=0o700, parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="staging-", dir=_cache_root()))
    for stored in files:
        path = inside(staging, stored.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(stored.content)
    (staging / ".complete").write_text(digest, encoding="utf-8")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(staging, target)
    except OSError:  # another request materialised it first
        shutil.rmtree(staging, ignore_errors=True)
    return target


async def plugin_root(session: AsyncSession, row: OrgPlugin) -> Path:
    """The directory of the plugin's stored files (see `_materialise`)."""
    return await _materialise(session, row)


async def root_of(session: AsyncSession, org_id: str, digest: str) -> Path | None:
    """The directory of the files the organisation keeps under `digest`, whatever version is installed
    (ADR 0393: an installation pins one); `None` when it keeps none."""
    target = _target_of(org_id, digest)
    if (target / ".complete").is_file():
        return target
    files = await _stored(session, org_id, digest)
    # An empty directory would be kept as complete, and stay so after the files are written.
    return _write_out(target, digest, files) if files else None


@dataclass(frozen=True)
class AppPage:
    """A custom page of an app: the bytes to serve, and what its policy names (`app_files.Page`)."""

    content: bytes
    inline_scripts: tuple[str, ...]
    libraries: tuple[str, ...]


@dataclass(frozen=True)
class AppFiles:
    """One app at one version. It is shared by every caller of the process: read it, never change it."""

    #: the app document, checked when the plugin was installed
    document: Mapping[str, Any]
    #: language → the English text → its translation
    texts: Mapping[str, Mapping[str, str]]
    #: screen id → its custom page, for the screens that have one
    pages: Mapping[str, AppPage]
    icon: bytes


_apps: OrderedDict[tuple[str, str, str], AppFiles] = OrderedDict()


async def app_at(session: AsyncSession, org_id: str, digest: str, name: str) -> AppFiles | None:
    """The app `name` of the version `digest`, read from the organisation's kept files; `None` when they
    are not kept, hold no such app, or a file of it is refused by this release's rules (logged)."""
    key = (org_id, digest, name)
    if (found := _apps.get(key)) is not None:
        _apps.move_to_end(key)
        return found
    root = await root_of(session, org_id, digest)
    if root is None:
        return None
    try:
        found = _read_app(root, name)
    except app_files.AppFileError as refused:
        log.warning("apps.unreadable", digest=digest, app=name, problems=refused.problems[:3])
        return None
    if found is not None:
        _apps[key] = found
        while len(_apps) > APPS_KEPT:
            _apps.popitem(last=False)
    return found


def _read_app(root: Path, name: str) -> AppFiles | None:
    manifest = app_files.read_app(root, "plugin.yaml")
    for ref in (manifest.get("contents") or {}).get("apps") or []:
        document = app_files.read_app(root, str(ref))
        if document["metadata"]["name"] != name:
            continue
        pages: dict[str, AppPage] = {}
        for screen in document["screens"]:
            if page := screen.get("page"):
                read = app_files.read_page(root, page)
                pages[screen["id"]] = AppPage(
                    inside(root, page).read_bytes(), read.inline_scripts, read.libraries
                )
        # An app may ship no icon (`app.schema.json`): empty, and the platform's is served (S112-23).
        icon = document["metadata"].get("icon")
        if icon:
            app_files.read_icon(root, str(icon))
        return AppFiles(
            document=document,
            texts=document.get("texts") or {},
            pages=pages,
            icon=inside(root, str(icon)).read_bytes() if icon else b"",
        )
    return None


async def plugin_assistant(
    session: AsyncSession, org_id: str, plugin: str, name: str
) -> tuple[OrgPlugin, dict[str, Any]] | None:
    """The installed plugin and the document of its assistant `name`, read from the stored files; `None`
    when the plugin is not installed or ships no such assistant (ADR 0133)."""
    row = await _row(session, org_id, plugin)
    if row is None:
        return None
    root = await _materialise(session, row)
    for ref in (row.manifest.get("contents") or {}).get("assistants") or []:
        path = inside(root, str(ref))
        if not path.is_file():
            continue
        document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if isinstance(document, dict) and (document.get("metadata") or {}).get("name") == name:
            return row, document
    return None


async def plugin_text(session: AsyncSession, org_id: str, plugin: str, ref: str) -> str | None:
    """The text of a file the installed plugin ships (a task's workflow, ADR 0137); `None` when the plugin
    is not installed or ships no such file."""
    row = await _row(session, org_id, plugin)
    if row is None:
        return None
    path = inside(await _materialise(session, row), ref)
    return path.read_text(encoding="utf-8") if path.is_file() else None


async def profile_tools(session: AsyncSession, org_id: str, profile: str) -> list[str] | None:
    """The tools, in order, of the profile `<plugin>/<name>@<version>` as the installed plugin declares it
    (ADR 0224 §4); `None` when that plugin is not installed or declares no such profile."""
    plugin, _, rest = profile.partition("/")
    name, _, version = rest.partition("@")
    row = await _row(session, org_id, plugin)
    if row is None:
        return None
    for ref in (row.manifest.get("contents") or {}).get("profiles") or []:
        text = await plugin_text(session, org_id, plugin, str(ref))
        document = yaml.safe_load(text) if text else None
        if (
            isinstance(document, dict)
            and document.get("name") == name
            and str(document.get("version")) == version
        ):
            return [str(tool["name"]) for tool in document.get("tools") or [] if isinstance(tool, dict)]
    return None


async def installed_profiles(
    session: AsyncSession, org_id: str, owners: set[str]
) -> dict[str, dict[str, Any]]:
    """The profiles of the installed plugins `owners`, `<plugin>/<name>@<version>` -> document, read from
    the files stored with the installed version (ADR 0224: the check is against what is installed)."""
    found: dict[str, dict[str, Any]] = {}
    for owner in sorted(owners):
        row = await _row(session, org_id, owner)
        if row is None:
            continue
        for ref in (row.manifest.get("contents") or {}).get("profiles") or []:
            text = await plugin_text(session, org_id, owner, str(ref))
            document = yaml.safe_load(text) if text else None
            if isinstance(document, dict) and "name" in document and "version" in document:
                found[profile_name(owner, document)] = document
    return found
