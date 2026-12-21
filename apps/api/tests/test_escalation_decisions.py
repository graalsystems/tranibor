"""A parked work item holds two open requests; the abandon step is never the default (FON-319, FON-346).

On prod, 2026-11-18: a budget escalation parked FON-319 in `needs_human`, which opened the
escalation's request and, a moment later, the abandon step's (`needs_human -> abandoned`, by a
person). The board showed, and a decision without `request_id` decided, the NEWEST request: the
"Approve" a person gave the budget message abandoned the work item.

On prod, 2026-12-14: the triage agent of FON-346 asked a question. The console showed the abandon step
instead; the person typed the answer as the reason for sending it back, and the same card came back.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from httpx import AsyncClient

WORKFLOW = """
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: escalating
  version: 1
initial: implementing
actors:
  dev: {type: agent, role: implementer}
  maintainers: {type: human, group: maintainers}
states:
  implementing: {display: Implementing}
  needs_human: {display: Needs a person}
  done: {display: Done, terminal: true}
  abandoned: {display: Abandoned, terminal: true}
transitions:
  - id: t-implement
    from: implementing
    to: done
    by: dev
  - id: t-abandon
    from: needs_human
    to: abandoned
    by: maintainers
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
  needs_human:
    on_answer: resume
    on_abandon: abandoned
"""


async def _parked(
    client: AsyncClient, project: dict[str, Any], *, spent_usd: float = 0.0, question: str | None = None
) -> tuple[str, str]:
    """A work item parked by a budget escalation, or by its agent's `question`: that request, then the
    abandon step's, both open."""
    from tranibor_api.db.models import CostLedger, HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    pid = project["id"]
    saved = await client.put(f"/api/v1/projects/{pid}/workflows/escalating", json={"yaml": WORKFLOW})
    assert saved.status_code == 200, saved.text
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "Make the service reachable", "workflow": "escalating"},
    )
    assert created.status_code == 201, created.text
    item_id = str(created.json()["id"])
    now = utcnow()
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.state = "needs_human"
        escalation = HumanRequest(
            work_item_id=item_id,
            project_id=pid,
            transition_id="t-implement",
            kind="question" if question else "approval",
            payload={"question": question}
            if question
            else {"summary": "the gateway refused the run's key (work item budget exceeded)"},
            requested_at=now,
        )
        session.add(escalation)
        session.add(
            HumanRequest(
                work_item_id=item_id,
                project_id=pid,
                transition_id="t-abandon",
                kind="approval",
                payload={"summary": "Approval needed to move to `abandoned`"},
                requested_at=now + timedelta(seconds=2),
            )
        )
        if spent_usd:
            session.add(
                CostLedger(project_id=pid, work_item_id=item_id, kind="model", cost_usd=spent_usd, ts=now)
            )
        await session.flush()
        return item_id, str(escalation.id)


def _signals() -> list[tuple[str, Any]]:
    from tranibor_api.temporal import FakeTemporal, get_temporal

    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    return [(name, payload) for _, name, payload in fake.signals]


async def _open(item_id: str) -> list[str]:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(HumanRequest.transition_id).where(
                HumanRequest.work_item_id == item_id, HumanRequest.decided_at.is_(None)
            )
        )
        return sorted(str(t) for t in rows.scalars())


