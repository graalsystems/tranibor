"""A request for one exact host outlives its run and is never read as a person's refusal (TRANIBOR-48)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import tranibor_contracts
from httpx import AsyncClient
from sqlalchemy import select

KEY = "northwind/billing-api#1"


async def _runs(project: dict[str, Any], count: int = 1) -> tuple[str, list[tuple[str, dict[str, str]]]]:
    """A work item and `count` runs of it, each with its token (the first one open)."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token
    from tranibor_contracts import StageInput

    example = Path(tranibor_contracts.schemas_dir()) / "examples" / "stage-input.example.json"
    base = StageInput.model_validate(json.loads(example.read_text()))
    made: list[tuple[str, dict[str, str]]] = []
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key=KEY, title="T", state="ready")
        session.add(item)
        await session.flush()
        item_id = item.id
        for n in range(count):
            run_id = base.run_id if n == 0 else str(uuid4())
            stage_input = base.model_copy(update={"run_id": run_id})
            session.add(
                Run(
                    id=run_id,
                    work_item_id=item_id,
                    project_id=project["id"],
                    stage_role="implement",
                    transition_id="t-implement",
                    status="running",
                    stage_input=stage_input.model_dump(mode="json", by_alias=True),
                    allowed_paths=["src/orders/**"],
                )
            )
            token = mint_run_token(run_id, project_slug="billing-api", work_item_key=KEY, ttl_minutes=30)
            made.append((run_id, {"Authorization": f"Bearer {token}"}))
    return item_id, made


def _ask(kind: str, name: str) -> dict[str, Any]:
    return {"kind": kind, "name": name, "reason": "the task needs it"}


async def _end(run_id: str) -> None:
    from tranibor_api.db.models import Project, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.pending_requests import end_run_requests

    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        project = await session.get(Project, run.project_id)
        assert project is not None
        run.status = "succeeded"
        await end_run_requests(session, run, project)


async def _rows() -> list[Any]:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(HumanRequest).order_by(HumanRequest.requested_at))).scalars()
        return list(rows)


async def _audit(action: str) -> int:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return len((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars().all())


def _url(run_id: str) -> str:
    return f"/api/v1/internal/runs/{run_id}/capability"


async def test_an_exact_host_request_stays_open_when_its_run_ends(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    _, [(run_id, headers)] = await _runs(project)
    asked = await client.post(_url(run_id), headers=headers, json=_ask("host", "temporal.download"))
    assert asked.json()["decision"] == "pending"
    await _end(run_id)
    [row] = await _rows()
    assert row.decided_at is None and row.decision is None
    assert await _audit("capability.expired") == 0


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("tool", "github/create_issue"),
        ("host", "*.example.com"),
        ("host", "203.0.113.7"),
    ],
)
async def test_every_other_request_is_still_closed_when_its_run_ends(
    client: AsyncClient, project: dict[str, Any], kind: str, name: str
) -> None:
    _, [(run_id, headers)] = await _runs(project)
    asked = await client.post(_url(run_id), headers=headers, json=_ask(kind, name))
    assert asked.json()["decision"] == "pending", asked.text
    await _end(run_id)
    [row] = await _rows()
    assert row.decided_at is not None and row.decision["superseded"]
    assert await _audit("capability.expired") == 1


@pytest.mark.parametrize(
    "name", ["*.example.com", "203.0.113.7", "example.com:443", "example.com/p", "Mixed.Com"]
)
def test_only_a_plain_dns_name_is_an_exact_host(name: str) -> None:
    from tranibor_api.services.capabilities import is_exact_host

    assert not is_exact_host(name)
    assert is_exact_host("temporal.download") and is_exact_host("api-1.example.com")


