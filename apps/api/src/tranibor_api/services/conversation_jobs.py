# SPDX-License-Identifier: Apache-2.0
"""The background jobs of a discussion: `POST|GET /me/conversations/{id}/jobs` (S63-77, ADR 0239 points 3
and 7).

`POST` is the Research switch: the person's own gesture, so a person session (an API token is refused with
`decision_requires_session`, as for the confirmation of a proposal). It starts the house assistant's task
through `assistant_tasks.run_now`, the path of the click and of the confirmation of a proposal: the work item
is in the person's personal space, charged to it, with no delegation. The run is handed what the person's own
turn can see and nothing the run would have to read as them: the question, the focus card (built here, as the
person), and the references of the discussion's ready files. A discussion that holds files marks the run
`restricted`, so that the workflow keeps the web away from them (ADR 0239 point 5).

`GET` lists the discussion's jobs: the work item's state, the current step's label, counts taken from the
run's journal and the elapsed time. No model call. Stop is the work item's own `stop` action, never a route
of this module. The report comes back through `task_delivery` (the `conversation` kind), not from here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import (
    AgentSessionRecord,
    AssistantInstallation,
    Organization,
    Project,
    Run,
    RunEvent,
    WorkItem,
)
from ..errors import ApiError, conflict, unprocessable
from ..rbac import Principal
from . import assistant_tasks, discussion_files, make_jobs
from .conversation_origin import bound_project_id, writes_allowed
from .conversation_platform_reads import focus_card
from .definitions import work_item_workflows, workflow_model
from .handed_files import is_terminal
from .personal_spaces import PERSONAL

TASK = "research"
#: The focus card the workflow accepts (`metadata.inputs.focus.maxLength`).
FOCUS_CAP = 20_000
#: How many of the discussion's jobs are listed (the newest). The filter on the discussion is made in SQL
#: (S63-95): a long-lived discussion's older job is found however many other work items the person made.
JOBS_CAP = 20
#: How many journal lines of EACH job are counted (its newest): a chatty job does not use up another's share
#: (S63-110).
EVENTS_CAP = 5_000
SOURCE_TOOLS = frozenset({"web_fetch", "read_artifact", "knowledge_read"})
SEARCH_TOOLS = frozenset({"web_search", "knowledge_search"})


@dataclass(frozen=True)
class Job:
    id: str
    key: str
    task: str
    state: str
    status: str
    step: str
    counts: dict[str, int]
    started_at: datetime
    ended_at: datetime | None
    elapsed_seconds: int
    budget_usd: float | None


async def start(  # noqa: PLR0913 - the gesture's fields, a make's form keyword-only
    session: AsyncSession,
    principal: Principal,
    record: AgentSessionRecord,
    question: str,
    *,
    check_plan: bool = False,
    task: str = TASK,
    script: str | None = None,
    parameters: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> tuple[WorkItem, str]:
    """Starts the research run of this discussion, as its person, or its make (`make_jobs.start`, S97-08).
    Returns the work item and the personal space's slug."""
    from ..decision_session import require_person_session

    if task == make_jobs.TASK:
        return await make_jobs.start(
            session, principal, record, question, script, parameters=parameters, params=params
        )

    require_person_session(principal, "starting a research run")
    if bound_project_id(record) is not None or not writes_allowed(record):
        raise ApiError(
            403,
            "Forbidden",
            "this discussion was opened with a restricted token: it starts no run",
            extra={"code": "restricted_token"},
        )
    asked = question.strip()
    if not asked:
        raise unprocessable("`question` is empty")
    row = await session.get(AssistantInstallation, record.installation_id) if record.installation_id else None
    organisation = await session.get(Organization, record.org_id)
    if row is None or organisation is None:
        raise conflict("this discussion has no assistant: it has no task to run")
    fields: dict[str, Any] = {"question": asked}
    card = await focus_card(session, record)
    if card:
        fields["focus"] = card[:FOCUS_CAP]
    ready = [
        f.id
        for f in await discussion_files.list_files(session, record.id)
        if f.state == "ready" and f.kind == "document"  # S63-93: research reads documents, not images
    ]
    if ready:
        fields["files"] = ready
        fields["restricted"] = True
    if check_plan:
        fields["check_plan"] = True
    return await assistant_tasks.run_now(
        session, principal, organisation.slug, row.slug, task, fields=fields, conversation_id=record.id
    )


def _status(item: WorkItem, terminal: bool) -> str:
    if item.closed_at is not None or terminal:
        return "ended"
    if item.paused:
        return "paused"
    return "running"


async def _counts(session: AsyncSession, item_ids: list[str]) -> dict[str, dict[str, int]]:
    """The counts of every job, in one query (no query per job)."""
    counts = {i: {"steps": 0, "sources_read": 0, "searches": 0} for i in item_ids}
    if not item_ids:
        return counts
    # The cap is per job: a window numbers each job's lines newest first and keeps the first EVENTS_CAP of
    # each, so one job with a long journal cannot starve the count of another (S63-110).
    ranked = (
        select(
            Run.work_item_id.label("item_id"),
            RunEvent.payload.label("payload"),
            func.row_number()
            .over(partition_by=Run.work_item_id, order_by=(RunEvent.ts.desc(), RunEvent.id.desc()))
            .label("n"),
        )
        .join(Run, Run.id == RunEvent.run_id)
        .where(Run.work_item_id.in_(item_ids))
        .subquery()
    )
    rows = await session.execute(select(ranked.c.item_id, ranked.c.payload).where(ranked.c.n <= EVENTS_CAP))
    for item_id, payload in rows:
        tool = payload.get("tool") if isinstance(payload, dict) else None
        mine = counts[item_id]
        mine["steps"] += 1
        mine["sources_read"] += tool in SOURCE_TOOLS
        mine["searches"] += tool in SEARCH_TOOLS
    return counts


async def jobs_of(session: AsyncSession, principal: Principal, record: AgentSessionRecord) -> list[Job]:
    """The discussion's jobs, newest first: the work items of the person's own personal spaces whose task
    names this discussion. The query names the owner as well as the row-level security does."""
    items = (
        (
            await session.execute(
                select(WorkItem)
                .join(Project, Project.id == WorkItem.project_id)
                .where(
                    Project.kind == PERSONAL,
                    Project.owner_user_id == principal.user_id,
                    WorkItem.documents["task"]["conversation_id"].as_string() == record.id,
                )
                .order_by(WorkItem.created_at.desc())
                .limit(JOBS_CAP)
            )
        )
        .scalars()
        .all()
    )
    counts = await _counts(session, [i.id for i in items])
    workflows = await work_item_workflows(session, items)  # one batch, not one call per job
    now = utcnow()
    found: list[Job] = []
    for item in items:
        task = (item.documents or {}).get("task")
        if not isinstance(task, dict):
            continue
        workflow = workflow_model(workflows[item.id])
        declared = workflow.states.get(item.state)
        step = (declared.display if declared is not None and declared.display else None) or item.state
        status = _status(item, is_terminal(workflow, item))
        ended = item.closed_at
        started = item.created_at
        end = ended or now
        found.append(
            Job(
                id=item.id,
                key=item.tracker_key,
                task=str(task.get("task") or ""),
                state=item.state,
                status=status,
                step=step,
                counts=counts[item.id],
                started_at=started,
                ended_at=ended,
                elapsed_seconds=max(0, int((_aware(end) - _aware(started)).total_seconds())),
                budget_usd=item.budget_usd,
            )
        )
    return found


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
