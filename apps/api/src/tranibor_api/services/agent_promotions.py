# SPDX-License-Identifier: Apache-2.0
"""A personal agent's promotion, asked for by its owner and decided by whoever it needs (ADR 0348 §13).

The owner asks for the organisation or for a project, for the agent's latest version. While the request is
pending, whoever decides it reads the agent (`agent_governance`: an org_admin for the organisation, the
project's project_owner or an org_admin for a project). Accepting moves the agent, as `changeAgentScope` does,
and is refused when the agent has a newer version than the one asked for. Refusing says why. The owner may
withdraw it. One request is pending per agent at a time (a partial unique index); an agent whose owner left is
read by nobody, and its pending request is withdrawn with the hand-over (ADR 0252 §3).

People are told in person (S105-20, ADR 0246), in the act's own transaction and never failing it: whoever
decides a request is told it waits for them (`agent_promotion_asked`, to `deciders`), and its owner is told
when it is accepted or refused. A withdrawal, the owner's or the hand-over's, tells nobody; a request that no
longer waits for its decider when the notice leaves is not told of (`still_told`).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Role
from tranibor_core import utcnow

from ..audit import record
from ..db.models import Agent, AgentVersion, Membership, Organization, Project, User
from ..db.models.agents import PENDING, AgentPromotionRequest
from ..db.session import in_platform_scope
from ..errors import conflict, not_found
from ..logging import get_logger
from ..rbac import Permission, Principal
from ..schemas import AgentPromotionAsk, AgentPromotionRequestDto
from ..tenant_host import org_base_url
from . import personal_notices
from .agent_access import enforce_decision, project_in_org
from .agent_governance import ORG, PERSONAL, PROJECT, Action, Subject, decide, is_admin, subject_of

log = get_logger("tranibor.agent_promotions")

#: The reason a request is withdrawn when its agent's owner leaves (ADR 0252 §3).
OWNER_LEFT = "the agent's owner left the organisation"


async def _latest_version(session: AsyncSession, agent: Agent) -> int:
    latest = await session.scalar(
        select(func.max(AgentVersion.version)).where(AgentVersion.agent_id == agent.id)
    )
    return int(latest or 0)


async def ask(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    agent: Agent,
    body: AgentPromotionAsk,
) -> AgentPromotionRequest:
    """The owner asks; a second request while one is pending is a 409 that names it."""
    subject = await subject_of(session, agent)
    enforce_decision(
        decide(
            principal,
            organisation.slug,
            subject,
            Action.ASK_PROMOTION,
            project_slug=body.project,
            target_scope=body.scope,
        )
    )
    if subject.asked is not None:
        where = (
            "the organisation" if subject.asked.scope == ORG else f"project `{subject.asked.project_slug}`"
        )
        raise conflict(f"a promotion of `{agent.slug}` to {where} is already waiting: withdraw it first")
    version = await _latest_version(session, agent)
    if version == 0:
        raise conflict(f"`{agent.slug}` has no version yet: publish one before asking to share it")
    project = await project_in_org(session, organisation, body.project) if body.project else None
    request = AgentPromotionRequest(
        org_id=organisation.id,
        agent_id=agent.id,
        asked_by=principal.user_id,
        target_scope=body.scope,
        project_id=project.id if project else None,
        version=version,
        message=body.message,
        status=PENDING,
    )
    session.add(request)
    await session.flush()
    await record(
        session,
        principal,
        "agent.promotion.ask",
        org_id=organisation.id,
        target_type="agent",
        target_id=agent.id,
        request=request.id,
        scope=body.scope,
        project=body.project,
        version=version,
    )
    await _tell(session, organisation, request, agent, personal_notices.AGENT_PROMOTION_ASKED)
    return request


async def request_in_org(
    session: AsyncSession, organisation: Organization, request_id: str
) -> AgentPromotionRequest:
    request = await session.get(AgentPromotionRequest, request_id)
    if request is None or request.org_id != organisation.id:
        raise not_found("AgentPromotionRequest", request_id)
    return request


async def _pending_with_agent(
    session: AsyncSession, organisation: Organization, request_id: str
) -> tuple[AgentPromotionRequest, Agent]:
    request = await request_in_org(session, organisation, request_id)
    agent = await session.get(Agent, request.agent_id)
    if agent is None:
        raise not_found("AgentPromotionRequest", request_id)
    if request.status != PENDING:
        raise conflict(f"this promotion was already {request.status}")
    return request, agent


def _close(
    request: AgentPromotionRequest, principal: Principal | None, status: str, reason: str | None
) -> None:
    request.status = status
    request.decided_by = principal.user_id if principal is not None and principal.kind == "user" else None
    request.decided_at = utcnow()
    request.reason = reason


async def accept(
    session: AsyncSession, principal: Principal, organisation: Organization, request_id: str
) -> tuple[AgentPromotionRequest, Agent]:
    """Moves the agent where its owner asked, for the version they asked for."""
    request, agent = await _pending_with_agent(session, organisation, request_id)
    subject = await subject_of(session, agent)
    enforce_decision(decide(principal, organisation.slug, subject, Action.DECIDE_PROMOTION))
    latest = await _latest_version(session, agent)
    if latest != request.version:
        raise conflict(
            f"`{agent.slug}` has changed since its owner asked (v{request.version}, now v{latest}): "
            "refuse this request, its owner asks again for the version to share"
        )
    before = agent.scope
    agent.scope = request.target_scope
    agent.project_id = request.project_id
    _close(request, principal, "accepted", None)
    await session.flush()
    await record(
        session,
        principal,
        "agent.scope",
        org_id=organisation.id,
        target_type="agent",
        target_id=agent.id,
        before=before,
        after=agent.scope,
        project=(await session.get(Project, request.project_id)).slug if request.project_id else None,  # type: ignore[union-attr]
        request=request.id,
        version=request.version,
    )
    await _tell(session, organisation, request, agent, personal_notices.AGENT_PROMOTION_ACCEPTED)
    return request, agent


async def refuse(
    session: AsyncSession, principal: Principal, organisation: Organization, request_id: str, reason: str
) -> AgentPromotionRequest:
    request, agent = await _pending_with_agent(session, organisation, request_id)
    subject = await subject_of(session, agent)
    enforce_decision(decide(principal, organisation.slug, subject, Action.DECIDE_PROMOTION))
    _close(request, principal, "refused", reason)
    await session.flush()
    await record(
        session,
        principal,
        "agent.promotion.refuse",
        org_id=organisation.id,
        target_type="agent",
        target_id=agent.id,
        request=request.id,
        reason=reason,
    )
    await _tell(session, organisation, request, agent, personal_notices.AGENT_PROMOTION_REFUSED)
    return request


async def withdraw(
    session: AsyncSession, principal: Principal, organisation: Organization, request_id: str
) -> AgentPromotionRequest:
    """The owner takes their request back; nobody else does."""
    request, agent = await _pending_with_agent(session, organisation, request_id)
    if agent.owner_id is None or agent.owner_id != principal.user_id:
        raise not_found("AgentPromotionRequest", request_id)
    _close(request, principal, "withdrawn", None)
    await session.flush()
    await record(
        session,
        principal,
        "agent.promotion.withdraw",
        org_id=organisation.id,
        target_type="agent",
        target_id=agent.id,
        request=request.id,
    )
    return request


async def withdraw_for_orphaned(session: AsyncSession, agent: Agent) -> int:
    """The pending request of an agent whose owner left: withdrawn, so that nobody reads it (ADR 0252 §3)."""
    result = await session.execute(
        update(AgentPromotionRequest)
        .where(AgentPromotionRequest.agent_id == agent.id, AgentPromotionRequest.status == PENDING)
        .values(status="withdrawn", decided_at=utcnow(), reason=OWNER_LEFT)
    )
    return int(getattr(result, "rowcount", 0) or 0)


# ───────────────────────────────── who is told ──────────────────────────────────


def _without_administration(principal: Principal) -> Principal:
    """The same person, their administrator's roles set aside: what they decide as a project's owner."""
    return replace(
        principal,
        org_roles={org: role for org, role in principal.org_roles.items() if role is not Role.ORG_ADMIN},
        project_roles={
            key: role for key, role in principal.project_roles.items() if role is not Role.ORG_ADMIN
        },
    )


async def deciders(
    session: AsyncSession, organisation: Organization, request: AgentPromotionRequest, agent: Agent
) -> list[str]:
    """Who is told that a pending request waits for their decision, by user id: the people `decide` lets
    decide it (`Action.DECIDE_PROMOTION`, the rule `accept` and `refuse` enforce), never its asker. To the
    organisation, its administrators. To a project, its project_owners (an organisation-wide one included,
    as `decide` counts them), and its administrators only when the project has none, so that every request
    to every project does not tell every administrator. Read at the platform scope: whoever decides is not
    necessarily visible to the asker's session."""
    from ..knowledge.on_behalf import principal_in_org

    subject = await _subject_asked(session, request, agent)
    if subject is None:
        return []
    reaches = (
        Membership.project_id.is_(None)
        if request.project_id is None
        else or_(Membership.project_id.is_(None), Membership.project_id == request.project_id)
    )
    # Only these roles can decide a promotion; `decide` then judges each person with every role they hold.
    emails = (
        await session.execute(
            select(User.email)
            .join(Membership, Membership.user_id == User.id)
            .where(
                Membership.org_id == organisation.id,
                Membership.role.in_([Role.ORG_ADMIN.value, Role.PROJECT_OWNER.value]),
                reaches,
                User.is_service.is_(False),
            )
            .distinct()
        )
    ).scalars()
    decides: list[str] = []
    owners: list[str] = []
    for email in sorted(e for e in emails if e):
        principal = await principal_in_org(session, organisation.id, email)
        if (
            principal is None
            or not decide(principal, organisation.slug, subject, Action.DECIDE_PROMOTION).allowed
        ):
            continue
        decides.append(principal.user_id)
        alone = _without_administration(principal)
        if (
            request.target_scope == PROJECT
            and decide(alone, organisation.slug, subject, Action.DECIDE_PROMOTION).allowed
        ):
            owners.append(principal.user_id)
    told = owners or decides
    return [user_id for user_id in told if user_id != request.asked_by]


