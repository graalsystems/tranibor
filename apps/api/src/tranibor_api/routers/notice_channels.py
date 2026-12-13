# SPDX-License-Identifier: Apache-2.0
"""A person's order of notice channels, `/me/notice-channels`, and the channels an organisation offers its
members, `/orgs/{org}/notice-connectors` (ADR 0246 section 4).

The order: the person's own session only (403 for a token, a machine account or a run). The row is the
caller's own in the organisation (forced row-level security with an owner-only policy hides another person's
anyway). With no row the order is the platform's default. Only what the organisation offers is read or may be
written.

The offer: the organisation's administrator names which of its connectors carries each channel; the connector
holds the settings (the SMTP server and port, the bot's ids) and the sealed secret.
"""

from __future__ import annotations

from typing import Annotated, cast

from fastapi import APIRouter, Query
from sqlalchemy import select
from tranibor_adapters.chat_accounts import KIND as CHAT_ACCOUNT
from tranibor_adapters.chat_accounts import connector_type as account_type
from tranibor_adapters.errors import AdapterError
from tranibor_core.egress import EgressRefusedError

from ..audit import record
from ..db.models import NoticeChannel, Organization, OrgConnector, User
from ..decision_session import require_person_session
from ..deps import Db, Me
from ..errors import not_found, unprocessable
from ..schemas.notice_channels import (
    ConnectorChannelName,
    NoticeChannelName,
    NoticeChannelOffer,
    NoticeChannels,
    NoticeChannelsPut,
    NoticeConnectors,
    NoticeConnectorSetting,
    NoticeConnectorsPut,
    NoticeConnectorTest,
)
from ..services import personal_notices
from ..services.org_connector_access import require_connector_admin
from ..services.organisations import organisation_by_slug
from ..services.web_push import enabled as web_push_enabled
from ..tenant_host import org_base_url

router = APIRouter(tags=["session"])


async def _organisation_of(session: Db, principal: Me, slug: str) -> Organization:
    """The organisation the caller belongs to; another's is a 404 (the existence is not told)."""
    if slug not in principal.org_roles:
        raise not_found("Organisation", slug)
    return await organisation_by_slug(session, slug)


async def _row(session: Db, org_id: str, user_id: str) -> NoticeChannel | None:
    return (
        await session.execute(
            select(NoticeChannel).where(NoticeChannel.org_id == org_id, NoticeChannel.user_id == user_id)
        )
    ).scalar_one_or_none()


async def _recipient(session: Db, organisation: Organization, user_id: str) -> personal_notices.Recipient:
    user = await session.get(User, user_id)
    if user is None:
        raise not_found("Person", user_id)
    return personal_notices.Recipient(organisation, user)


async def _view(session: Db, organisation: Organization, user_id: str, *, is_default: bool) -> NoticeChannels:
    offered = await personal_notices.offered(session, organisation)
    order = await personal_notices.order_of(session, organisation.id, user_id)
    who = await _recipient(session, organisation, user_id)
    return NoticeChannels(
        org=organisation.slug,
        channels=cast("list[NoticeChannelName]", [c for c in order if c in offered]),
        offered=[
            NoticeChannelOffer(
                channel=cast("NoticeChannelName", c), reach=await personal_notices.reach_of(session, who, c)
            )
            for c in offered
        ],
        is_default=is_default,
    )


@router.get("/me/notice-channels", response_model=NoticeChannels, operation_id="getMyNoticeChannels")
async def get_my_notice_channels(
    session: Db, principal: Me, org: Annotated[str, Query(min_length=1, max_length=120)]
) -> NoticeChannels:
    require_person_session(principal, "reading your notice channels")
    organisation = await _organisation_of(session, principal, org)
    row = await _row(session, organisation.id, principal.user_id)
    return await _view(session, organisation, principal.user_id, is_default=row is None)


@router.put("/me/notice-channels", response_model=NoticeChannels, operation_id="putMyNoticeChannels")
async def put_my_notice_channels(body: NoticeChannelsPut, session: Db, principal: Me) -> NoticeChannels:
    """Writes the order. 422 for a repeated channel or one the organisation does not offer; 403 for an API
    token."""
    require_person_session(principal, "ordering your notice channels")
    organisation = await _organisation_of(session, principal, body.org)
    offered = await personal_notices.offered(session, organisation)
    if refused := [c for c in body.channels if c not in offered]:
        raise unprocessable(f"{organisation.slug} does not offer its members: {', '.join(refused)}")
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
    return await _view(session, organisation, principal.user_id, is_default=False)


# ───────────────────────── what the organisation offers ─────────────────────────


async def _names_of(session: Db, organisation: Organization, kind: str, type_name: str) -> list[str]:
    return list(
        (
            await session.execute(
                select(OrgConnector.name)
                .where(
                    OrgConnector.org_id == organisation.id,
                    OrgConnector.kind == kind,
                    OrgConnector.type == type_name,
                )
                .order_by(OrgConnector.name)
            )
        ).scalars()
    )


