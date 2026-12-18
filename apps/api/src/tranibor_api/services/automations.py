# SPDX-License-Identifier: Apache-2.0
"""The console's page of an automation (S102-06, ADR 0334 §1, §3, §4, §6): a person's recipe as its owner
manages it.

"Automation" is the console's word for a recipe that names tools; the code keeps *recipe* (ADR 0334 §1). This
module reads, for the artifact's owner only (`person_artifacts.owned_head`: 404 for anyone else):

- **its revisions**: the versions a make wrote, grouped where the script did not change (a run again writes a
  version with the same script), newest first, each with its request, its script's digest and its tools;
- **which revision runs**: the newest a make wrote runs by hand; the schedule runs the one it was set on
  (`artifact_schedules.version`, `make_again.put_schedule`), and a schedule set before S102-06 the newest;
- **what a scheduled run reaches**, operation by operation, by the rules that judge each call, never written
  again here: a name the owner may not call in Ask now is refused at the start (`recipe_tools.refusal_of`), a
  write is proposed into the run's batch (`write_batches`), and a read is reached only when it needs no person
  (`task_reads.unattended_why`, the rule `acting_for_read` applies at the call);
- **its last batch of writes**, which the page reads and decides through `/me/write-batches`.

The runs of a recipe (`run_items`) are the make work items of its owner's personal space that wrote one of its
versions or ran it again (`make_jobs.again_of`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Final, Literal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.make import TASK, Recipe, tool_names

from ..db.models import (
    AgentSessionRecord,
    ArtifactRecord,
    Organization,
    Project,
    User,
    WorkItem,
    WriteBatch,
)
from ..errors import ApiError
from ..rbac import Principal
from . import make_again, make_jobs, person_artifacts, recipe_tools, task_reads
from .broker import BrokerTool
from .personal_spaces import find_personal_space

#: What a scheduled run does with one operation its recipe names.
REACHES: Final = "reaches"
PROPOSES: Final = "proposes"
NEEDS_YOU: Final = "needs_you"
NOT_OFFERED: Final = "not_offered"
OnSchedule = Literal["reaches", "proposes", "needs_you", "not_offered"]
#: The versions read to draw the revisions, newest first.
MAX_VERSIONS: Final = 500
#: The runs of a recipe read, newest first.
MAX_RUNS: Final = 200


@dataclass(frozen=True, slots=True)
class Reach:
    """One operation a revision names, and what a run its schedule started does with it, in a sentence."""

    connector: str
    operation: str
    access: Literal["read", "write"]
    on_schedule: OnSchedule
    sentence: str


@dataclass(frozen=True, slots=True)
class Revision:
    """A revision of the recipe: the versions in a row that one script made, the first and the last."""

    version: int
    last_version: int
    versions: int
    script_digest: str
    question: str
    made_at: datetime
    parameters: bool
    tools: list[Reach]


@dataclass(frozen=True, slots=True)
class Overview:
    artifact_id: str
    current_version: int
    scheduled_version: int | None
    revisions: list[Revision]
    last_batch_id: str | None


def _with_recipes(rows: list[ArtifactRecord]) -> list[tuple[ArtifactRecord, Recipe]]:
    """The versions a make wrote with their recipes, in the order given."""
    return [(row, recipe) for row in rows if (recipe := make_jobs.recipe_of(row)) is not None]


def _revisions(made: list[tuple[ArtifactRecord, Recipe]]) -> list[tuple[list[ArtifactRecord], Recipe]]:
    """The versions grouped where the script did not change, oldest first."""
    groups: list[tuple[list[ArtifactRecord], Recipe]] = []
    for row, recipe in made:
        if groups and groups[-1][1].script_digest == recipe.script_digest:
            groups[-1][0].append(row)
        else:
            groups.append(([row], recipe))
    return groups


async def _installation_of(session: AsyncSession, installation_id: str | None, origin: str) -> str | None:
    """The installation whose bindings judge a recipe's calls: the head's, else its discussion's."""
    if installation_id:
        return installation_id
    record = await session.get(AgentSessionRecord, origin)
    return str(record.installation_id) if record is not None and record.installation_id else None


