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
  (`task_reads.unattended_why`, the rule `acting_for_read` applies at the call), or when its owner agreed to
  it in their name for that revision (S102-12, ADR 0338 §2, `automation_delegations.holding`);
- **its last batch of writes**, which the page reads and decides through `/me/write-batches`;
- **the organisation's `automations`** (ADR 0334 §8, S102-10): while it is off, the page says so instead of
  offering to run or schedule a revision that names tools, which the API refuses (403 `automations_off`).

The runs of a recipe (`run_items`) are the make work items of its owner's personal space that wrote one of its
versions or ran it again (`make_jobs.again_of`).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final, Literal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType
from tranibor_core.automations_setting import automations_enabled_of
from tranibor_core.make import TASK, Recipe, tool_names
from tranibor_core.recipe_trace import Figure, figures_of, printed_lines

from ..db.models import (
    AgentSessionRecord,
    ArtifactRecord,
    ArtifactSchedule,
    Delegation,
    Event,
    Organization,
    Project,
    User,
    WorkItem,
    WriteBatch,
    WriteBatchLine,
)
from ..errors import ApiError, not_found
from ..rbac import Principal
from ..schemas import PageMeta
from . import (
    automation_delegations,
    make_again,
    make_jobs,
    person_artifacts,
    recipe_replays,
    recipe_tools,
    recipe_traces,
    scheduled_reads,
    task_reads,
)
from .assistant_delegations import end_of
from .broker import BrokerTool
from .recipe_replays import FigureChange
from .spaces import space_of
from .work_failure import died

#: What a scheduled run does with one operation its recipe names.
REACHES: Final = "reaches"
PROPOSES: Final = "proposes"
NEEDS_YOU: Final = "needs_you"
NOT_OFFERED: Final = "not_offered"
#: A read a run by hand makes and a scheduled one does not (S108-02, ADR 0356 §1, §2).
NOT_ON_SCHEDULE: Final = "not_on_schedule"
OnSchedule = Literal["reaches", "proposes", "needs_you", "not_offered", "not_on_schedule"]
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
    #: The organisation's `automations` (ADR 0334 §8, S102-10): `off`, a revision that names tools neither
    #: runs nor is scheduled, and the page says so instead of offering it.
    automations: Literal["on", "off"] = "off"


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

    async def reach(self, name: str, covered: Delegation | None = None) -> Reach:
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
        refused = await scheduled_reads.refused_reads(self.session, self.space, [name]) if self.space else []
        if refused:
            return Reach(connector, operation, access, NOT_ON_SCHEDULE, refused[0].sentence)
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
        if covered is not None and _covers(covered, tool):
            # S102-12, ADR 0338 §2: the owner agreed to this read in their name on the schedule.
            return Reach(
                connector,
                operation,
                access,
                REACHES,
                "A scheduled run reads it in your name, under the reads you agreed to until "
                f"{end_of(covered)[0]:%Y-%m-%d}.",
            )
        return Reach(
            connector,
            operation,
            access,
            NEEDS_YOU,
            f"A scheduled run cannot read it: {why}. It reads it when you run it by hand; on the schedule "
            "the run stops at this call and the schedule stops with it.",
        )


