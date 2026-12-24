# SPDX-License-Identifier: Apache-2.0
"""A person's order of notice channels, `/me/notice-channels`, and the channels an organisation offers its
members, `/orgs/{org}/notice-connectors` (ADR 0246 section 4).

The order: the person's own session only (403 for a token, a machine account or a run). The row is the
caller's own in the organisation (forced row-level security with an owner-only policy hides another person's
anyway). With no row the order is the platform's default. Only what the organisation offers is read or may be
written.

The offer: the organisation's administrator lists which of its connectors tell its members, in order; the
connector holds the settings (the SMTP server and port, the bot's ids) and the sealed secret. Any connector
whose type declares `notifies.person` may be listed (ADR 0294); no provider is named here.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Response
from sqlalchemy import select
from tranibor_adapters.chat_accounts import KIND as CHAT_ACCOUNT
from tranibor_adapters.chat_accounts import connector_type as account_type
from tranibor_adapters.errors import AdapterError, ConfigurationError, NotReachableError
from tranibor_core.egress import EgressRefusedError

from ..audit import record
from ..db.models import NoticeChannel, Organization, OrgConnector, User
from ..decision_session import require_person_session
from ..deps import Db, Me
from ..errors import not_found, unprocessable
from ..schemas.notice_channels import (
    NoticeChannelOffer,
    NoticeChannels,
    NoticeChannelsPut,
    NoticeConnectors,
    NoticeConnectorSetting,
    NoticeConnectorsPut,
    NoticeConnectorTest,
    NoticeProvider,
)
from ..services import personal_notices
from ..services.notice_words import language_of, translated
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
    order = await personal_notices.order_of(session, organisation, user_id)
    carriers = await personal_notices.carriers(session, organisation)
    who = await _recipient(session, organisation, user_id)
    return NoticeChannels(
        org=organisation.slug,
        channels=[c for c in order if c in offered],
        offered=[
            NoticeChannelOffer(
                channel=c,
                label=_label(carriers.get(c)),
                reach=await personal_notices.reach_of(session, who, c),
            )
            for c in offered
        ],
        is_default=is_default,
    )


def _label(connector: OrgConnector | None) -> str | None:
    provider = personal_notices.provider_of(connector) if connector is not None else None
    return provider.label if provider is not None else None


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


def _setting(name: str, connector: OrgConnector | None, sign_ins: set[str]) -> NoticeConnectorSetting:
    provider = personal_notices.provider_of(connector) if connector is not None else None
    if connector is None or provider is None:
        return NoticeConnectorSetting(
            connector=name,
            state="missing",
            connector_type=None,
            label=None,
            sign_in_type=None,
            members_can_link=None,
        )
    account = provider.account_provider
    sign_in = account_type(account) if account else None
    return NoticeConnectorSetting(
        connector=name,
        state="ready" if personal_notices.can_send(connector) else "incomplete",
        connector_type=f"{connector.kind}/{connector.type}",
        label=provider.label,
        sign_in_type=f"{CHAT_ACCOUNT}/{sign_in}" if sign_in else None,
        members_can_link=sign_in in sign_ins if sign_in else None,
        package=provider.package_name,
    )


async def _connectors_view(session: Db, organisation: Organization) -> NoticeConnectors:
    carriers = await personal_notices.carriers(session, organisation)
    named = personal_notices.named_connectors(organisation)
    sign_ins = set(
        (
            await session.execute(
                select(OrgConnector.type).where(
                    OrgConnector.org_id == organisation.id, OrgConnector.kind == CHAT_ACCOUNT
                )
            )
        ).scalars()
    )
    return NoticeConnectors(
        org=organisation.slug,
        web_push=web_push_enabled(),
        offered=[_setting(name, carriers.get(name), sign_ins) for name in named],
        available=[_setting(name, c, sign_ins) for name, c in carriers.items() if name not in named],
        providers=[
            NoticeProvider(
                connector_type=f"{kind}/{type_name}",
                label=provider.label,
                needs=provider.needs,
                elsewhere=list(provider.elsewhere),
                reaches="account" if provider.account_provider else "email",
            )
            for kind, type_name, _, provider in personal_notices.providers()
        ],
    )


@router.get(
    "/orgs/{org}/notice-connectors", response_model=NoticeConnectors, operation_id="getOrgNoticeConnectors"
)
async def get_org_notice_connectors(org: str, session: Db, principal: Me) -> NoticeConnectors:
    """Which of the organisation's connectors tell its members; its administrator's to read."""
    require_connector_admin(principal, org)
    return await _connectors_view(session, await organisation_by_slug(session, org))


@router.put(
    "/orgs/{org}/notice-connectors", response_model=NoticeConnectors, operation_id="putOrgNoticeConnectors"
)
async def put_org_notice_connectors(
    org: str, body: NoticeConnectorsPut, session: Db, principal: Me
) -> NoticeConnectors:
    """Lists them, whole and in order. 422 for a connector that does not exist, whose type tells no person or
    that lacks the secret it sends with; one already offered that has since gone may be written again."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    wanted = list(body.connectors)
    carriers = await personal_notices.carriers(session, organisation)
    for name in set(wanted) - set(personal_notices.named_connectors(organisation)):
        connector = carriers.get(name)
        if connector is None:
            raise unprocessable(f"`{name}` is not a connector of {organisation.slug} that can tell a person")
        provider = personal_notices.provider_of(connector)
        if provider is not None and not personal_notices.can_send(connector):
            raise unprocessable(f"`{name}` has no `{provider.needs}`: it cannot send a notice")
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
    "/orgs/{org}/notice-connectors/{connector}/test",
    response_model=NoticeConnectorTest,
    operation_id="testOrgNoticeConnector",
)
async def test_org_notice_connector(
    org: str, connector: str, session: Db, principal: Me
) -> NoticeConnectorTest:
    """Sends the calling administrator one test notice through a connector, and to nobody else: no
    destination is taken. 422 when the connector is not offered."""
    require_connector_admin(principal, org)
    require_person_session(principal, "trying a notice channel")
    organisation = await organisation_by_slug(session, org)
    if connector not in await personal_notices.offered(session, organisation) or connector == "web_push":
        raise unprocessable(
            f"{organisation.slug} does not offer `{connector}`: list a working connector first"
        )
    who = await _recipient(session, organisation, principal.user_id)
    if await personal_notices.reach_of(session, who, connector) == "link_account":
        return NoticeConnectorTest(outcome="link_account")
    payload = translated(
        personal_notices.payload_of_test(f"{await org_base_url(organisation.slug)}/account#notice-channels"),
        language_of(organisation),
    )
    try:
        outcome = await personal_notices.channel_named(connector).send(session, who, payload)
    except NotReachableError as refusal:
        return NoticeConnectorTest(outcome="not_reachable", detail=str(refusal)[:500])
    except (AdapterError, EgressRefusedError) as failure:
        # The adapters' errors name the host, the port and the vendor's code, never a secret.
        return NoticeConnectorTest(outcome="failed", detail=str(failure)[:500])
    if outcome == "sent":
        return NoticeConnectorTest(outcome="sent")
    return NoticeConnectorTest(
        outcome="failed", detail="the connector's secret cannot be read; type it again"
    )


@router.get(
    "/orgs/{org}/notice-connectors/{connector}/package",
    response_class=Response,
    operation_id="getOrgNoticeConnectorPackage",
)
async def get_org_notice_connector_package(org: str, connector: str, session: Db, principal: Me) -> Response:
    """The file the administrator installs at the vendor so that the connector reaches the members, written
    from its configuration. 404 for a connector whose type has none; it holds no secret."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    found = (await personal_notices.carriers(session, organisation)).get(connector)
    provider = personal_notices.provider_of(found) if found is not None else None
    if found is None or provider is None or provider.package is None:
        raise not_found("Package", connector)
    try:
        package = provider.package(dict(found.config or {}), await org_base_url(organisation.slug))
    except ConfigurationError as refusal:
        raise unprocessable(str(refusal)) from refusal
    return Response(
        package.content,
        media_type=package.media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{provider.package_name}"',
            "Cache-Control": "no-store",
        },
    )
