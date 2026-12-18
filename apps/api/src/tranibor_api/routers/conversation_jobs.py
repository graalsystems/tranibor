# SPDX-License-Identifier: Apache-2.0
"""The background jobs of a discussion (S63-77, ADR 0239): `POST|GET /me/conversations/{id}/jobs`.

A discussion is its opener's alone (`mine`: anyone else is answered 404). `POST` is the Research switch and
needs the person's session, never an API token; it answers 201 with the job. `GET` lists the discussion's
jobs, with no model call. Stop is the work item's own action, `POST /work-items/{id}/actions` `{stop}`: this
module has no second path. See `services.conversation_jobs`.
"""

from __future__ import annotations

from fastapi import APIRouter, status

from ..deps import Db, Me
from ..schemas.agent_sessions import (
    ConversationJob,
    ConversationJobCounts,
    ConversationJobCreate,
    ConversationJobList,
)
from ..services import conversation_jobs as jobs
from ..services.my_conversations import mine

router = APIRouter(tags=["agents"])


def _dto(job: jobs.Job) -> ConversationJob:
    return ConversationJob(
        id=job.id,
        key=job.key,
        task=job.task,
        state=job.state,
        status=job.status,
        step=job.step,
        counts=ConversationJobCounts(**job.counts),
        started_at=job.started_at,
        ended_at=job.ended_at,
        elapsed_seconds=job.elapsed_seconds,
        budget_usd=job.budget_usd,
    )


@router.post(
    "/me/conversations/{conversation_id}/jobs",
    response_model=ConversationJob,
    status_code=status.HTTP_201_CREATED,
    operation_id="startMyConversationJob",
)
async def start_conversation_job(
    conversation_id: str, body: ConversationJobCreate, session: Db, principal: Me
) -> ConversationJob:
    """The Research switch: starts the research task with the question, the focus card and the discussion's
    files; or a make, with its script and the discussion's files (S97-08). The person's session is required
    (an API token is refused, 403 `decision_requires_session`)."""
    record = await mine(session, principal, conversation_id)
    item, _space = await jobs.start(
        session,
        principal,
        record,
        body.question,
        check_plan=body.check_plan,
        task=body.task,
        script=body.script,
        parameters=body.parameters,
        params=body.params,
    )
    found = [j for j in await jobs.jobs_of(session, principal, record) if j.id == item.id]
    return _dto(found[0])


@router.get(
    "/me/conversations/{conversation_id}/jobs",
    response_model=ConversationJobList,
    operation_id="listMyConversationJobs",
)
async def list_conversation_jobs(conversation_id: str, session: Db, principal: Me) -> ConversationJobList:
    record = await mine(session, principal, conversation_id)
    return ConversationJobList(items=[_dto(j) for j in await jobs.jobs_of(session, principal, record)])