async def _subject_asked(
    session: AsyncSession, request: AgentPromotionRequest, agent: Agent
) -> Subject | None:
    """The agent as the rules read it while `request` is pending (one request is pending per agent at a time,
    so it is the one `subject_of` finds); `None` once it is not."""
    if request.status != PENDING:
        return None
    subject = await subject_of(session, agent)
    return subject if subject.asked is not None else None


async def _tell(
    session: AsyncSession,
    organisation: Organization,
    request: AgentPromotionRequest,
    agent: Agent,
    kind: str,
) -> None:
    """Queue `kind` for whoever it is told to: the deciders of a request asked, the owner of one decided. In
    the act's own transaction, behind a savepoint: a failure is logged and the act goes on."""
    try:
        async with session.begin_nested(), in_platform_scope(session):
            if kind == personal_notices.AGENT_PROMOTION_ASKED:
                people = await deciders(session, organisation, request, agent)
            elif request.asked_by and request.decided_by != request.asked_by:
                people = [request.asked_by]  # an owner who decided their own request knows already
            else:
                people = []
        if not people:
            log.info("notice.no_addressee", kind=kind, request_id=request.id)
            return
        base = await org_base_url(organisation.slug)
        payload = personal_notices.promotion_notice_of(
            kind, url=f"{base}/agents/{agent.slug}#agent-promotion", request_id=request.id
        )
        for user_id in people:
            await personal_notices.queue(
                session,
                org_id=organisation.id,
                user_id=user_id,
                kind=kind,
                reference=request.id,
                payload=payload,
            )
    except Exception as error:  # a notice never fails the act
        log.warning("notice.queue_failed", kind=kind, error=f"{type(error).__name__}: {error}"[:200])


