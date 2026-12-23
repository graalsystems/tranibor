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
from dataclasses import dataclass
from typing import Final

from sqlalchemy import ColumnElement, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Organization, Project, User

#: The kind of a space's row, and of a team's project (`db.models.projects.PROJECT_KINDS`). Read here only.
PERSONAL: Final = "personal"
STANDARD: Final = "standard"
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


async def find_personal_space(
    session: AsyncSession, organisation: Organization, user: User
) -> Project | None:
    """The person's space in the organisation, if it exists."""
    return (
        await session.execute(
            select(Project).where(
                Project.org_id == organisation.id, spaces_only(), Project.owner_user_id == user.id
            )
        )
    ).scalar_one_or_none()


async def personal_space(session: AsyncSession, organisation: Organization, user: User) -> Project:
    """The person's space in the organisation, created on first use. Idempotent, and safe when two requests
    of the same person race: the unique index keeps one, and the loser reads it back."""
    existing = await find_personal_space(session, organisation, user)
    if existing is not None:
        return existing
    space = Project(
        org_id=organisation.id,
        slug=personal_slug(user.id),
        name=f"Personal space of {user.display_name or user.email}",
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
        raced = await find_personal_space(session, organisation, user)
        if raced is None:
            raise
        return raced
    return space