async def test_a_host_request_stays_open_when_the_work_item_parks(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import work_item_workflow, workflow_model
    from tranibor_api.services.pending_requests import supersede_at_parking
    from tranibor_core import WorkflowEngine

    item_id, [(run_id, headers)] = await _runs(project)
    await client.post(_url(run_id), headers=headers, json=_ask("host", "temporal.download"))
    await client.post(_url(run_id), headers=headers, json=_ask("tool", "github/create_issue"))
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        run.status = "succeeded"
        item = await session.get(WorkItem, item_id)
        assert item is not None
        workflow = workflow_model(await work_item_workflow(session, item))
        question = WorkflowEngine(workflow).question_state()
        assert question is not None
        item.state = question
        await supersede_at_parking(session, item, workflow)
    by_name = {row.payload["name"]: row for row in await _rows()}
    assert by_name["temporal.download"].decided_at is None
    assert by_name["github/create_issue"].decided_at is not None


async def test_the_end_of_the_work_item_closes_the_host_request_without_refusing(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.tracker import _close_open_requests

    item_id, [(run_id, headers)] = await _runs(project)
    await client.post(_url(run_id), headers=headers, json=_ask("host", "temporal.download"))
    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        await _close_open_requests(session, item)
    [row] = await _rows()
    assert row.decided_at is not None and row.decided_by == "the platform"
    assert row.decision["approved"] is False and row.decision.get("superseded")


async def test_a_later_run_of_the_work_item_finds_the_open_request(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    _, [(first, h1), (second, h2)] = await _runs(project, 2)
    one = (await client.post(_url(first), headers=h1, json=_ask("host", "temporal.download"))).json()
    await _end(first)
    two = (await client.post(_url(second), headers=h2, json=_ask("host", "temporal.download"))).json()
    assert two["decision"] == "pending" and two["request_id"] == one["request_id"]
    assert len(await _rows()) == 1
    assert await _audit("capability.requested") == 1


async def test_an_expired_request_is_never_told_as_a_refusal(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    _, [(first, h1), (second, h2)] = await _runs(project, 2)
    await client.post(_url(first), headers=h1, json=_ask("tool", "github/create_issue"))
    await _end(first)
    again = (await client.post(_url(second), headers=h2, json=_ask("tool", "github/create_issue"))).json()
    assert again["decision"] == "pending", again


@pytest.mark.parametrize("closer", ["system:run-ended", "the platform"])
async def test_a_legacy_expired_row_is_not_a_refusal(
    client: AsyncClient, project: dict[str, Any], closer: str
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    _, [(run_id, headers)] = await _runs(project)
    asked = (await client.post(_url(run_id), headers=headers, json=_ask("tool", "github/x"))).json()
    async with session_scope() as session:
        row = await session.get(HumanRequest, asked["request_id"])
        assert row is not None
        row.decided_at, row.decided_by = utcnow(), closer
        row.decision = {"approved": False, "reason": "the run ended before a person answered"}
    again = (await client.post(_url(run_id), headers=headers, json=_ask("tool", "github/x"))).json()
    assert again["decision"] == "pending" and again["request_id"] != asked["request_id"]


async def test_a_host_a_person_refused_stays_refused_for_the_later_runs(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item_id, [(first, h1), (second, h2)] = await _runs(project, 2)
    asked = (await client.post(_url(first), headers=h1, json=_ask("host", "temporal.download"))).json()
    await _end(first)
    refused = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "reject", "request_id": asked["request_id"]}
    )
    assert refused.status_code == 202, refused.text
    later = (await client.post(_url(second), headers=h2, json=_ask("host", "temporal.download"))).json()
    assert later["decision"] == "refused" and "do not ask again" in later["reason"]


async def test_open_host_requests_are_bounded_per_work_item(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    _, runs = await _runs(project, 4)
    answers = []
    for n, (run_id, headers) in enumerate(runs):
        answers.append(
            (await client.post(_url(run_id), headers=headers, json=_ask("host", f"h{n}.example.com"))).json()
        )
        await _end(run_id)
    assert [a["decision"] for a in answers] == ["pending", "pending", "pending", "refused"]
    assert "wait for a person" in answers[3]["reason"]