async def still_told(session: AsyncSession, kind: str, request_id: str, user: User) -> bool:
    """Whether a promotion's notice still has something to tell the person when it leaves: the request still
    pending and theirs to decide (`decide`, as they are now), or, for its owner, still the decision they are
    told of. A request withdrawn or decided by someone else meanwhile is not told of."""
    from ..knowledge.on_behalf import principal_in_org

    request = await session.get(AgentPromotionRequest, request_id) if request_id else None
    if request is None:
        return False
    if kind == personal_notices.AGENT_PROMOTION_ACCEPTED:
        return request.status == "accepted" and request.asked_by == user.id
    if kind == personal_notices.AGENT_PROMOTION_REFUSED:
        return request.status == "refused" and request.asked_by == user.id
    if user.is_service or not user.email or user.id == request.asked_by:
        return False
    agent = await session.get(Agent, request.agent_id)
    organisation = await session.get(Organization, request.org_id)
    if agent is None or organisation is None:
        return False
    subject = await _subject_asked(session, request, agent)
    principal = await principal_in_org(session, request.org_id, user.email)
    if subject is None or principal is None or principal.user_id != user.id:
        return False
    return decide(principal, organisation.slug, subject, Action.DECIDE_PROMOTION).allowed


async def visible_requests(
    session: AsyncSession, principal: Principal, organisation: Organization, *, status: str | None
) -> list[AgentPromotionRequest]:
    """The requests the caller asked for (their own agents'), decided, or decides now: an org_admin every
    pending one, a project_owner those to their projects. Never one of an agent whose owner left."""
    mine = Agent.owner_id == principal.user_id
    decided_by_me = AgentPromotionRequest.decided_by == principal.user_id
    pending = AgentPromotionRequest.status == PENDING
    clauses: list[Any] = [mine, decided_by_me]
    if is_admin(principal, organisation.slug):
        clauses.append(pending)
    else:
        owned = [
            key.split("/", 1)[1]
            for key in principal.project_roles
            if key.startswith(f"{organisation.slug}/")
            and principal.can(Permission.AGENT_PROJECT_MANAGE, organisation.slug, key.split("/", 1)[1])
        ]
        if principal.can(Permission.AGENT_PROJECT_MANAGE, organisation.slug):
            owned_ids = select(Project.id).where(Project.org_id == organisation.id)
        else:
            owned_ids = select(Project.id).where(Project.org_id == organisation.id, Project.slug.in_(owned))
        clauses.append(
            pending
            & (AgentPromotionRequest.target_scope == PROJECT)
            & AgentPromotionRequest.project_id.in_(owned_ids)
        )
    query = (
        select(AgentPromotionRequest)
        .join(Agent, Agent.id == AgentPromotionRequest.agent_id)
        .where(
            AgentPromotionRequest.org_id == organisation.id,
            or_(*clauses),
            # A pending request is read only while its agent is personal and has its owner (ADR 0252 §3).
            or_(~pending, (Agent.scope == PERSONAL) & Agent.owner_id.is_not(None)),
        )
        .order_by(AgentPromotionRequest.created_at.desc())
    )
    if status is not None:
        query = query.where(AgentPromotionRequest.status == status)
    return list((await session.execute(query)).scalars())


async def request_dto(session: AsyncSession, request: AgentPromotionRequest) -> AgentPromotionRequestDto:
    agent = await session.get(Agent, request.agent_id)
    assert agent is not None
    owner = await session.get(User, agent.owner_id) if agent.owner_id else None
    decider = await session.get(User, request.decided_by) if request.decided_by else None
    project = await session.get(Project, request.project_id) if request.project_id else None
    return AgentPromotionRequestDto(
        id=request.id,
        agent=agent.slug,
        agent_name=agent.display_name,
        owner=owner.email if owner else None,
        scope=request.target_scope,
        project=project.slug if project else None,
        version=request.version,
        message=request.message,
        status=request.status,
        asked_at=request.created_at,
        decided_by=decider.email if decider else None,
        decided_at=request.decided_at,
        reason=request.reason,
    )