class _Judge:
    """What a scheduled run does with each operation, by the rules that judge its calls (module docstring)."""

    def __init__(
        self,
        session: AsyncSession,
        space: Project | None,
        found: dict[str, BrokerTool],
        installation_id: str | None,
    ) -> None:
        self.session, self.space, self.found, self.installation_id = session, space, found, installation_id

    async def reach(self, name: str) -> Reach:
        connector, _, operation = name.partition("__")
        tool = self.found.get(name)
        refusal = (
            await recipe_tools.refusal_of(self.session, self.space, self.found, name)
            if self.space is not None
            else "its owner has no personal space to run it in"
        )
        access: Literal["read", "write"] = "write" if tool is not None and tool.is_write else "read"
        if refusal is not None or tool is None:
            sentence = (
                f"No run calls it now: {refusal or 'it is not an operation you may call in Ask'}. A run "
                "that names it is refused at its start."
            )
            return Reach(connector, operation, access, NOT_OFFERED, sentence)
        if tool.is_write:
            return Reach(
                connector,
                operation,
                access,
                PROPOSES,
                "It writes: a scheduled run proposes it in its batch, and nothing is written until you "
                "confirm the batch, as you.",
            )
        why = (
            await task_reads.unattended_why(self.session, self.installation_id, tool)
            if self.installation_id
            else "the assistant the recipe was made with is no longer installed"
        )
        if why is None:
            return Reach(
                connector,
                operation,
                access,
                REACHES,
                "A scheduled run reads it: it needs no person behind the call.",
            )
        return Reach(
            connector,
            operation,
            access,
            NEEDS_YOU,
            f"A scheduled run cannot read it: {why}. It reads it when you run it by hand; on the schedule "
            "the run stops at this call and the schedule stops with it.",
        )


async def overview(session: AsyncSession, principal: Principal, artifact_id: str) -> Overview:
    """The automation's revisions, which one runs by hand and on the schedule, what a scheduled run reaches
    and its last batch: for its owner only (404 otherwise); 409 `no_recipe` when no make wrote it."""
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    made = _with_recipes(await person_artifacts.made_revisions(session, head, limit=MAX_VERSIONS))
    if not made:
        raise ApiError(
            409,
            "Conflict",
            "this artifact was not made by a script: it has no recipe to manage",
            extra={"code": make_again.NO_RECIPE},
        )
    organisation = await session.get(Organization, head.org_id)
    user = await session.get(User, head.owner_user_id)
    space = (
        await find_personal_space(session, organisation, user)
        if organisation is not None and user is not None
        else None
    )
    found = await recipe_tools.owner_reach(session, space, user.id) if space is not None and user else {}
    judge = _Judge(session, space, found, await _installation_of(session, head.installation_id, head.origin))
    revisions: list[Revision] = []
    for rows, recipe in reversed(_revisions(made)):
        revisions.append(
            Revision(
                version=rows[0].version,
                last_version=rows[-1].version,
                versions=len(rows),
                script_digest=recipe.script_digest,
                question=recipe.question,
                made_at=rows[0].created_at,
                parameters=recipe.parameters is not None,
                tools=[await judge.reach(name) for name in tool_names(list(recipe.tools))],
            )
        )
    schedule = await make_again.schedule_of(session, head.id)
    current = made[-1][0].version
    scheduled = (schedule.version or current) if schedule is not None else None
    items = await run_items(session, Owned(head.id, head.org_id, head.owner_user_id), made)
    return Overview(head.id, current, scheduled, revisions, await _last_batch(session, items))


async def _last_batch(session: AsyncSession, items: list[WorkItem]) -> str | None:
    if not items:
        return None
    found = (
        await session.execute(
            select(WriteBatch.id)
            .where(WriteBatch.work_item_id.in_([i.id for i in items]), WriteBatch.state != "recording")
            .order_by(WriteBatch.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return str(found) if found is not None else None


@dataclass(frozen=True, slots=True)
class Owned:
    """What the runs of an artifact are found by: the artifact a door returned, and its owner."""

    artifact_id: str
    org_id: str
    owner_user_id: str


async def run_items(
    session: AsyncSession,
    owned: Owned,
    made: list[tuple[ArtifactRecord, Recipe]],
    *,
    limit: int = MAX_RUNS,
) -> list[WorkItem]:
    """The runs of the artifact's recipe, newest first: the make work items of its owner's personal space that
    wrote one of its versions (`made`), or that ran it again (by hand or on the schedule), whatever became of
    them."""
    organisation = await session.get(Organization, owned.org_id)
    user = await session.get(User, owned.owner_user_id)
    if organisation is None or user is None:
        return []
    space = await find_personal_space(session, organisation, user)
    if space is None:
        return []
    wrote = {recipe.work_item_id for _, recipe in made}
    # A run again is keyed `TASK-make-<owner>-again-<artifact>-…` (`make_again`): its key finds it, its own
    # record of the artifact it ran says it is this one.
    prefix = f"TASK-{TASK}-{user.id[:8]}-again-{owned.artifact_id[:8]}"
    rows = await session.execute(
        select(WorkItem)
        .where(
            WorkItem.project_id == space.id,
            or_(WorkItem.tracker_key.like(f"{prefix}%"), WorkItem.id.in_(wrote or {""})),
        )
        .order_by(WorkItem.created_at.desc())
        .limit(limit)
    )
    found: list[WorkItem] = []
    for item in rows.scalars():
        again = make_jobs.again_of(item)
        if item.id in wrote or (again is not None and again.artifact == owned.artifact_id):
            found.append(item)
    return found


__all__ = [
    "NEEDS_YOU",
    "NOT_OFFERED",
    "PROPOSES",
    "REACHES",
    "Overview",
    "Owned",
    "Reach",
    "Revision",
    "overview",
    "run_items",
]
