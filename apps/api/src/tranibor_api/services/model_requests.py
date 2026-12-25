# SPDX-License-Identifier: Apache-2.0
"""A member asks for a model in a project, an administrator decides (ADR 0384, S106-42).

What may be asked for is a small pure function of the entry, its grant and its provider's standing
(`not_requestable`). The data policy is read when the request is made (D4): in `enforce` a model the
project's data forbids is never asked for, so no administrator is disturbed; in `report` and `off` the
request carries the sentence `enforce` would have refused it with. Nothing here checks a right: the router
does.
"""

from __future__ import annotations

from dataclasses import replace

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import data_classes as rules_of
from tranibor_core.data_classes import DATA_CLASSES
from tranibor_core.models import CatalogueEntry, provider_refusal

from ..db.models import Agent, ModelCatalogueRow, Organization, Project, ProjectAgent, User
from ..db.models.gateway import ModelRequestRow
from ..db.session import in_platform_scope
from ..logging import get_logger
from ..tenant_host import org_base_url
from . import data_policy, personal_notices
from .administrator_notices import organisation_administrators
from .data_policy_report import served_spec
from .data_reach import Reach, project_reach, reach_of
from .model_catalogue import model_facts, price_from
from .model_providers import provider_standing

log = get_logger("tranibor.model_requests")

#: The most requests of one person that may wait in one organisation, as for hosts.
MAX_PENDING_REQUESTS = 20

#: The console pages the notices link to: the administrator's catalogue, and the Library's models.
ADMIN_PATH = "/admin/models"
ASKER_PATH = "/library/models"


def not_requestable(
    row: ModelCatalogueRow,
    project: str,
    *,
    granted: bool,
    standing: tuple[bool, str, tuple[str, ...] | None],
) -> str | None:
    """Why `row` cannot be asked for in `project`, or None. First what would keep it from running even if
    granted (D7: gone from the gateway, its provider, no price), then that it is already usable there.
    `standing` is `provider_standing`'s answer for the entry's provider."""
    name = row.model_name
    if row.missing_since is not None:
        return f"the gateway no longer lists the model `{name}`: it could not run even if granted"
    served, state, prefixes = standing
    priced = price_from(row, None).usable
    unusable = provider_refusal(
        name,
        CatalogueEntry(
            provider_name=row.provider_name,
            served_through_gateway=served,
            provider_state=state,
            served_prefixes=prefixes,
        ),
    )
    if unusable is not None:
        return unusable
    if not priced:
        return f"the model `{name}` has no price: an administrator must set one before it can be asked for"
    if row.enabled:
        return f"the model `{name}` is already enabled for the organisation: there is nothing to ask for"
    if granted:
        return f"the model `{name}` is already granted to the project `{project}`"
    return None


async def standing_of(
    session: AsyncSession, row: ModelCatalogueRow
) -> tuple[bool, str, tuple[str, ...] | None]:
    """The standing of the entry's provider, as the model policy is told it: the deployment's own gateway
    for an entry that names none, `missing` for a provider that is gone."""
    if row.provider_name is None:
        return False, "ok", None
    found = await provider_standing(session, row.org_id, [row.provider_name])
    return found.get(row.provider_name, (False, "missing", None))


async def project_data_reach(session: AsyncSession, organisation: Organization, project: Project) -> Reach:
    """The highest class the project reaches: its floor, and what each agent it pins can reach, in the
    version the pin serves."""
    highest = project_reach(organisation, project)
    pins = (
        await session.execute(
            select(ProjectAgent, Agent)
            .join(Agent, Agent.id == ProjectAgent.agent_id)
            .where(ProjectAgent.project_id == project.id)
            .order_by(Agent.slug)
        )
    ).all()
    for pin, agent in pins:
        found = await served_spec(session, agent, pin)
        if found is None:
            continue
        version, spec = found
        reach = await reach_of(session, organisation, project, agent, version=version, spec=spec)
        if DATA_CLASSES.index(reach.data_class) > DATA_CLASSES.index(highest.data_class):
            highest = reach
    return highest


