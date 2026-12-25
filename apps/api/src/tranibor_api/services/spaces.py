# SPDX-License-Identifier: Apache-2.0
"""A member's space (ADR 0348, ADR 0134 §1): the one module that knows a project's `kind`.

A space is the place of what a person does on their own behalf in one organisation. Its storage is a
`projects` row of kind `personal`, one per person and organisation, because what executes and is paid for
(work items, runs, policy, the ledger, row-level security) is keyed on a project (ADR 0348 §2). It is never a
project to anyone:

- **left out of every project listing**: the console's, the MCP door's and the A2A door's (`listed`);
- **outside the project frame**: `deps.project_context` answers 404 for it except on the routes declared able
  to serve one (ADR 0348 §5);
- **read by its owner only**: a RESTRICTIVE row-level policy on `projects` lets the platform scope and the
  owner (`app.current_user`) read it, whatever roles another person holds in the organisation; tables keyed
  on a project follow, because their policies resolve the project through `projects` under RLS;
- **named by a reserved slug**, `personal-<12 hex of the user id>`, which no team project may take.

Every behaviour that differs between a team's project and a space asks `capabilities(project)` (or a named
helper of this module) instead of comparing the kind: `apps/api/tests/test_space_kind_ratchet.py` counts the
comparisons left outside this module, and its ceiling only goes down.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Final

from fastapi import status
from sqlalchemy import ColumnElement, exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import ArtifactSchedule, EventRule, Membership, Organization, Project, TaskSubscription, User
from ..db.session import in_platform_scope
from ..errors import ApiError
from ..logging import get_logger
from ..personal_installation import sole_member
from ..schemas.spaces import SpaceState

log = get_logger("tranibor.spaces")

#: The kind of a space's row, and of a team's project (`db.models.projects.PROJECT_KINDS`). Read here only.
PERSONAL: Final = "personal"
STANDARD: Final = "standard"
#: The code of a governed action refused when it is proposed in a space whose owner could never decide it
#: (`actions.refuse_what_nobody_could_decide`).
UNDECIDABLE_IN_SPACE: Final = "undecidable_in_space"
#: The slugs of spaces; a team project's slug may not start with it.
PERSONAL_PREFIX: Final = "personal-"
#: The label a gauge gives every space: a space's slug names a person (`label`).
SPACE_LABEL: Final = "personal"


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What a place offers that the other kind does not (ADR 0348 §2). A team's project offers them all; a
    space none of them."""

    #: People other than an owner hold a role in it, are offered its work items and may hold them; a space
    #: has its owner and nobody else.
    members: bool
    #: A workflow routing chooses the workflow of an item that names none (`PUT /workflow-routing`).
    routing: bool
    #: Publishing a workflow makes it the default of the place when it has none (`publish_workflow`).
    default_workflow: bool
    #: Repositories and a tracker are connected to it (the connectors of the project frame).
    repositories: bool
    #: Triggers declared in its configuration open work items from events (`triggers`).
    project_triggers: bool
    #: An assistant's launch, or an event rule's proposal, files work items in it.
    launches: bool
    #: It is erased for good by the project's own path (ADR 0313); a space goes with its person.
    project_erasure: bool
    #: Artifacts, workflows and tools are granted or published to its members.
    project_grants: bool
    #: A work item of it is handed over or assigned to another person (ADR 0247).
    hand_over: bool
    #: Who ran what is weighed against who approves it (the personal runner's rule, ADR 0248 §9).
    separation_of_duties: bool
    #: Someone other than one person decides its governed actions: a rule that asks for another person, or
    #: for a rank above a project owner's, can be met. In a space its owner alone decides (ADR 0348 §4), so an
    #: action whose rule they can never meet is refused when it is proposed (`actions.propose`).
    others_decide: bool


TEAM_PROJECT: Final = Capabilities(
    members=True,
    routing=True,
    default_workflow=True,
    repositories=True,
    project_triggers=True,
    launches=True,
    project_erasure=True,
    project_grants=True,
    hand_over=True,
    separation_of_duties=True,
    others_decide=True,
)
SPACE: Final = Capabilities(
    members=False,
    routing=False,
    default_workflow=False,
    repositories=False,
    project_triggers=False,
    launches=False,
    project_erasure=False,
    project_grants=False,
    hand_over=False,
    separation_of_duties=False,
    others_decide=False,
)


def is_space(project: object) -> bool:
    """Whether `project` is a space: for what is a matter of identity (the project frame's gate, a gauge's
    label). A behaviour that differs asks `capabilities` instead. A row not flushed yet has no kind: the
    column's default, a team's project."""
    return getattr(project, "kind", None) == PERSONAL


