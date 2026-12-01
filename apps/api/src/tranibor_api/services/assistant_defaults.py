# SPDX-License-Identifier: Apache-2.0
"""Which assistant answers a discussion, by what it is about (ADR 0230 section 4, S63-34).

An organisation names at most one installed assistant per scope (everything, a project, a work item), kept
in the organisation's settings. It is an override of the house assistant (ADR 0236 point 4): a default
applies only while its installation is ready and the person is in its audience, and is cleared when its
installation is uninstalled. `services.assistant_resolution` reads it."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from ..audit import record
from ..db.models import Organization
from ..errors import unprocessable
from ..rbac import Principal
from ..schemas.assistants import AssistantDefaults
from . import assistants

SETTINGS_KEY = "assistant_defaults"
SCOPES = ("organisation", "project", "work_item")


def defaults_of(organisation: Organization) -> AssistantDefaults:
    stored: dict[str, Any] = (organisation.settings or {}).get(SETTINGS_KEY) or {}
    return AssistantDefaults(**{k: stored.get(k) for k in SCOPES})


async def set_defaults(
    session: AsyncSession, principal: Principal, organisation: Organization, wanted: AssistantDefaults
) -> AssistantDefaults:
    """Replaces the three defaults; a slug that is not installed here, or not ready, is refused and nothing
    is changed."""
    installed = {row.slug: row for row in await assistants.installations(session, organisation.id)}
    asked = {s for s in wanted.model_dump().values() if s}
    unknown = sorted(s for s in asked if s not in installed)
    if unknown:
        raise unprocessable(f"not installed in {organisation.slug}: {', '.join(unknown)}")
    not_ready = []
    for slug in sorted(asked):
        status, _ = await assistants.refresh(session, installed[slug])
        if status != assistants.READY:
            not_ready.append(f"{slug} ({status})")
    if not_ready:
        raise unprocessable(f"not ready in {organisation.slug}: {', '.join(not_ready)}")
    settings = dict(organisation.settings or {})
    settings[SETTINGS_KEY] = {k: v for k, v in wanted.model_dump().items() if v}
    organisation.settings = settings
    flag_modified(organisation, "settings")
    await record(
        session, principal, "assistant.defaults", org_id=organisation.id, target_type="organisation",
        target_id=organisation.slug, defaults=settings[SETTINGS_KEY],
    )  # fmt: skip
    return defaults_of(organisation)


async def clear_default(session: AsyncSession, organisation: Organization, slug: str) -> list[str]:
    """Forgets `slug` as the default of every scope that named it (its installation is gone); returns the
    scopes it was the default of."""
    stored: dict[str, Any] = dict((organisation.settings or {}).get(SETTINGS_KEY) or {})
    cleared = sorted(scope for scope, chosen in stored.items() if chosen == slug)
    if cleared:
        settings = dict(organisation.settings or {})
        settings[SETTINGS_KEY] = {k: v for k, v in stored.items() if v != slug}
        organisation.settings = settings
        flag_modified(organisation, "settings")
        await session.flush()
    return cleared