async def data_verdict(
    session: AsyncSession, organisation: Organization, project: Project, row: ModelCatalogueRow
) -> tuple[str | None, str | None]:
    """`(refusal, warning)` of the organisation's data policy for `row` in `project` (D4): in `enforce` the
    sentence refuses; in `report` and `off` it warns. No security event is recorded: asking runs nothing."""
    policy = data_policy.load_policy(organisation)
    reach = await project_data_reach(session, organisation, project)
    facts = replace(model_facts(row), model_name=row.model_name)
    sentence = rules_of.refusal(facts, reach.data_class, reach.raised_by, policy["rules"])
    if policy["mode"] == "enforce":
        return sentence, None
    return None, sentence


async def count_pending(session: AsyncSession, org_id: str, requested_by: str) -> int:
    return int(
        (
            await session.execute(
                select(func.count())
                .select_from(ModelRequestRow)
                .where(
                    ModelRequestRow.org_id == org_id,
                    ModelRequestRow.status == "pending",
                    func.lower(ModelRequestRow.requested_by) == requested_by.lower(),
                )
            )
        ).scalar_one()
    )


async def pending_of(session: AsyncSession, entry_id: str, project_id: str) -> ModelRequestRow | None:
    return (
        await session.execute(
            select(ModelRequestRow).where(
                ModelRequestRow.entry_id == entry_id,
                ModelRequestRow.project_id == project_id,
                ModelRequestRow.status == "pending",
            )
        )
    ).scalar_one_or_none()


async def tell_the_administrators(
    session: AsyncSession, organisation: Organization, project: Project, request: ModelRequestRow
) -> None:
    """A personal notice (ADR 0246) for each administrator of the organisation but the asker. It never
    raises: a notice never fails the act."""
    try:
        async with in_platform_scope(session):
            ids = await organisation_administrators(session, organisation.id)
            people = (
                await session.execute(
                    select(User.id, User.email).where(User.id.in_(ids), User.is_service.is_(False))
                )
            ).all()
        base = await org_base_url(organisation.slug)
        payload = personal_notices.model_requested_of(
            url=f"{base}{ADMIN_PATH}", project_slug=project.slug, request_id=request.id
        )
        for user_id, email in people:
            if (email or "").lower() == request.requested_by.lower():
                continue
            await personal_notices.queue(
                session,
                org_id=organisation.id,
                user_id=user_id,
                kind=personal_notices.MODEL_REQUESTED,
                reference=request.id,
                payload=payload,
            )
    except Exception as error:
        log.warning("notice.queue_failed", kind=personal_notices.MODEL_REQUESTED, error=type(error).__name__)


async def tell_the_asker(
    session: AsyncSession,
    organisation: Organization,
    project: Project,
    request: ModelRequestRow,
    model_name: str,
) -> None:
    """A personal notice for the person who asked, once their request is decided. It never raises."""
    try:
        member = await personal_notices.member_by_address(session, organisation.id, request.requested_by)
        if member is None:
            log.info("notice.no_addressee", kind=personal_notices.MODEL_REQUEST_DECIDED)
            return
        base = await org_base_url(organisation.slug)
        payload = personal_notices.model_request_decided_of(
            url=f"{base}{ASKER_PATH}",
            project_slug=project.slug,
            model_name=model_name,
            approved=request.status == "approved",
        )
        await personal_notices.queue(
            session,
            org_id=organisation.id,
            user_id=member.id,
            kind=personal_notices.MODEL_REQUEST_DECIDED,
            reference=request.id,
            payload=payload,
        )
    except Exception as error:
        log.warning(
            "notice.queue_failed", kind=personal_notices.MODEL_REQUEST_DECIDED, error=type(error).__name__
        )