def capabilities(project: object) -> Capabilities:
    """What `project` offers: the one reader of `Project.kind` for behaviour. Takes any object with a `kind`
    (a row, or a bundle's project in the orchestrator); whatever is not a space is a team's project, as
    every comparison this table replaced read it."""
    return SPACE if is_space(project) else TEAM_PROJECT


def owner_of(project: object) -> str | None:
    """The owner of a space, whose own work everything in it is; `None` for a team's project."""
    if not is_space(project):
        return None
    owner = getattr(project, "owner_user_id", None)
    return str(owner) if owner else None


def label(project: Project) -> str:
    """The name a gauge or a capacity line gives `project`: its slug, or `personal` for every space (a space's
    slug names a person; ADR 0348 §7 sums them under one label)."""
    return SPACE_LABEL if is_space(project) else project.slug


def personal_slug(user_id: str) -> str:
    """The reserved slug of a person's space: stable, derived from the user id, never their address."""
    return PERSONAL_PREFIX + hashlib.sha256(user_id.encode()).hexdigest()[:12]


def is_reserved_slug(slug: str) -> bool:
    """A team project may not take a space's slug."""
    return slug.startswith(PERSONAL_PREFIX)


def listed() -> ColumnElement[bool]:
    """The predicate of a project listing, or of a lookup of a team's project by slug: never a space."""
    return Project.kind != PERSONAL


def spaces_only() -> ColumnElement[bool]:
    """The predicate of a query over spaces (a person's tasks, their deliveries, the retention of their
    outputs): the rows `listed` leaves out."""
    return Project.kind == PERSONAL


def space_name(display_name: str | None, email: str) -> str:
    """The name of a person's space: the console says *My space*; this one names whose it is (the migration
    that creates the missing spaces writes the same)."""
    return f"Personal space of {display_name or email}"


async def owned_by(session: AsyncSession, user_id: str, org_ids: Collection[str]) -> dict[str, str]:
    """The person's own space in each of these organisations, `org id → space slug`: where they hold
    `space_owner` (ADR 0348 §4), given here and never by a membership row. One query on the index
    `uq_projects_personal_owner`; none for no organisation. Read in the caller's scope, which must show the
    spaces: the platform scope, or the person's own (`name_the_user`)."""
    if not org_ids:
        return {}
    rows = await session.execute(
        select(Project.org_id, Project.slug).where(
            Project.org_id.in_(sorted(org_ids)), Project.owner_user_id == user_id, spaces_only()
        )
    )
    return {str(org_id): str(slug) for org_id, slug in rows.all()}


async def held_by(session: AsyncSession, user: User, member_of: dict[str, str]) -> dict[str, str]:
    """`Principal.spaces` of a person built outside a request (a discussion's person, a rule's owner, a
    reader on someone's behalf): their own space in each organisation of `member_of` (`org id → slug`, the
    organisations they hold a membership in), `org slug → space slug`. Read in the platform scope, whatever
    the caller's; a machine account has none."""
    if user.is_service or not member_of:
        return {}
    async with in_platform_scope(session):
        owned = await owned_by(session, user.id, member_of)
    return {member_of[org_id]: slug for org_id, slug in owned.items()}


async def may_edit_policy(session: AsyncSession, project: Project, user_id: str) -> bool:
    """Whether `user_id` writes the policy of the space `project`. Its owner's role does not (`space_owner`
    holds no `policy:write`): the organisation governs spaces (ADR 0348 §6). A personal installation's owner
    edits their own (ADR 0242), the one person there and so the one who would govern it."""
    return owner_of(project) == user_id and await sole_member(session, project.org_id)


class NotAMemberError(ApiError):
    """A space is a member's: a person with no membership in the organisation, or a machine account, has
    none. 404, as the organisation itself answers to a non-member (`deps.project_context`)."""

    def __init__(self, organisation: Organization, user: User) -> None:
        super().__init__(
            status.HTTP_404_NOT_FOUND,
            "Space not found",
            f"`{user.email}` has no space in `{organisation.slug}`: a space is a member's",
            extra={"code": NOT_A_MEMBER},
        )


#: The code of `NotAMemberError`'s problem document.
NOT_A_MEMBER: Final = "not_a_member"
#: The code of `SpaceFrozenError`'s (ADR 0348 §10).
SPACE_FROZEN: Final = "space_frozen"
#: What a refusal in a frozen space says, where a reason is a sentence (a stage's reservation).
FROZEN_REFUSAL: Final = "this space's member left the organisation: nothing of it runs (ADR 0348 §10)"


