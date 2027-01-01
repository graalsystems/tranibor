# SPDX-License-Identifier: Apache-2.0
"""A person's phone in one app (S112-51, ADR 0394).

A device belongs to the app session that registers it: one per session, and it ends with it. Only a session
opened with `client: phone` and presented as a bearer has one. A browser holds its session in a cookie, so
a page cannot use that session to name itself a phone. Nothing reads a device by its id: a person reaches
the one of the session they came with, so nobody takes or reads another's.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, get_args

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ... import audit
from ...app_sessions import AppContext
from ...browser_sessions import APP_PREFIX
from ...db.models import AppDevice
from ...decision_session import APP_CREDENTIAL
from ...errors import ApiError, not_found
from ...schemas.app_devices import AppDeviceUpdate, PhoneAsk
from .. import plugin_files

#: The `code` of the 403 of anything but a phone's session presented as a bearer.
PHONE_ONLY: Final = "phone_only"


def require_phone(ctx: AppContext, authorization: str | None) -> str:
    """The id of the phone's session this request came with; 403 for any other."""
    scheme, _, value = (authorization or "").partition(" ")
    bearer = scheme.lower() == "bearer" and value.strip().startswith(APP_PREFIX)
    sid = ctx.principal.session_id
    if not (bearer and ctx.principal.credential == APP_CREDENTIAL and ctx.client == "phone" and sid):
        raise ApiError(
            403,
            "Forbidden",
            "a phone is a session opened with `client: phone`, presented as a bearer",
            extra={"code": PHONE_ONLY},
        )
    return sid


async def app_files(session: AsyncSession, ctx: AppContext) -> plugin_files.AppFiles:
    """The app at the version the installation pins; 404 when nobody can read it any more."""
    installation = ctx.installation
    files = await plugin_files.app_at(
        session, installation.org_id, installation.plugin_digest, installation.app_name
    )
    if files is None:
        raise not_found("App", ctx.app)
    return files


def asked_by(document: Mapping[str, Any]) -> list[PhoneAsk]:
    """What the version declares, so what the phone may ask the person for."""
    phone = document.get("phone") or {}
    return [name for name in get_args(PhoneAsk) if phone.get(name)]


async def register(
    session: AsyncSession, ctx: AppContext, sid: str, said: AppDeviceUpdate
) -> tuple[AppDevice, list[PhoneAsk]]:
    """Writes the device of the session `sid`. A switch is kept on only for what the installed version asks:
    a later version that asks for more finds it off until the person agrees on their phone."""
    asked = asked_by((await app_files(session, ctx)).document)
    values = {
        "name": " ".join(said.name.replace("\x00", "").split())[:80] or "Phone",
        "messages": said.messages and "messages" in asked,
        "missed_calls": said.missed_calls and "missed_calls" in asked,
        "sends": said.sends and "sends" in asked,
        "app_version": said.app_version.replace("\x00", "") if said.app_version else None,
        "last_seen_at": utcnow(),
    }
    insert = postgresql_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    await session.execute(
        insert(AppDevice)
        .values(
            org_id=ctx.installation.org_id,
            installation_id=ctx.installation.id,
            user_id=ctx.principal.user_id,
            session_id=sid,
            **values,
        )
        .on_conflict_do_update(index_elements=["session_id"], set_={**values, "updated_at": utcnow()})
    )
    device = await of_session(session, ctx, sid)
    assert device is not None, "written by this transaction"
    await audit.record(
        session,
        ctx.principal,
        "app.device.register",
        org_id=ctx.installation.org_id,
        target_type="app_device",
        target_id=device.id,
        details={name: values[name] for name in get_args(PhoneAsk)},
    )
    return device, asked


async def of_session(session: AsyncSession, ctx: AppContext, sid: str) -> AppDevice | None:
    return (
        await session.execute(
            select(AppDevice)
            .where(
                AppDevice.session_id == sid,
                AppDevice.installation_id == ctx.installation.id,
                AppDevice.user_id == ctx.principal.user_id,
            )
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