async def test_the_board_shows_the_escalation_not_the_abandon_step(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, escalation = await _parked(client, project)

    shown = await client.get(f"/api/v1/work-items/{item_id}")

    assert shown.status_code == 200, shown.text
    assert shown.json()["pending_request"]["id"] == escalation


async def test_approving_without_a_request_id_replays_the_stage_and_never_abandons(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, _ = await _parked(client, project)

    approved = await client.post(f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve"})

    assert approved.status_code == 202, approved.text
    sent = _signals()
    assert [name for name, _ in sent] == ["control"], "no decision reached the abandon step"
    assert sent[0][1]["action"] == "rerun_stage"
    # The abandon step stays open until the interpreter resumes and closes it as superseded.
    assert await _open(item_id) == ["t-abandon"]


async def test_approving_the_escalation_by_its_id_replays_the_stage(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, escalation = await _parked(client, project)

    approved = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": escalation}
    )

    assert approved.status_code == 202, approved.text
    assert approved.json()["decision"]["approved"] is True
    assert [p["action"] for name, p in _signals() if name == "control"] == ["rerun_stage"]


async def test_a_spent_budget_refuses_the_approval_and_says_what_to_raise(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, _ = await _parked(client, project, spent_usd=500.0)

    refused = await client.post(f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve"})

    assert refused.status_code == 409, refused.text
    assert "budget is spent" in refused.json()["detail"]
    assert _signals() == [], "a replay refused its key at once would only park it again"
    assert await _open(item_id) == ["t-abandon", "t-implement"]


async def test_the_abandon_step_is_still_decided_when_named(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    item_id, _ = await _parked(client, project)
    async with session_scope() as session:
        abandon = (
            await session.execute(
                select(HumanRequest.id).where(
                    HumanRequest.work_item_id == item_id, HumanRequest.transition_id == "t-abandon"
                )
            )
        ).scalar_one()

    approved = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": str(abandon)}
    )

    assert approved.status_code == 202, approved.text
    sent = _signals()
    assert [name for name, _ in sent] == ["human_decision"]
    assert sent[0][1]["request_id"] == str(abandon)


async def test_a_request_of_another_work_item_is_not_found(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    first, escalation = await _parked(client, project)
    other = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Other", "workflow": "escalating"}
    )
    assert other.status_code == 201, other.text

    refused = await client.post(
        f"/api/v1/work-items/{other.json()['id']}/decisions",
        json={"kind": "approve", "request_id": escalation},
    )

    assert refused.status_code == 409, refused.text
    assert await _open(first) == ["t-abandon", "t-implement"]


QUESTION = "Which endpoint exactly is meant?"


async def test_the_agents_question_is_shown_not_the_abandon_step(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, question = await _parked(client, project, question=QUESTION)

    shown = await client.get(f"/api/v1/work-items/{item_id}")
    listed = await client.get(f"/api/v1/projects/{project['id']}/work-items")

    assert shown.json()["pending_request"]["id"] == question
    assert shown.json()["pending_request"]["kind"] == "question"
    assert [i["pending_request"]["id"] for i in listed.json()["items"] if i["id"] == item_id] == [question]


async def test_a_reason_given_by_sending_a_question_back_is_its_answer(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, question = await _parked(client, project, question=QUESTION)

    sent_back = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "reject", "reason": "/api/access"}
    )

    assert sent_back.status_code == 202, sent_back.text
    ((name, payload),) = _signals()
    assert name == "human_decision"
    assert (payload["request_id"], payload["kind"], payload["answer"]) == (
        question,
        "question",
        "/api/access",
    )


async def test_a_question_is_neither_approved_nor_sent_back_without_a_word(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, _ = await _parked(client, project, question=QUESTION)

    for kind in ("approve", "reject"):
        refused = await client.post(f"/api/v1/work-items/{item_id}/decisions", json={"kind": kind})
        assert refused.status_code == 422, refused.text

    assert _signals() == []
    assert await _open(item_id) == ["t-abandon", "t-implement"]


async def test_the_reason_for_sending_an_escalation_back_reaches_the_stage_that_replays(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, escalation = await _parked(client, project)

    sent_back = await client.post(
        f"/api/v1/work-items/{item_id}/decisions",
        json={"kind": "reject", "request_id": escalation, "reason": "Use the smaller model"},
    )

    assert sent_back.status_code == 202, sent_back.text
    assert sent_back.json()["decision"]["approved"] is False
    ((name, payload),) = _signals()
    assert name == "human_decision"
    assert (payload["kind"], payload["answer"]) == ("question", "Use the smaller model")


async def test_replaying_the_stage_closes_the_question_it_makes_moot(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, _ = await _parked(client, project, question=QUESTION)

    replayed = await client.post(f"/api/v1/work-items/{item_id}/actions", json={"action": "rerun_stage"})

    assert replayed.status_code == 202, replayed.text
    assert await _open(item_id) == ["t-abandon"]


async def test_once_one_request_is_decided_the_other_is_refused_until_the_work_item_moves(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """On prod, 2026-12-18: COMPUTE-OFFLOAD-1's question was answered, and its abandon approved six seconds
    later. The answer replayed the step, the interpreter closed the abandon as superseded, and the approval
    the API had accepted moved nothing: a job nobody wanted ran, and nobody was told. The second decision is
    refused while the work item acts on the first, and says why."""
    item_id, question = await _parked(client, project, question="Which identity may the job run as?")
    await _opened_an_hour_ago(item_id)
    answered = await client.post(
        f"/api/v1/work-items/{item_id}/decisions",
        json={"kind": "answer", "answer": "drop it", "request_id": question},
    )
    assert answered.status_code == 202, answered.text
    abandon = await _request_of(item_id, "t-abandon")

    late = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": abandon}
    )

    assert late.status_code == 409, late.text
    assert "already decided another request" in late.text
    assert await _open(item_id) == ["t-abandon"], "the interpreter closes it, as moot"


async def test_an_abandon_decided_first_refuses_the_answer_that_follows(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The other order: the abandon is on its way, an answer would replay a step of an ending work item."""
    item_id, question = await _parked(client, project, question="Which identity may the job run as?")
    await _opened_an_hour_ago(item_id)
    abandon = await _request_of(item_id, "t-abandon")
    abandoned = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": abandon}
    )
    assert abandoned.status_code == 202, abandoned.text

    late = await client.post(
        f"/api/v1/work-items/{item_id}/decisions",
        json={"kind": "answer", "answer": "use the agent's own", "request_id": question},
    )

    assert late.status_code == 409, late.text
    assert await _open(item_id) == ["t-implement"]


async def test_a_request_opened_after_the_last_decision_is_decided(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """A decision of an earlier parking does not hold a later one: only what was decided since the request
    was opened refuses it."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    item_id, question = await _parked(client, project, question="Which identity may the job run as?")
    abandon = await _request_of(item_id, "t-abandon")
    async with session_scope() as session:
        earlier = await session.get(HumanRequest, question)
        later = await session.get(HumanRequest, abandon)
        assert earlier is not None and later is not None
        earlier.decided_at = utcnow() - timedelta(hours=1)
        earlier.decided_by = "someone@example.com"
        later.requested_at = utcnow()

    decided = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": abandon}
    )

    assert decided.status_code == 202, decided.text


async def test_a_scope_change_its_stage_left_open_does_not_hold_the_parked_work_item(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """On prod, 2026-12-20: LEARNING-173's implement stage asked for a scope change, then parked the work item
    with its approval and the abandon step. The scope change, approved forty minutes later, moved nothing: the
    interpreter acts only on what the parking asked. Every decision of the work item was refused from then
    on as "already decided another request", for eight hours, until the stage was replayed by hand."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    item_id, question = await _parked(client, project, question="Which identity may the job run as?")
    await _opened_an_hour_ago(item_id)
    async with session_scope() as session:
        session.add(
            HumanRequest(
                work_item_id=item_id,
                project_id=project["id"],
                transition_id="t-implement",
                kind="scope_change",
                payload={"paths": ["tests/test_security.py"]},
                requested_at=utcnow() - timedelta(hours=2),
                decided_at=utcnow(),
                decided_by="someone@example.com",
                decision={"approved": True},
            )
        )

    answered = await client.post(
        f"/api/v1/work-items/{item_id}/decisions",
        json={"kind": "answer", "answer": "the agent's own", "request_id": question},
    )

    assert answered.status_code == 202, answered.text


async def _request_of(item_id: str, transition_id: str) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        found = await session.execute(
            select(HumanRequest.id).where(
                HumanRequest.work_item_id == item_id, HumanRequest.transition_id == transition_id
            )
        )
        return str(found.scalar_one())


async def _opened_an_hour_ago(item_id: str) -> None:
    """Both requests opened in the past, as on prod (the abandon is opened a moment after the question)."""
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(select(HumanRequest).where(HumanRequest.work_item_id == item_id))
        for row in rows.scalars():
            row.requested_at = row.requested_at - timedelta(hours=1)