async def _setting(session: Db, organisation: Organization, channel: str) -> NoticeConnectorSetting:
    kind, type_name, _ = personal_notices.CONNECTOR_OF[channel]
    named = personal_notices.named_connector(organisation, channel)
    state = "off"
    if named:
        connector = await personal_notices.connector_of(session, organisation, channel, named)
        if connector is None:
            state = "missing"
        else:
            state = "ready" if personal_notices.can_send(connector, channel) else "incomplete"
    provider = personal_notices.ACCOUNT_PROVIDER.get(channel)
    return NoticeConnectorSetting.model_validate(
        {
            "channel": channel,
            "connector": named,
            "state": state,
            "connector_type": f"{kind}/{type_name}",
            "choices": await _names_of(session, organisation, kind, type_name),
            "members_can_link": bool(
                await _names_of(session, organisation, CHAT_ACCOUNT, account_type(provider))
            )
            if provider
            else None,
        }
    )


async def _connectors_view(session: Db, organisation: Organization) -> NoticeConnectors:
    return NoticeConnectors(
        org=organisation.slug,
        web_push=web_push_enabled(),
        channels=[await _setting(session, organisation, c) for c in personal_notices.CONNECTOR_OF],
    )


@router.get(
    "/orgs/{org}/notice-connectors", response_model=NoticeConnectors, operation_id="getOrgNoticeConnectors"
)
async def get_org_notice_connectors(org: str, session: Db, principal: Me) -> NoticeConnectors:
    """Which of the organisation's connectors carries each channel; its administrator's to read."""
    require_connector_admin(principal, org)
    return await _connectors_view(session, await organisation_by_slug(session, org))


@router.put(
    "/orgs/{org}/notice-connectors", response_model=NoticeConnectors, operation_id="putOrgNoticeConnectors"
)
async def put_org_notice_connectors(
    org: str, body: NoticeConnectorsPut, session: Db, principal: Me
) -> NoticeConnectors:
    """Names them, whole. 422 for a connector that does not exist, is of another type or lacks the secret it
    sends with; one already named that has since gone may be written again unchanged."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    wanted = {channel: name for channel, name in body.model_dump().items() if name}
    for channel, name in wanted.items():
        if name == personal_notices.named_connector(organisation, channel):
            continue
        connector = await personal_notices.connector_of(session, organisation, channel, name)
        kind, type_name, secret = personal_notices.CONNECTOR_OF[channel]
        if connector is None:
            raise unprocessable(f"`{name}` is not a `{kind}/{type_name}` connector of {organisation.slug}")
        if not personal_notices.can_send(connector, channel):
            raise unprocessable(f"`{name}` has no `{secret}`: it cannot send a notice")
    settings = dict(organisation.settings or {})
    if wanted:
        settings[personal_notices.SETTING] = wanted
    else:
        settings.pop(personal_notices.SETTING, None)
    organisation.settings = settings  # reassigned: a mutated JSON column is not tracked
    await record(
        session,
        principal,
        "org.notice_connectors",
        org_id=organisation.id,
        target_type="org",
        target_id=organisation.id,
        connectors=wanted,
    )
    await session.flush()
    return await _connectors_view(session, organisation)


@router.post(
    "/orgs/{org}/notice-connectors/{channel}/test",
    response_model=NoticeConnectorTest,
    operation_id="testOrgNoticeConnector",
)
async def test_org_notice_connector(
    org: str, channel: ConnectorChannelName, session: Db, principal: Me
) -> NoticeConnectorTest:
    """Sends the calling administrator one test notice on a channel, and to nobody else: no destination is
    taken. 422 when the channel is not offered."""
    require_connector_admin(principal, org)
    require_person_session(principal, "trying a notice channel")
    organisation = await organisation_by_slug(session, org)
    if channel not in await personal_notices.offered(session, organisation):
        raise unprocessable(f"{organisation.slug} does not offer `{channel}`: name a working connector first")
    who = await _recipient(session, organisation, principal.user_id)
    if await personal_notices.reach_of(session, who, channel) == "link_account":
        return NoticeConnectorTest(outcome="link_account")
    payload = personal_notices.payload_of_test(
        f"{await org_base_url(organisation.slug)}/account#notice-channels"
    )
    try:
        outcome = await personal_notices.channel_named(channel).send(session, who, payload)
    except (AdapterError, EgressRefusedError) as failure:
        # The adapters' errors name the host, the port and the vendor's code, never a secret.
        return NoticeConnectorTest(outcome="failed", detail=str(failure)[:500])
    if outcome == "sent":
        return NoticeConnectorTest(outcome="sent")
    if channel == "teams":
        return NoticeConnectorTest(outcome="not_installed")
    return NoticeConnectorTest(
        outcome="failed", detail="the connector's secret cannot be read; type it again"
    )