def _covers(delegation: Delegation, tool: BrokerTool) -> bool:
    return any(
        n.get("need") == tool.connector.name and tool.operation.name in n.get("operations", [])
        for n in delegation.needs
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
    # `owned_head` read the head: its organisation and owner exist, and the owner is a member.
    space = (
        await space_of(session, organisation, user) if organisation is not None and user is not None else None
    )
    found = (
        await recipe_tools.owner_reach(session, space, user.id)
        if space is not None and user is not None
        else {}
    )
    judge = _Judge(session, space, found, await _installation_of(session, head.installation_id, head.origin))
    revisions: list[Revision] = []
    for rows, recipe in reversed(_revisions(made)):
        covered = (
            await automation_delegations.holding_for(session, head, recipe, head.owner_user_id)
            if recipe.tools
            else None
        )
        revisions.append(
            Revision(
                version=rows[0].version,
                last_version=rows[-1].version,
                versions=len(rows),
                script_digest=recipe.script_digest,
                question=recipe.question,
                made_at=rows[0].created_at,
                parameters=recipe.parameters is not None,
                tools=[await judge.reach(name, covered) for name in tool_names(list(recipe.tools))],
            )
        )
    schedule = await make_again.schedule_of(session, head.id)
    current = made[-1][0].version
    scheduled = (schedule.version or current) if schedule is not None else None
    items = await run_items(session, Owned(head.id, head.org_id, head.owner_user_id), made)
    on = automations_enabled_of(organisation.settings if organisation is not None else None)
    return Overview(
        head.id, current, scheduled, revisions, await _last_batch(session, items), "on" if on else "off"
    )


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
    space = await space_of(session, organisation, user)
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


# -- its runs (S102-08, ADR 0334 §9) ------------------------------------------------------------------------

#: How a run started: the make the discussion asked for, its owner's hand, its schedule, or its owner's hand
#: again from the page of an earlier run.
STARTED_IN_DISCUSSION: Final = "discussion"
STARTED_BY_HAND: Final = "by_hand"
STARTED_ON_SCHEDULE: Final = "schedule"
STARTED_AGAIN: Final = "again"
#: A replay of a revision on a previous run's recorded answers (ADR 0341 §3, S102-18): it made no version.
STARTED_REPLAY: Final = "replay"
#: Its owner's test of the schedule (S102-27): a scheduled run started now, which left the schedule as it was.
STARTED_REHEARSAL: Final = "rehearsal"
#: The runs a page lists, newest first.
LISTED_RUNS: Final = 50
#: The lines of a failed script's output a run's page shows, masked.
OUTPUT_LINES: Final = 200
#: What a failed run's batch says when it wanted more writes than a batch holds (`write_batches.close`).
_OVERFLOWED = "more than"
_SUCCESS = "success"


@dataclass(frozen=True, slots=True)
class Run:
    """One run of the recipe, as its owner's page lists it: never what it read."""

    work_item_id: str
    key: str
    started: str
    started_at: datetime
    ended_at: datetime | None
    duration_s: float | None
    state: Literal["running", "succeeded", "failed"]
    version: int | None
    made_version: int | None
    script_digest: str
    params: dict[str, object] | None
    reads: int
    proposed: int
    left_out: int
    batch_id: str | None
    batch_state: str | None
    failure: str | None
    #: A replay's (S102-18): the run whose recorded answers it read.
    replay_of: str | None = None


#: Who a call went out as (`broker.identity_used`), as the journal of `tool.called` keeps it.
Identity = Literal["person", "member_secret", "connector"]
_IDENTITIES: Final[dict[str, Identity]] = {
    "person": "person",
    "member_secret": "member_secret",
    "connector": "connector",
}


@dataclass(frozen=True, slots=True)
class Call:
    """The calls of one operation, as whom they went out: how many, what became of them, and when."""

    connector: str
    operation: str
    access: Literal["read", "write"]
    identity: Identity | None
    count: int
    succeeded: int
    refused: int
    failed: int
    first_at: datetime
    last_at: datetime


@dataclass(frozen=True, slots=True)
class RunDetail:
    run: Run
    calls: list[Call]
    #: The last lines the script printed when it failed, masked as a job's output is (ADR 0056 §6).
    output: list[str]
    #: Its trace (ADR 0341 §1, S102-16): the last lines it printed on its standard output whatever its end,
    #: masked; the figures it wrote in `figures.json`, masked, or why they were refused; how many calls its
    #: trace holds and their size, read one page at a time (`recipe_traces.calls_page`).
    printed: list[str] = field(default_factory=list)
    figures: list[Figure] = field(default_factory=list)
    figures_refused: str | None = None
    traced_calls: int = 0
    traced_bytes: int = 0
    #: A replay's (ADR 0341 §3, S102-18): its figures beside those of the run it replayed.
    comparison: list[FigureChange] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Of:
    """What the runs of one artifact are read with."""

    artifact_id: str
    made: list[tuple[ArtifactRecord, Recipe]]
    schedule: ArtifactSchedule | None
    items: list[WorkItem]


async def _of(session: AsyncSession, principal: Principal, artifact_id: str, *, limit: int = MAX_RUNS) -> _Of:
    head = await person_artifacts.owned_head(session, principal, artifact_id)
    made = _with_recipes(await person_artifacts.made_revisions(session, head, limit=MAX_VERSIONS))
    items = await run_items(session, Owned(head.id, head.org_id, head.owner_user_id), made, limit=limit)
    return _Of(head.id, made, await make_again.schedule_of(session, head.id), items)


async def runs_of(session: AsyncSession, principal: Principal, artifact_id: str) -> list[WorkItem]:
    """The work items of the runs of the artifact `principal` owns; 404 for anyone else."""
    return (await _of(session, principal, artifact_id)).items


def _started(item: WorkItem) -> str:
    again = make_jobs.again_of(item)
    if again is None:
        return STARTED_IN_DISCUSSION
    if again.is_replay:
        return STARTED_REPLAY
    if again.rehearsal:
        return STARTED_REHEARSAL
    if again.by == make_jobs.ON_SCHEDULE:
        return STARTED_ON_SCHEDULE
    return STARTED_AGAIN if again.after else STARTED_BY_HAND


async def _calls(session: AsyncSession, item_ids: list[str]) -> dict[str, list[Event]]:
    """The journal of each run's tool calls (`tool.called` with the origin `recipe`), oldest first."""
    if not item_ids:
        return {}
    rows = await session.execute(
        select(Event)
        .where(Event.work_item_id.in_(item_ids), Event.type == EventType.TOOL_CALLED)
        .order_by(Event.ts)
    )
    found: dict[str, list[Event]] = {}
    for event in rows.scalars():
        if (event.payload or {}).get("origin") == recipe_tools.ORIGIN and event.work_item_id:
            found.setdefault(event.work_item_id, []).append(event)
    return found


async def _batches(session: AsyncSession, item_ids: list[str]) -> dict[str, WriteBatch]:
    """Each run's batch of writes (one per run), with its lines' states counted."""
    if not item_ids:
        return {}
    rows = await session.execute(
        select(WriteBatch).where(WriteBatch.work_item_id.in_(item_ids)).order_by(WriteBatch.created_at)
    )
    return {batch.work_item_id: batch for batch in rows.scalars()}


async def _line_states(session: AsyncSession, batch_ids: list[str]) -> dict[str, dict[str, int]]:
    if not batch_ids:
        return {}
    rows = await session.execute(
        select(WriteBatchLine.batch_id, WriteBatchLine.state, func.count())
        .where(WriteBatchLine.batch_id.in_(batch_ids))
        .group_by(WriteBatchLine.batch_id, WriteBatchLine.state)
    )
    found: dict[str, dict[str, int]] = {}
    for batch_id, state, count in rows.all():
        found.setdefault(str(batch_id), {})[str(state)] = int(count)
    return found


async def _made_document(session: AsyncSession, item_id: str) -> dict[str, object]:
    """What the make's job wrote of its run (`made`): its status, exit code and the tail of its output."""
    from .artifacts import latest

    row = await latest(session, item_id, "made")
    return dict(row.content) if row is not None and isinstance(row.content, dict) else {}


async def _outcome(session: AsyncSession, item: WorkItem) -> str | None:
    """How the run's work item ended (its terminal state's outcome), None while it runs."""
    if item.closed_at is None:
        return None
    from .definitions import work_item_workflow, workflow_model

    state = workflow_model(await work_item_workflow(session, item)).states.get(item.state)
    return str(state.outcome) if state is not None and state.terminal else "cancelled"


def _refused_calls(events: list[Event], *codes: str) -> list[str]:
    """The operations a call of which was refused with one of `codes`: nobody behind it
    (`identity_unavailable`, ADR 0334 §3), or a read a scheduled run may not make (ADR 0356)."""
    return sorted(
        {
            str((e.payload or {}).get("tool") or "")
            for e in events
            if (e.payload or {}).get("refusal") in codes
        }
    )


def _is_dead(item: WorkItem) -> bool:
    """Not closed, and nothing moves it any more: its workflow failed (a start the cluster refused, say).
    One that waits for a service resumes by itself, and still runs."""
    return item.closed_at is None and died(item.failure)


def _failure(
    item: WorkItem,
    outcome: str | None,
    made: dict[str, object],
    batch: WriteBatch | None,
    schedule: ArtifactSchedule | None,
    events: list[Event],
) -> str | None:
    """What went wrong, in sentences the platform writes: the schedule's stop, a call with nobody behind it,
    the script's exit, a bound reached, an end that is not a success. None for a run that went well, or that
    runs."""
    said: list[str] = []
    if schedule is not None and schedule.last_work_item_id == item.id and schedule.stopped:
        said.append(f"Its schedule stopped: {schedule.stopped}.")
    refused = (item.documents or {}).get(make_jobs.REHEARSAL_REFUSED)
    if refused:
        # A test of the schedule (S102-27) stops nothing: what would have stopped it is said here.
        said.append(
            f"The scheduled run would be refused: {str(refused).rstrip('.')}. "
            "Its schedule was left as it was."
        )
    for name in _refused_calls(events, "identity_unavailable"):
        connector, _, operation = name.partition("__")
        said.append(
            f"`{operation}` of `{connector}` needed a person behind the call, and a scheduled run has none: "
            "it was not called."
        )
    off_schedule = (scheduled_reads.FORBIDDEN_BY_POLICY, scheduled_reads.CONNECTOR_OFF_SCHEDULE)
    for name in _refused_calls(events, *off_schedule):
        connector, _, operation = name.partition("__")
        said.append(f"A scheduled run may not read `{operation}` of `{connector}`: it was not called.")
    error = str(made.get("error") or "").strip()
    if made.get("status") == "failed" or error:
        said.append(f"The script ended with exit code {made.get('exit_code')}: its last lines are below.")
    if batch is not None and batch.overflowed:
        said.append(f"It proposed nothing: {batch.reason or 'it wanted more writes than a batch holds'}.")
    if outcome is not None and outcome != _SUCCESS and not said:
        said.append(f"It ended without finishing (`{outcome}`).")
    if _is_dead(item) and not said:
        # Never the record's own message: it may name the deployment's objects and addresses.
        said.append("The platform could not run it to its end: run it again, or tell an administrator.")
    return " ".join(said) or None


async def _run_of(
    session: AsyncSession,
    of: _Of,
    item: WorkItem,
    events: list[Event],
    batch: WriteBatch | None,
    lines: dict[str, int],
) -> tuple[Run, dict[str, object]]:
    outcome = await _outcome(session, item)
    made = await _made_document(session, item.id) if item.closed_at is not None else {}
    failure = _failure(item, outcome, made, batch, of.schedule, events)
    state: Literal["running", "succeeded", "failed"] = (
        "failed"
        if _is_dead(item)
        else "running"
        if item.closed_at is None
        else ("failed" if failure else "succeeded")
    )
    wrote = [row.version for row, recipe in of.made if recipe.work_item_id == item.id]
    again = make_jobs.again_of(item)
    script = (item.fields or {}).get("script")
    params = (item.fields or {}).get("params")
    reads = sum(
        1
        for e in events
        if (e.payload or {}).get("access") != "write"
        and 200 <= int((e.payload or {}).get("status_code") or 0) < 300
    )
    ended = item.closed_at
    run = Run(
        work_item_id=item.id,
        key=item.tracker_key,
        started=_started(item),
        started_at=item.created_at,
        ended_at=ended,
        duration_s=(ended - item.created_at).total_seconds() if ended is not None else None,
        state=state,
        version=(again.version if again is not None else (min(wrote) if wrote else None)),
        made_version=max(wrote) if wrote else None,
        script_digest="sha256:" + hashlib.sha256(str(script or "").encode("utf-8")).hexdigest(),
        params=dict(params) if isinstance(params, dict) else None,
        reads=reads,
        proposed=sum(n for state_, n in lines.items() if state_ != "already_done"),
        left_out=lines.get("already_done", 0),
        batch_id=batch.id if batch is not None else None,
        batch_state=batch.state if batch is not None else None,
        failure=failure,
        replay_of=again.replay_of if again is not None and again.is_replay else None,
    )
    return run, made


async def last_run_states(
    session: AsyncSession, schedules: list[ArtifactSchedule]
) -> dict[str, Literal["running", "succeeded", "failed"]]:
    """How the last run each schedule started ended, by schedule id, judged as `_run_of` judges it, in
    queries whose number does not grow with the schedules (S108-04). Nothing for one that has not started a
    run, or whose run is gone. The caller has established who may know it: the owner, or an administrator
    under the platform scope (S108-03: the state only, never why)."""
    last = {s.last_work_item_id: s for s in schedules if s.last_work_item_id}
    if not last:
        return {}
    rows = await session.execute(select(WorkItem).where(WorkItem.id.in_(sorted(last))))
    items = list(rows.scalars())
    closed = [item for item in items if item.closed_at is not None]
    ids = [item.id for item in closed]
    calls = await _calls(session, ids)
    batches = await _batches(session, ids)
    made = await _made_documents(session, ids)
    from .definitions import work_item_workflows, workflow_model

    workflows = await work_item_workflows(session, closed)
    models = {row.id: workflow_model(row) for row in workflows.values() if row is not None}
    found: dict[str, Literal["running", "succeeded", "failed"]] = {}
    for item in items:
        schedule = last[item.id]
        if item.closed_at is None:
            found[schedule.id] = "failed" if _is_dead(item) else "running"
            continue
        row = workflows.get(item.id)
        state = models[row.id].states.get(item.state) if row is not None else None
        outcome = str(state.outcome) if state is not None and state.terminal else "cancelled"
        failure = _failure(
            item, outcome, made.get(item.id, {}), batches.get(item.id), schedule, calls.get(item.id, [])
        )
        found[schedule.id] = "failed" if failure else "succeeded"
    return found


async def _made_documents(session: AsyncSession, item_ids: list[str]) -> dict[str, dict[str, object]]:
    """`_made_document` of several runs, in one query."""
    if not item_ids:
        return {}
    rows = await session.execute(
        select(ArtifactRecord.work_item_id, ArtifactRecord.content)
        .where(ArtifactRecord.work_item_id.in_(item_ids), ArtifactRecord.name == "made")
        .order_by(ArtifactRecord.version)
    )
    return {str(item): dict(c) for item, c in rows.tuples() if isinstance(c, dict)}


async def runs(session: AsyncSession, principal: Principal, artifact_id: str) -> list[Run]:
    """The recipe's runs, newest first, for its owner only (404 otherwise): how each started, the revision and
    the values it ran with, its state and duration, its counts and its batch's state."""
    of = await _of(session, principal, artifact_id, limit=LISTED_RUNS)
    ids = [item.id for item in of.items]
    events, batches = await _calls(session, ids), await _batches(session, ids)
    lines = await _line_states(session, [b.id for b in batches.values()])
    listed: list[Run] = []
    for item in of.items:
        batch = batches.get(item.id)
        run, _ = await _run_of(
            session, of, item, events.get(item.id, []), batch, lines.get(batch.id, {}) if batch else {}
        )
        listed.append(run)
    return listed


def _grouped(events: list[Event]) -> list[Call]:
    """The calls by operation and identity, in the order each was first made; never what they carried."""
    groups: dict[tuple[str, str | None], list[Event]] = {}
    for event in events:
        payload = event.payload or {}
        groups.setdefault((str(payload.get("tool") or ""), payload.get("identity")), []).append(event)
    calls: list[Call] = []
    for (name, identity), found in groups.items():
        connector, _, operation = name.partition("__")
        codes = [int((e.payload or {}).get("status_code") or 0) for e in found]
        access: Literal["read", "write"] = (
            "write" if (found[0].payload or {}).get("access") == "write" else "read"
        )
        calls.append(
            Call(
                connector=connector,
                operation=operation,
                access=access,
                identity=_IDENTITIES.get(str(identity)) if identity else None,
                count=len(found),
                succeeded=sum(1 for c in codes if 200 <= c < 300),
                refused=sum(1 for c in codes if 400 <= c < 500),
                failed=sum(1 for c in codes if c >= 500 or c < 200),
                first_at=found[0].ts,
                last_at=found[-1].ts,
            )
        )
    return calls


def _output(made: dict[str, object]) -> list[str]:
    """The last `OUTPUT_LINES` lines the script printed, each masked."""
    from tranibor_core.redaction import redact

    error = str(made.get("error") or "")
    return [redact(line) for line in error.splitlines()[-OUTPUT_LINES:]]


async def run(session: AsyncSession, principal: Principal, artifact_id: str, item_id: str) -> RunDetail:
    """One run of the recipe, for its owner only: 404 for anyone else and for a work item that is not one of
    its runs."""
    of = await _of(session, principal, artifact_id)
    item = next((i for i in of.items if i.id == item_id), None)
    if item is None:
        raise not_found("Run", item_id)
    events = (await _calls(session, [item.id])).get(item.id, [])
    batch = (await _batches(session, [item.id])).get(item.id)
    lines = (await _line_states(session, [batch.id])).get(batch.id, {}) if batch is not None else {}
    found, made = await _run_of(session, of, item, events, batch, lines)
    figures, refused = figures_of(made)
    traced, size = await recipe_traces.summary(session, item.id)
    _, changes = await recipe_replays.comparison(session, item)
    return RunDetail(
        found,
        _grouped(events),
        _output(made) if found.state == "failed" else [],
        printed=printed_lines(made, most=OUTPUT_LINES),
        figures=figures,
        figures_refused=refused,
        traced_calls=traced,
        traced_bytes=size,
        comparison=changes,
    )


async def run_item(session: AsyncSession, principal: Principal, artifact_id: str, item_id: str) -> WorkItem:
    """The work item of one run of the recipe, for its owner only: 404 for anyone else and for a work item
    that is not one of its runs."""
    of = await _of(session, principal, artifact_id)
    item = next((i for i in of.items if i.id == item_id), None)
    if item is None:
        raise not_found("Run", item_id)
    return item


async def trace_calls(
    session: AsyncSession,
    principal: Principal,
    artifact_id: str,
    item_id: str,
    *,
    cursor: str | None,
    limit: int,
) -> tuple[list[recipe_traces.TraceCall], PageMeta]:
    """One page of what a run's calls answered (ADR 0341 §1), for the recipe's owner only (404 otherwise)."""
    item = await run_item(session, principal, artifact_id, item_id)
    return await recipe_traces.calls_page(session, item.id, cursor=cursor, limit=limit)


# -- its notices (S102-08, ADR 0334 §9, ADR 0246) ----------------------------------------------------------


async def _tell(
    session: AsyncSession,
    *,
    kind: str,
    org_id: str,
    user_id: str,
    reference: str,
    path: str,
    refs: dict[str, str],
) -> bool:
    """Queues one notice of the owner's automation, linking to `path` on the console; never raises."""
    from ..tenant_host import org_base_url_of_id
    from . import personal_notices

    base = await org_base_url_of_id(session, org_id)
    payload = personal_notices.automation_notice_of(kind, url=f"{base}{path}", refs=refs)
    return await personal_notices.queue(
        session, org_id=org_id, user_id=user_id, kind=kind, reference=reference, payload=payload
    )


async def _owner_of(session: AsyncSession, item: WorkItem) -> tuple[str, str] | None:
    """`(organisation, owner)` of a run: the owner of the personal space it runs in."""
    project = await session.get(Project, item.project_id)
    if project is None or not project.owner_user_id:
        return None
    return project.org_id, project.owner_user_id


async def _failed(session: AsyncSession, item: WorkItem) -> bool:
    """Whether the run failed, as its owner is told it (`_failure`, its schedule's stop aside)."""
    made = await _made_document(session, item.id)
    batch = (await _batches(session, [item.id])).get(item.id)
    events = (await _calls(session, [item.id])).get(item.id, [])
    return _failure(item, await _outcome(session, item), made, batch, None, events) is not None


async def tell_versions(session: AsyncSession, item: WorkItem, wrote: list[person_artifacts.Checked]) -> None:
    """A run its schedule started wrote these new versions: its owner is told once of each
    (`artifact_version_ready`, ADR 0356 §6), readers or not. Called once their render checks have settled.
    Nothing for a run by hand, a test of the schedule, from a discussion or a
    replay (the person is there), for a run that failed (it
    has its own notice, `tell_failed`), nor for a version its readers already read. A batch of writes the run
    proposed has its own notice too: that one asks for another gesture, and this one is still sent."""
    again = make_jobs.again_of(item)
    owner = await _owner_of(session, item)
    if again is None or again.by != make_jobs.ON_SCHEDULE or again.rehearsal or owner is None or not wrote:
        return
    if await _failed(session, item):
        return
    from ..tenant_host import org_base_url_of_id
    from . import personal_notices

    base = (await org_base_url_of_id(session, owner[0])).rstrip("/")
    for one in wrote:
        version, published = one.revision.version, one.published_version
        if published is not None and published >= version:
            continue
        await personal_notices.queue(
            session,
            org_id=owner[0],
            user_id=owner[1],
            kind=personal_notices.ARTIFACT_VERSION_READY,
            reference=f"{again.artifact}@{version}",
            payload=personal_notices.version_ready_of(
                artifact_id=again.artifact,
                url=f"{base}/artifacts/{again.artifact}",
                # The file's name, never the artifact's title: a title may say what it is about.
                name=one.revision.name,
                version=version,
                published=published,
                scheduled=True,
                check_failed=(one.revision.checks or {}).get("status") == "failed",
            ),
        )


async def tell_failed(session: AsyncSession, item: WorkItem) -> bool:
    """A run of an automation that failed tells its owner once (`automation_failed`): a run again of an
    artifact (by hand or on its schedule) whose script failed, that wanted more writes than a batch holds, or
    whose work item did not end in a success. The make the discussion asked for is told in its discussion."""
    again = make_jobs.again_of(item)
    owner = await _owner_of(session, item)
    if again is None or again.is_replay or owner is None or item.closed_at is None:
        # A replay's end is told in its discussion (ADR 0341 §3): its owner asked for it there.
        return False
    if not await _failed(session, item):
        return False
    from . import personal_notices

    return await _tell(
        session,
        kind=personal_notices.AUTOMATION_FAILED,
        org_id=owner[0],
        user_id=owner[1],
        reference=item.id,
        path=f"/artifacts/{again.artifact}/runs/{item.id}",
        refs={"artifact_id": again.artifact, "work_item_id": item.id},
    )


async def tell_stopped(session: AsyncSession, schedule: ArtifactSchedule) -> bool:
    """A schedule that stopped by itself tells its owner once per stop (`automation_stopped`)."""
    from . import personal_notices

    stop = schedule.last_window or schedule.last_work_item_id or "set"
    return await _tell(
        session,
        kind=personal_notices.AUTOMATION_STOPPED,
        org_id=schedule.org_id,
        user_id=schedule.owner_user_id,
        reference=f"{schedule.id}@{stop}",
        path=f"/artifacts/{schedule.artifact_id}",
        refs={"artifact_id": schedule.artifact_id},
    )


async def tell_suspension(session: AsyncSession, schedule: ArtifactSchedule, since: datetime) -> bool:
    """The owner is told in person that an administrator suspended their automation, or resumed it (the
    schedule no longer says `suspended_at`): once per gesture, `since` being that suspension's instant."""
    from . import personal_notices

    kind = (
        personal_notices.AUTOMATION_SUSPENDED
        if schedule.suspended_at is not None
        else personal_notices.AUTOMATION_RESUMED
    )
    return await _tell(
        session,
        kind=kind,
        org_id=schedule.org_id,
        user_id=schedule.owner_user_id,
        reference=f"{schedule.id}@{since.strftime('%Y%m%dT%H%M%S%f')}",
        path=f"/artifacts/{schedule.artifact_id}",
        refs={"artifact_id": schedule.artifact_id},
    )


async def scheduled(session: AsyncSession, artifact_id: str) -> bool:
    """Whether the artifact has a schedule that is on."""
    found = await make_again.schedule_of(session, artifact_id)
    return found is not None and found.enabled


async def tell_agreement_ending(session: AsyncSession, delegation: Delegation) -> bool:
    """An agreement that ends soon tells its owner once (`automation_agreement_ending`, ADR 0356 §8); whether
    the notice is queued, or was already."""
    from . import personal_notices

    artifact = str(delegation.artifact_id)
    kind = personal_notices.AUTOMATION_AGREEMENT_ENDING
    await _tell(
        session,
        kind=kind,
        org_id=delegation.org_id,
        user_id=delegation.user_id,
        reference=delegation.id,
        path=f"/artifacts/{artifact}",
        refs={"artifact_id": artifact, "delegation_id": delegation.id},
    )
    return await personal_notices.stands(session, delegation.user_id, kind, delegation.id)


async def tell_batch(session: AsyncSession, batch: WriteBatch, kind: str) -> bool:
    """A batch of writes that waits tells its owner when it is proposed (`batch_proposed`) and the day before
    it expires (`batch_expiring`), once each; the delivery drops it once the batch no longer waits."""
    item = await session.get(WorkItem, batch.work_item_id)
    again = make_jobs.again_of(item) if item is not None else None
    path = f"/artifacts/{again.artifact}/runs/{batch.work_item_id}" if again is not None else "/artifacts"
    return await _tell(
        session,
        kind=kind,
        org_id=batch.org_id,
        user_id=batch.owner_user_id,
        reference=batch.id,
        path=path,
        refs={"batch_id": batch.id, **({"artifact_id": again.artifact} if again is not None else {})},
    )


__all__ = [
    "NEEDS_YOU",
    "NOT_OFFERED",
    "NOT_ON_SCHEDULE",
    "PROPOSES",
    "REACHES",
    "Call",
    "Overview",
    "Owned",
    "Reach",
    "Revision",
    "Run",
    "RunDetail",
    "last_run_states",
    "overview",
    "run",
    "run_item",
    "run_items",
    "runs",
    "runs_of",
    "tell_batch",
    "tell_failed",
    "tell_stopped",
    "tell_suspension",
    "trace_calls",
]
