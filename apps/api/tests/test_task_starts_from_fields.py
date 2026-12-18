"""A task's form starts from the work item's fields of the same name (S96-07, ADR 0308 §7).

Seen on 2026-12-17: the first four tasks of a real project were closed with the proofs "ok" and "in git",
while the executor had written the real proof on the work item; the form read none of it. The request the API
serves now carries, for an open task, the fields its form fills (`payload.defaults`), read when it is served.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .kits.work_item_migration import make_work_item

FORM = {
    "type": "object",
    "properties": {"proof": {"type": "string"}, "note": {"type": "string"}, "reviewer": {"type": "string"}},
}


async def _task(project: dict[str, Any], item: dict[str, Any], fields: dict[str, Any]) -> str:
    """An open task on the work item, whose form fills `proof`, `note` and `reviewer`."""
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.fields = fields
        request = HumanRequest(
            project_id=project["id"],
            work_item_id=item["id"],
            kind="task",
            transition_id="t-check",
            payload={"summary": "Check the lesson", "form": FORM},
            requested_at=utcnow(),
        )
        session.add(request)
        await session.flush()
        return str(request.id)


async def _served(client: AsyncClient, item: dict[str, Any]) -> dict[str, Any]:
    read = await client.get(f"/api/v1/work-items/{item['id']}")
    assert read.status_code == 200, read.text
    return dict(read.json()["pending_request"])


async def test_an_open_task_carries_the_fields_its_form_fills(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await make_work_item(client, project)
    await _task(
        project,
        item,
        {"proof": "https://git.example/lessons/12", "note": None, "repository": "lessons", "title_hint": "x"},
    )

    served = await _served(client, item)
    assert served["payload"]["defaults"] == {"proof": "https://git.example/lessons/12"}, (
        "only a property of the form, and only a field with a value"
    )
    assert served["payload"]["form"] == FORM, "the rest of the payload is as stored"

    # Read when served: a field the executor writes after the task was asked is in it too.
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.fields = {**row.fields, "reviewer": "camille@northwind.dev"}
    assert (await _served(client, item))["payload"]["defaults"] == {
        "proof": "https://git.example/lessons/12",
        "reviewer": "camille@northwind.dev",
    }


async def test_nothing_is_added_when_no_field_matches(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await make_work_item(client, project)
    await _task(project, item, {"repository": "lessons"})
    assert "defaults" not in (await _served(client, item))["payload"]


def test_only_an_open_task_starts_from_the_fields() -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.services.tickets import task_defaults
    from tranibor_core import utcnow

    fields = {"proof": "in git"}
    task = HumanRequest(kind="task", payload={"form": FORM})
    assert task_defaults(task, fields) == {"proof": "in git"}
    assert task_defaults(HumanRequest(kind="approval", payload={"form": FORM}), fields) == {}
    assert task_defaults(HumanRequest(kind="task", payload={"form": FORM}, decided_at=utcnow()), fields) == {}
    assert task_defaults(HumanRequest(kind="task", payload={}), fields) == {}
    assert task_defaults(task, None) == {}
