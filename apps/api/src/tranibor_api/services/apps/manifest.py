# SPDX-License-Identifier: Apache-2.0
"""What anybody may read of an app before signing in (S112-23): its names, its look, its language, its
web application manifest and its icon.

An unknown, a removed and a suspended app are one answer everywhere: none of them is found.

The callers read in the platform's scope, since there is no principal yet, and give out nothing but what
this module returns."""

from __future__ import annotations

import struct
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...db.models import AppInstallation, Organization
from .. import confidential
from ..plugin_files import app_at

#: The side of the platform's own icon, in pixels.
ICON_PIXELS: Final = 512
_ICON_COLOUR: Final = bytes((0x33, 0x41, 0x55))


@dataclass(frozen=True, slots=True)
class OpenApp:
    """An installation that answers, and the organisation that runs it."""

    installation: AppInstallation
    organisation: Organization
    #: The app's own name, in the installation's language.
    name: str

    @property
    def look(self) -> dict[str, str]:
        look = self.installation.look or {}
        return {key: str(look[key]) for key in ("colour", "logo") if look.get(key)}


async def app_name(session: AsyncSession, installation: AppInstallation) -> str:
    """`metadata.display` of the pinned version, translated; the app's identifier when it cannot be read."""
    files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
    if files is None:
        return installation.app_name
    display = str(files.document["metadata"]["display"])
    return str((files.texts.get(installation.language) or {}).get(display, display))


async def open_app(session: AsyncSession, org: str, app: str) -> OpenApp | None:
    """The installation `app` of the organisation `org`, unless there is none or it is suspended."""
    if "\x00" in org + app:  # PostgreSQL holds no such text: it would be an error, not an unknown app
        return None
    found = (
        await session.execute(
            select(AppInstallation, Organization)
            .join(Organization, Organization.id == AppInstallation.org_id)
            .where(
                Organization.slug == org,
                AppInstallation.slug == app,
                AppInstallation.suspended_at.is_(None),
            )
            .execution_options(**confidential.ALL_PROJECTS)
        )
    ).one_or_none()
    if found is None:
        return None
    installation, organisation = found
    return OpenApp(installation, organisation, await app_name(session, installation))


def web_manifest(found: OpenApp) -> dict[str, Any]:
    """The web application manifest: public facts only, a browser asks for it without credentials. Every
    address is a path, made of the slugs the database holds."""
    org, app = found.organisation.slug, found.installation.slug
    scope = f"/a/{org}/{app}/"
    manifest: dict[str, Any] = {
        "id": scope,
        "name": found.name,
        "short_name": found.name,
        "description": found.installation.customer,
        "lang": found.installation.language,
        "start_url": f"{scope}s",
        "scope": scope,
        "display": "standalone",
        "background_color": "#ffffff",
    }
    if colour := found.look.get("colour"):
        manifest["theme_color"] = colour
    return manifest


def icon_entry(found: OpenApp, icon: bytes) -> Mapping[str, str]:
    """The manifest's icon, at its real size, under an address that changes with the version."""
    width, height = struct.unpack(">II", icon[16:24])
    org, app = found.organisation.slug, found.installation.slug
    version = found.installation.plugin_digest
    return {
        "src": f"/api/v1/public/apps/{org}/{app}/icon?v={version}",
        "sizes": f"{width}x{height}",
        "type": "image/png",
    }


async def icon_of(session: AsyncSession, installation: AppInstallation) -> bytes:
    """The PNG the pinned version ships, as it is; the platform's when it ships none."""
    files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
    return files.icon if files is not None and files.icon else platform_icon()


@lru_cache(maxsize=1)
def platform_icon() -> bytes:
    """A plain square of `ICON_PIXELS`, drawn here: the API ships no picture."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", ICON_PIXELS, ICON_PIXELS, 8, 2, 0, 0, 0)
    rows = (b"\x00" + _ICON_COLOUR * ICON_PIXELS) * ICON_PIXELS
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )
