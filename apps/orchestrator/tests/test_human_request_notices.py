"""The person a step is addressed to is told in person (S89-68, ADR 0246 §1, §2).

`create_human_request` writes one row of the personal outbox beside the request, for the person the workflow's
human actor names, and for nobody else (not the group, not another member). Nothing is sent from the activity:
the API's loop delivers after the commit, so no channel's answer reaches the act. A marked work item's line is
`WITHHELD`, and the question never enters the notice.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

QUESTION = "CANARY-the-question-must-not-travel"
LEA = "lea@northwind.example"
BOB = "bob@northwind.example"


def _workflow(actor: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {"name": "review", "version": 1},
        "initial": "review",
        "actors": {"approver": {"type": "human", **actor}, "platform": {"type": "system"}},
        "states": {
            "review": {"display": "To review", "kind": "wait"},
            "done": {"display": "Done", "terminal": True},
        },
        "transitions": [{"id": "t-1", "from": "review", "to": "done", "by": "approver"}],
    }


async def _scene(setup: Fixture, actor: dict[str, Any], *, marked: bool = False) -> dict[str, str]:
    """Lea and Bob are members; the work item is in a workflow whose human actor is `actor`."""
    from tranibor_api.db.models import Membership, Organization, User, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import Workflow

    async with session_scope() as session:
        org = (await session.execute(select(Organization))).scalar_one()
        ids = {}
        for email in (LEA, BOB):
            user = User(email=email, display_name=email)
            session.add(user)
            await session.flush()
            session.add(Membership(org_id=org.id, user_id=user.id, role="member"))
            ids[email] = user.id
        model = Workflow.model_validate(_workflow(actor))
        row = WorkflowDef(
            project_id=setup.project_id,
            name="review",
            version=1,
            source="platform",
            yaml="",
            json_doc=model.model_dump(mode="json", by_alias=True, exclude_none=True),
            checksum="sha256:review-notices",
            is_active=True,
        )
        session.add(row)
        await session.flush()
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id, item.state = row.id, "review"
        if marked:
            item.restricted_knowledge = ["secret-base"]
    return ids


async def _ask(setup: Fixture) -> dict[str, Any]:
    from tranibor_orchestrator.activities.tracker import create_human_request

    return await create_human_request(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-1",
            "kind": "approval",
            "payload": {"question": QUESTION},
        }
    )


async def _notices() -> list[Any]:
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(PersonalNotice))).scalars())


async def test_the_addressed_person_is_told_in_person(setup: Fixture) -> None:
    ids = await _scene(setup, {"user": LEA})
    created = await _ask(setup)
    rows = await _notices()
    assert [(r.user_id, r.kind, r.reference) for r in rows] == [
        (ids[LEA], "human_step", created["request_id"])
    ]
    assert rows[0].payload["url"].endswith(f"/p/billing-api/items/{setup.work_item_id}")


async def test_a_step_addressed_to_a_group_alone_tells_no_one_in_person(setup: Fixture) -> None:
    await _scene(setup, {"group": "reviewers"})
    await _ask(setup)
    assert await _notices() == []


async def test_a_person_who_is_not_a_member_is_told_nothing(setup: Fixture) -> None:
    await _scene(setup, {"user": "stranger@elsewhere.example"})
    created = await _ask(setup)
    assert created["reused"] is False
    assert await _notices() == []


async def test_a_retried_activity_queues_one_notice(setup: Fixture) -> None:
    await _scene(setup, {"user": LEA})
    first = await _ask(setup)
    second = await _ask(setup)
    assert second["reused"] is True and second["request_id"] == first["request_id"]
    assert len(await _notices()) == 1


async def test_a_failing_outbox_still_creates_the_request(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("the outbox is down")

    await _scene(setup, {"user": LEA})
    monkeypatch.setattr(personal_notices, "payload_of", broken)
    created = await _ask(setup)
    assert created["reused"] is False
    async with session_scope() as session:
        assert await session.get(HumanRequest, created["request_id"]) is not None
    assert await _notices() == []


async def test_no_channel_is_called_inside_the_activity(setup: Fixture) -> None:
    from tranibor_api.services import personal_notices

    calls: list[str] = []

    class Spy:
        async def send(self, session: Any, who: Any, payload: Any) -> str:
            calls.append("sent")
            return "sent"

    personal_notices.set_channels({"slack": Spy(), "email": Spy(), "web_push": Spy()})
    try:
        await _scene(setup, {"user": LEA})
        await _ask(setup)
    finally:
        personal_notices.set_channels(None)
    assert calls == []
    assert len(await _notices()) == 1


@pytest.mark.parametrize("marked", [True, False])
async def test_a_marked_item_is_withheld_and_the_question_never_travels(setup: Fixture, marked: bool) -> None:
    from tranibor_api.knowledge.marked import WITHHELD

    await _scene(setup, {"user": LEA}, marked=marked)
    await _ask(setup)
    (row,) = await _notices()
    assert (row.payload["line"] == WITHHELD) is marked
    assert QUESTION not in str(row.payload)


async def test_the_reminder_tells_the_same_person_once(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.tracker import notify

    ids = await _scene(setup, {"user": LEA})
    created = await _ask(setup)
    message = {"title": "Reminder", "body": "waiting", "severity": "warning"}
    for _ in range(2):
        await notify(
            {"project_id": setup.project_id, "request_id": created["request_id"], "message": message}
        )
    rows = sorted(await _notices(), key=lambda r: r.kind)
    assert [(r.user_id, r.kind, r.reference) for r in rows] == [
        (ids[LEA], "human_step", created["request_id"]),
        (ids[LEA], "human_step_reminder", created["request_id"]),
    ]
