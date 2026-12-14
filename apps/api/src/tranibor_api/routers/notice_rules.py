# SPDX-License-Identifier: Apache-2.0
"""Where a project's and an organisation's notices go, what became of them, and a test (ADR 0294 §3, §4, §8).

A project's destinations and rules are its configuration (`notify`, written by `PATCH /projects/{id}`): these
routes say what they may name, try one, and read the outbox. The organisation's own events have no project, so
its rules are written here, by its administrator.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select
from tranibor_adapters.errors import AdapterError, NotReachableError
from tranibor_core import Message, utcnow
from tranibor_core.domain import NoticeReference
from tranibor_core.egress import EgressRefusedError
from tranibor_core.notice_events import Scope, notice_events
from tranibor_core.restricted import WITHHELD, is_marked

from ..audit import record
from ..db.base import uuid7
from ..db.models import Organization, PlaceNotice, Project, WorkItem
from ..deps import Db, Me, ProjectCtx
from ..errors import unprocessable
from ..rbac import Permission
from ..schemas.notice_rules import (
    NoticeDestinationTest,
    NoticeEventView,
    NoticeOptions,
    NoticePlaceConnector,
    NoticeRecord,
    NoticeRecordList,
    NoticeSigningKey,
    OrgNoticeRules,
    OrgNoticeRulesPut,
)
from ..services import notice_routes, place_notices
from ..services.org_connector_access import require_connector_admin
from ..services.organisations import organisation_by_slug
from ..tenant_host import org_base_url

router = APIRouter(tags=["session"])

Limit = Annotated[int, Query(ge=1, le=200)]


def _events(scope: Scope) -> list[NoticeEventView]:
    return [NoticeEventView(name=event.name, label=event.label) for event in notice_events(scope)]


async def _connectors(session: Db, org_id: str, project: Project | None) -> list[NoticePlaceConnector]:
    views = []
    for name, connector in (await notice_routes.connectors_for(session, org_id, project)).items():
        spec = notice_routes.place_of(connector)
        if spec is not None and spec.place is not None:
            views.append(
                NoticePlaceConnector(
                    connector=name,
                    connector_type=f"{connector.kind}/{connector.type}",
                    label=spec.label,
                    target_schema=dict(spec.place),
                    ready=spec.needs is None or spec.needs in (connector.secret_refs or {}),
                )
            )
    return views


async def _records(session: Db, rows: list[PlaceNotice]) -> NoticeRecordList:
    """The rows as a reader may see them: a work item marked since its notice left takes its title back."""
    ids = {item_id for row in rows if (item_id := (row.payload.get("refs") or {}).get("work_item_id"))}
    items = (
        {i.id: i for i in (await session.execute(select(WorkItem).where(WorkItem.id.in_(ids)))).scalars()}
        if ids
        else {}
    )

    def line(row: PlaceNotice) -> str:
        item_id = (row.payload.get("refs") or {}).get("work_item_id")
        hidden = item_id and (item_id not in items or is_marked(items[item_id]))
        return WITHHELD if hidden else str(row.payload.get("line") or "")

    views = []
    for row in rows:
        last = row.outcomes[-1] if row.outcomes else {}
        views.append(
            NoticeRecord(
                id=row.id,
                event=row.event,
                destination=row.destination,
                title=str(row.payload.get("title") or ""),
                line=line(row),
                url=str(row.payload.get("url") or ""),
                status=row.status,
                attempts=row.attempts,
                outcome=last.get("outcome"),
                error=last.get("error"),
                created_at=row.created_at,
                closed_at=row.closed_at,
            )
        )
    return NoticeRecordList(items=views)


async def _try(
    session: Db, organisation: Organization, project: Project | None, destination: str, url: str
) -> NoticeDestinationTest:
    route = await notice_routes.route_of(session, organisation, project, destination)
    if route is None:
        raise unprocessable(f"`{destination}` is not a destination that can be told: save it first")
    message = Message(
        title="Test notice",
        body="Notices of Tranibor reach this destination.",
        url=url,
        notice=NoticeReference(
            id=uuid7(),
            event="notice.test",
            organisation=organisation.slug,
            project=project.slug if project is not None else None,
            created_at=utcnow(),
        ),
    )
    try:
        await place_notices.send(session, organisation, route, message)
    except NotReachableError as refusal:
        return NoticeDestinationTest(outcome="not_reachable", detail=str(refusal)[:500])
    except (AdapterError, EgressRefusedError) as failure:
        # The adapters' errors name the host and the vendor's code, never a secret.
        return NoticeDestinationTest(outcome="failed", detail=str(failure)[:500])
    except Exception as failure:  # a transport's or a resolver's: its text may hold an address
        return NoticeDestinationTest(outcome="failed", detail=type(failure).__name__)
    return NoticeDestinationTest(outcome="sent")


# ───────────────────────────────── a project ────────────────────────────────────


@router.get(
    "/projects/{id}/notice-options", response_model=NoticeOptions, operation_id="getProjectNoticeOptions"
)
async def get_project_notice_options(ctx: ProjectCtx, session: Db) -> NoticeOptions:
    ctx.require(Permission.PROJECT_READ)
    notify = notice_routes.routing_of_project(ctx.project)
    return NoticeOptions(
        events=_events("project"),
        connectors=await _connectors(session, ctx.project.org_id, ctx.project),
        signed_webhooks=await notice_routes.signed_webhooks(session, ctx.project),
        own_connector=not notify.destinations and await notice_routes.has_own_route(session, ctx.project),
    )


@router.get("/projects/{id}/notices", response_model=NoticeRecordList, operation_id="listProjectNotices")
async def list_project_notices(ctx: ProjectCtx, session: Db, limit: Limit = 50) -> NoticeRecordList:
    ctx.require(Permission.PROJECT_READ)
    query = select(PlaceNotice).where(PlaceNotice.project_id == ctx.id)
    rows = await session.execute(query.order_by(PlaceNotice.created_at.desc()).limit(limit))
    return await _records(session, list(rows.scalars()))


@router.post(
    "/projects/{id}/notice-destinations/{destination}/test",
    response_model=NoticeDestinationTest,
    operation_id="testProjectNoticeDestination",
)
async def test_project_notice_destination(
    destination: str, ctx: ProjectCtx, session: Db
) -> NoticeDestinationTest:
    """Sends one test notice to a destination as it is saved. 422 when it cannot be told."""
    ctx.require(Permission.PROJECT_WRITE)
    organisation = await organisation_by_slug(session, ctx.org_slug)
    url = f"{await org_base_url(ctx.org_slug)}/p/{ctx.slug}/settings/notifications"
    outcome = await _try(session, organisation, ctx.project, destination, url)
    await record(
        session,
        ctx.principal,
        "project.notice_test",
        org_id=ctx.project.org_id,
        target_type="project",
        target_id=ctx.id,
        destination=destination,
        outcome=outcome.outcome,
    )
    return outcome


@router.post(
    "/projects/{id}/notice-destinations/{destination}/signing-key",
    response_model=NoticeSigningKey,
    operation_id="mintNoticeSigningKey",
)
async def mint_notice_signing_key(destination: str, ctx: ProjectCtx, session: Db) -> NoticeSigningKey:
    """Mints the key the project's webhook is signed with, and shows it this once. Asked again, it makes a
    new one, and the one before stops signing."""
    ctx.require(Permission.PROJECT_WRITE)
    organisation = await organisation_by_slug(session, ctx.org_slug)
    key, version = await notice_routes.mint_key(
        session, organisation, ctx.project, destination, ctx.principal.email
    )
    await record(
        session,
        ctx.principal,
        "project.notice_key_minted",
        org_id=ctx.project.org_id,
        target_type="project",
        target_id=ctx.id,
        destination=destination,
        version=version,
    )
    return NoticeSigningKey(key=key, version=version)


# ───────────────────────────────── the organisation ─────────────────────────────


async def _org_view(session: Db, organisation: Organization) -> OrgNoticeRules:
    routing = notice_routes.routing_of_organisation(organisation)
    return OrgNoticeRules(
        destinations=routing.destinations,
        rules=routing.rules,
        events=_events("organisation"),
        connectors=await _connectors(session, organisation.id, None),
    )


@router.get("/orgs/{org}/notice-rules", response_model=OrgNoticeRules, operation_id="getOrgNoticeRules")
async def get_org_notice_rules(org: str, session: Db, principal: Me) -> OrgNoticeRules:
    require_connector_admin(principal, org)
    return await _org_view(session, await organisation_by_slug(session, org))


@router.put("/orgs/{org}/notice-rules", response_model=OrgNoticeRules, operation_id="putOrgNoticeRules")
async def put_org_notice_rules(
    org: str, body: OrgNoticeRulesPut, session: Db, principal: Me
) -> OrgNoticeRules:
    """Writes where the organisation's own events go, whole."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    before = notice_routes.routing_of_organisation(organisation)
    await notice_routes.require_valid(session, organisation.id, None, body, before=before)
    written = body.model_dump(mode="json", exclude_none=True)
    settings = dict(organisation.settings or {})
    settings[notice_routes.SETTING] = written
    organisation.settings = settings  # reassigned: a mutated JSON column is not tracked
    await record(
        session,
        principal,
        "org.notice_rules",
        org_id=organisation.id,
        target_type="org",
        target_id=organisation.id,
        destinations=[destination.name for destination in body.destinations],
        rules=written["rules"],
    )
    await session.flush()
    return await _org_view(session, organisation)


@router.get("/orgs/{org}/notices", response_model=NoticeRecordList, operation_id="listOrgNotices")
async def list_org_notices(org: str, session: Db, principal: Me, limit: Limit = 50) -> NoticeRecordList:
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    query = select(PlaceNotice).where(PlaceNotice.org_id == organisation.id, PlaceNotice.project_id.is_(None))
    rows = await session.execute(query.order_by(PlaceNotice.created_at.desc()).limit(limit))
    return await _records(session, list(rows.scalars()))


@router.post(
    "/orgs/{org}/notice-destinations/{destination}/test",
    response_model=NoticeDestinationTest,
    operation_id="testOrgNoticeDestination",
)
async def test_org_notice_destination(
    org: str, destination: str, session: Db, principal: Me
) -> NoticeDestinationTest:
    """Sends one test notice to a destination as it is saved. 422 when it cannot be told."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    url = f"{await org_base_url(organisation.slug)}/admin/notifications"
    outcome = await _try(session, organisation, None, destination, url)
    await record(
        session,
        principal,
        "org.notice_test",
        org_id=organisation.id,
        target_type="org",
        target_id=organisation.id,
        destination=destination,
        outcome=outcome.outcome,
    )
    return outcome
