# SPDX-License-Identifier: Apache-2.0
"""A member asks for a model in a project, an administrator decides (ADR 0384, S106-42).

What may be asked for is the state the Library shows (`tranibor_core.model_access.access_of`), read from
the policy a run of the project is judged by (`not_requestable`). The data policy is read when the request
is made (D4): in `enforce` a model the project's data forbids is never asked for, so no administrator is
disturbed; in `report` and `off` the request carries the sentence `enforce` would have refused it with.
Nothing here checks a right: the router does.
"""

from __future__ import annotations

from dataclasses import replace

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import data_classes as rules_of
from tranibor_core.data_classes import DATA_CLASSES
from tranibor_core.model_access import access_of, admits
from tranibor_core.models import PROVIDER_STATE_REFUSALS, CatalogueEntry, provider_refusal

from ..db.models import Agent, ModelCatalogueRow, Organization, Project, ProjectAgent, User
from ..db.models.gateway import ModelRequestRow
from ..db.session import in_platform_scope
from ..logging import get_logger
from ..tenant_host import org_base_url
from . import data_policy, personal_notices
from .administrator_notices import organisation_administrators
from .data_policy_report import served_spec
from .data_reach import Reach, project_reach, reach_of
from .model_catalogue import load_policy, model_facts

log = get_logger("tranibor.model_requests")

#: The most requests of one person that may wait in one organisation, as for hosts.
MAX_PENDING_REQUESTS = 20

#: The console pages the notices link to: the administrator's catalogue, and the Library's models.
ADMIN_PATH = "/admin/models"
ASKER_PATH = "/library/models"


def unusable_reason(name: str, entry: CatalogueEntry, *, project: str | None, missing: bool) -> str | None:
    """Why the entry could not run even if granted (D7), or None: gone from its source, its provider, no
    price. One rule for the list of usable models and for a request.

    A provider that is `direct` or gone is refused here, for a model `project` does not already have: the
    policy a run is judged by leaves such an entry as it is (ADR 0350 §5), and so does the list."""
    if missing:
        return f"the model `{name}` is no longer listed by the source it came from"
    admitted = admits(enabled=entry.enabled, granted_projects=entry.granted_projects, project=project)
    if not admitted and entry.provider_state in PROVIDER_STATE_REFUSALS:
        entry = replace(entry, served_through_gateway=True)
    if (refused := provider_refusal(name, entry)) is not None:
        return refused
    if not entry.priced:
        return (
            f"the model `{name}` has no price: an administrator must set a price for it in the model "
            "catalogue (/admin/models)"
        )
    return None


def not_requestable(
    name: str,
    entry: CatalogueEntry,
    project: str,
    *,
    missing: bool,
    data_refusal: str | None = None,
) -> str | None:
    """Why `name` cannot be asked for in the team's project `project`, or None: the state the Library shows
    (`access_of`), as a sentence. `data_refusal` is the data policy's, when it is enforced."""
    access = access_of(
        name,
        enabled=entry.enabled,
        granted_projects=entry.granted_projects,
        project=project,
        unusable=unusable_reason(name, entry, project=project, missing=missing),
        data_refusal=data_refusal,
        enforced=data_refusal is not None,
    )
    if access.requestable:
        return None
    if access.reason is not None:
        return access.reason
    if access.granted:
        return f"the model `{name}` is already granted to the project `{project}`"
    return f"the model `{name}` is already enabled for the organisation: there is nothing to ask for"


async def judge_request(
    session: AsyncSession, organisation: Organization, project: Project, row: ModelCatalogueRow
) -> tuple[str | None, str | None]:
    """`(refusal, warning)` of a request for `row` in `project`, from the policy a run of the project is
    judged by and from its data (D4, D7)."""
    policy = await load_policy(session, organisation.id, project=project.slug)
    refused, warning = await data_verdict(session, organisation, project, row)
    why = not_requestable(
        row.model_name,
        policy.entries[row.model_name],
        project.slug,
        missing=row.missing_since is not None,
        data_refusal=refused,
    )
    return why, warning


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
