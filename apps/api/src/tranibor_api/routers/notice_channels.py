# SPDX-License-Identifier: Apache-2.0
"""A person's order of notice channels: `/me/notice-channels` (S89-71, ADR 0246 section 4).

The person's own session only (403 for a token, a machine account or a run). The row is the caller's own in
the organisation (forced row-level security with an owner-only policy hides another person's anyway). With no
row the order is the platform's default.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from ..audit import record
from ..db.models import NoticeChannel, Organization
from ..decision_session import require_person_session
from ..deps import Db, Me
from ..errors import not_found
from ..schemas.notice_channels import NoticeChannels, NoticeChannelsPut
from ..services import personal_notices
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["session"])


async def _organisation_of(session: Db, principal: Me, slug: str) -> Organization:
    """The organisation the caller belongs to; another's is a 404 (the existence is not told)."""
    if slug not in principal.org_roles:
        raise not_found("Organisation", slug)
    return await organisation_by_slug(session, slug)


async def _row(session: Db, org_id: str, user_id: str) -> NoticeChannel | None:
    from sqlalchemy import select

    return (
        await session.execute(
            select(NoticeChannel).where(NoticeChannel.org_id == org_id, NoticeChannel.user_id == user_id)
        )
    ).scalar_one_or_none()


@router.get("/me/notice-channels", response_model=NoticeChannels, operation_id="getMyNoticeChannels")
async def get_my_notice_channels(
    session: Db, principal: Me, org: Annotated[str, Query(min_length=1, max_length=120)]
) -> NoticeChannels:
    require_person_session(principal, "reading your notice channels")
    organisation = await _organisation_of(session, principal, org)
    row = await _row(session, organisation.id, principal.user_id)
    channels = await personal_notices.order_of(session, organisation.id, principal.user_id)
    return NoticeChannels(org=organisation.slug, channels=channels, is_default=row is None)


@router.put("/me/notice-channels", response_model=NoticeChannels, operation_id="putMyNoticeChannels")
async def put_my_notice_channels(body: NoticeChannelsPut, session: Db, principal: Me) -> NoticeChannels:
    """Writes the order. 422 for a repeated channel or one not offered; 403 for an API token."""
    require_person_session(principal, "ordering your notice channels")
    organisation = await _organisation_of(session, principal, body.org)
    row = await _row(session, organisation.id, principal.user_id)
    if row is None:
        session.add(
            NoticeChannel(org_id=organisation.id, user_id=principal.user_id, channels=list(body.channels))
        )
    else:
        row.channels = list(body.channels)
    await record(
        session,
        principal,
        "notice.channels",
        org_id=organisation.id,
        target_type="notice_channels",
        target_id=principal.user_id,
        channels=list(body.channels),
    )
    await session.flush()
    return NoticeChannels(org=organisation.slug, channels=list(body.channels), is_default=False)