class SpaceFrozenError(ApiError):
    """A turn, a run or a stage in a space whose member left the organisation (ADR 0348 §10). 409: the space
    exists and is kept for the organisation's window, but nothing of it starts."""

    def __init__(self) -> None:
        super().__init__(
            status.HTTP_409_CONFLICT, "Space frozen", FROZEN_REFUSAL, extra={"code": SPACE_FROZEN}
        )


def owner_is_member() -> ColumnElement[bool]:
    """The one definition of a space's state (ADR 0348 §10), as a predicate correlated with `Project`: its
    owner holds a membership of its organisation, on it or on one of its projects. A space is `frozen` where
    this is false; every reader of the state (`is_frozen`, the administrator's list, the retention) asks
    it."""
    return exists().where(Membership.org_id == Project.org_id, Membership.user_id == Project.owner_user_id)


async def _is_member(session: AsyncSession, organisation: Organization, user: User) -> bool:
    """A person with a role in the organisation, on it or on one of its projects (`deps._principal_from_user`
    reads the same rows)."""
    if user.is_service:
        return False
    found = await session.execute(
        select(Membership.id)
        .where(Membership.org_id == organisation.id, Membership.user_id == user.id)
        .limit(1)
    )
    return found.first() is not None


async def _find(session: AsyncSession, organisation: Organization, user: User) -> Project | None:
    return (
        await session.execute(
            select(Project).where(
                Project.org_id == organisation.id, spaces_only(), Project.owner_user_id == user.id
            )
        )
    ).scalar_one_or_none()


async def _read_or_create(session: AsyncSession, organisation: Organization, user: User) -> Project:
    """The person's space, created when missing. Idempotent, and safe when two transactions race: the unique
    index `uq_projects_personal_owner` keeps one, and the loser reads it back."""
    existing = await _find(session, organisation, user)
    if existing is not None:
        return existing
    space = Project(
        org_id=organisation.id,
        slug=personal_slug(user.id),
        name=space_name(user.display_name, user.email),
        # A project with no repository and no connector: what a person's tasks need comes later (ADR 0137).
        config={"org": organisation.slug, "slug": personal_slug(user.id)},
        status="active",
        kind=PERSONAL,
        owner_user_id=user.id,
    )
    try:
        async with session.begin_nested():
            session.add(space)
            await session.flush()
    except IntegrityError:
        raced = await _find(session, organisation, user)
        if raced is None:
            raise
        return raced
    # Its policy is derived from the organisation's space policy from the start (ADR 0348 §6, S105-05).
    from .space_policy import derive_into

    await derive_into(session, space)
    return space


async def ensure_for_membership(
    session: AsyncSession, organisation: Organization, user: User
) -> Project | None:
    """Creates the space a person gets with their membership, in the caller's transaction (ADR 0348 §3):
    every path that makes a person a member of an organisation calls it after writing the membership.
    Idempotent; a machine account gets none (`None`). Runs in the platform scope: an administrator who adds
    a member writes a space that row-level security lets only its owner read.

    It is also the thaw (ADR 0348 §10): a person who comes back finds their space as they left it, its
    window stopped (`frozen_at` cleared) and what ran in their name still paused."""
    if user.is_service:
        return None
    async with in_platform_scope(session):
        space = await _read_or_create(session, organisation, user)
        _thaw(space)
        # Written while the platform scope lasts: flushed at the commit, under the administrator's scope, the
        # update would match no row, which row-level security shows only to the space's owner.
        await session.flush()
        return space


async def space_of(session: AsyncSession, organisation: Organization, user: User) -> Project:
    """The space of a member of the organisation; `NotAMemberError` (404) for anyone else.

    Every member has one since S105-03 (created with the membership, and by the migration for those before),
    so this is a read. A member whose space is still missing (a membership written by an extension that does
    not call `ensure_for_membership` yet, or by a replica of the previous release during an upgrade) gets it
    created here rather than a failure: a member is never refused their own space. The warning
    `spaces.created_on_read` names the organisation and the person, so the path that skipped it is found."""
    async with in_platform_scope(session):
        if not await _is_member(session, organisation, user):
            # A former member's space is kept frozen for the organisation's window: nothing of it starts.
            if not user.is_service and await _find(session, organisation, user) is not None:
                raise SpaceFrozenError()
            raise NotAMemberError(organisation, user)
        space = await _find(session, organisation, user)
        if space is None:
            # A membership written without `memberships.after_membership_started`: said, so that the path that
            # skipped it is found, and the space created all the same.
            log.warning("spaces.created_on_read", org=organisation.slug, user=user.id)
            space = await _read_or_create(session, organisation, user)
        return space


# -- a space's loops run only while it has something to do (S105-19, #3843) -------------------------------


async def wake_loops_on_birth(session: AsyncSession, project: Project) -> None:
    """A work item was just born in `project`: when it is a space, its catch-up loop and, if its policy keeps
    memory, its memory loop run once the birth commits (S105-19).

    The worker's start gives a space no loop while it has nothing to do (`active_projects(loop=...)`), and a
    space's catch-up loop ends by itself after two idle passes: without this, a work item whose own start was
    lost would wait for the next worker start. The loops are started under a policy that reuses an ended
    loop's id and joins a running one (`ensure_tracker_reconciliation`): the "restart only if failed" policy
    of the worker's start would never run a loop that was stopped again. Best effort: the birth never fails
    for it. A team project's loops run whatever it holds: nothing to do here."""
    if not is_space(project):
        return
    from tranibor_core.temporal_connection import organisation_scope

    from ..db.session import after_commit
    from ..temporal import ensure_memory_ingestion, ensure_tracker_reconciliation
    from .definitions import policy_engine

    keeps_memory = (await policy_engine(session, project.id)).memory_enabled()
    slug, org_id = project.slug, project.org_id

    async def wake() -> None:
        with organisation_scope(org_id):  # the loops' payloads under their organisation's key (ADR 0225)
            await ensure_tracker_reconciliation(slug, org_id)
            if keeps_memory:
                await ensure_memory_ingestion(slug, org_id)

    after_commit(session, wake)


# -- a space follows its member (ADR 0348 §10, S105-09) ---------------------------------------------------


async def is_frozen(session: AsyncSession, space: Project) -> bool:
    """Whether its owner holds no membership of its organisation any more (`owner_is_member`). A team's
    project is never frozen. Read in the platform scope: the memberships are the organisation's."""
    if not is_space(space):
        return False
    async with in_platform_scope(session):
        found = await session.execute(
            select(Project.id).where(Project.id == space.id, ~owner_is_member()).limit(1)
        )
        return found.first() is not None


async def state_of(session: AsyncSession, space: Project) -> SpaceState:
    return "frozen" if await is_frozen(session, space) else "active"


async def refuse_if_frozen(session: AsyncSession, space: Project) -> None:
    """`SpaceFrozenError` for a frozen space: where a turn or a run starts from a space already found."""
    if await is_frozen(session, space):
        raise SpaceFrozenError()


async def freeze(
    session: AsyncSession, organisation: Organization, user: User, *, now: datetime | None = None
) -> Project | None:
    """Freezes the person's space once their last membership of the organisation ended, in the caller's
    transaction: every path that ends a membership calls it after the deletion (an administrator's removal,
    an identity provider's sign-in that maps the organisation no more, a merge). Nothing when they still hold
    a membership there, have no space, or are a machine account; idempotent.

    What runs in their name in the organisation is paused (their recipes' schedules, task subscriptions and
    event rules) and their delegations there are revoked; `frozen_at` dates the retention's window, and
    nothing else is written: the state itself is derived (`is_frozen`). A thaw resumes none of it: the person
    who comes back resumes what they choose (ADR 0348 §10)."""
    if user.is_service:
        return None
    async with in_platform_scope(session):
        if await _is_member(session, organisation, user):
            return None
        space = await _find(session, organisation, user)
        if space is None:
            return None
        if space.frozen_at is None:
            space.frozen_at = now or utcnow()
        for model, owner in (
            (ArtifactSchedule, ArtifactSchedule.owner_user_id),
            (TaskSubscription, TaskSubscription.user_id),
            (EventRule, EventRule.user_id),
        ):
            await session.execute(
                update(model)
                .where(owner == user.id, model.org_id == organisation.id, model.enabled.is_(True))
                .values(enabled=False)
                .execution_options(synchronize_session="fetch")
            )
        from .assistant_delegations import end_all_of  # it reads this module's spaces

        await end_all_of(session, user.id, org_id=organisation.id)
        await session.flush()
        return space


def _thaw(space: Project) -> None:
    """The person is a member again: the window stops. What was paused stays paused (ADR 0348 §10)."""
    if space.frozen_at is not None:
        space.frozen_at = None
