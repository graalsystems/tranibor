"""An agent asks for a capability it lacks; a person's answer is a grant for that run (S91-18, ADR 0256)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import tranibor_contracts
from httpx import AsyncClient
from sqlalchemy import select


async def _run(
    project: dict[str, Any], key: str = "northwind/billing-api#1"
) -> tuple[str, str, dict[str, str]]:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token
    from tranibor_contracts import StageInput

    example = Path(tranibor_contracts.schemas_dir()) / "examples" / "stage-input.example.json"
    stage_input = StageInput.model_validate(json.loads(example.read_text()))
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key=key, title="T", state="ready")
        session.add(item)
        await session.flush()
        run = Run(
            id=stage_input.run_id,
            work_item_id=item.id,
            project_id=project["id"],
            stage_role="implement",
            transition_id="t-implement",
            status="running",
            stage_input=stage_input.model_dump(mode="json", by_alias=True),
            allowed_paths=["src/orders/**"],
        )
        session.add(run)
        run_id, item_id = run.id, item.id
    token = mint_run_token(run_id, project_slug="billing-api", work_item_key=key, ttl_minutes=30)
    return run_id, item_id, {"Authorization": f"Bearer {token}"}


def _ask(kind: str, name: str, **more: Any) -> dict[str, Any]:
    return {"kind": kind, "name": name, "reason": "the task needs it", **more}


async def test_a_request_goes_to_a_person_and_an_approval_grants_the_run(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import HumanRequest, RunCapabilityGrant
    from tranibor_api.db.session import session_scope

    run_id, item_id, headers = await _run(project)
    url = f"/api/v1/internal/runs/{run_id}/capability"
    pending = await client.post(url, headers=headers, json=_ask("host", "api.example.com"))
    assert pending.status_code == 200 and pending.json()["decision"] == "pending", pending.text
    request_id = pending.json()["request_id"]
    # Asked twice, it is the same request.
    again = await client.post(url, headers=headers, json=_ask("host", "api.example.com"))
    assert again.json()["decision"] == "pending" and again.json()["request_id"] == request_id

    async with session_scope() as session:
        row = await session.get(HumanRequest, request_id)
        assert row is not None and row.kind == "capability" and row.due_at is not None
        assert row.payload["run_id"] == run_id and row.payload["name"] == "api.example.com"

    decided = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve", "request_id": request_id}
    )
    assert decided.status_code == 202, decided.text
    async with session_scope() as session:
        grants = (await session.execute(select(RunCapabilityGrant))).scalars().all()
        assert [(g.run_id, g.kind, g.name, g.request_id) for g in grants] == [
            (run_id, "host", "api.example.com", request_id)
        ]
    granted = await client.post(url, headers=headers, json=_ask("host", "api.example.com"))
    assert granted.json()["decision"] == "granted" and granted.json()["expires"] == "run"


async def test_a_refused_capability_is_not_asked_again(client: AsyncClient, project: dict[str, Any]) -> None:
    run_id, item_id, headers = await _run(project)
    url = f"/api/v1/internal/runs/{run_id}/capability"
    request_id = (await client.post(url, headers=headers, json=_ask("tool", "github/create_issue"))).json()[
        "request_id"
    ]
    refusal = await client.post(
        f"/api/v1/work-items/{item_id}/decisions", json={"kind": "reject", "request_id": request_id}
    )
    assert refusal.status_code == 202, refusal.text
    again = (await client.post(url, headers=headers, json=_ask("tool", "github/create_issue"))).json()
    assert again["decision"] == "refused" and "do not ask again" in again["reason"]


async def test_a_run_has_a_bounded_number_of_requests(client: AsyncClient, project: dict[str, Any]) -> None:
    run_id, _, headers = await _run(project)
    url = f"/api/v1/internal/runs/{run_id}/capability"
    answers = [
        (await client.post(url, headers=headers, json=_ask("host", f"h{n}.example.com"))).json()
        for n in range(4)
    ]
    assert [a["decision"] for a in answers] == ["pending", "pending", "pending", "refused"]
    assert "wait for a person" in answers[3]["reason"]


async def test_a_deny_refuses_without_asking_anyone(client: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import AuditLog, HumanRequest
    from tranibor_api.db.session import session_scope

    document = """apiVersion: tranibor/v1
kind: Policy
metadata: { name: denies, version: 1 }
permissions:
  deny: ["egress(*.evil.example)", "mcp:github/delete_*"]
"""
    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": document})
    assert saved.status_code == 200, saved.text

    run_id, _, headers = await _run(project)
    url = f"/api/v1/internal/runs/{run_id}/capability"
    host = await client.post(url, headers=headers, json=_ask("host", "cdn.evil.example"))
    tool = await client.post(url, headers=headers, json=_ask("tool", "github/delete_repo"))
    assert host.json()["decision"] == tool.json()["decision"] == "refused"
    assert "deny" in host.json()["reason"]
    async with session_scope() as session:
        assert (await session.execute(select(HumanRequest))).first() is None
        events = (await session.execute(select(AuditLog.action))).scalars().all()
        assert events.count("capability.refused") == 2


async def test_a_path_is_a_scope_change(client: AsyncClient, project: dict[str, Any]) -> None:
    run_id, _, headers = await _run(project)
    url = f"/api/v1/internal/runs/{run_id}/capability"
    inside = await client.post(url, headers=headers, json=_ask("scope", "src/orders/a.py"))
    assert inside.json()["decision"] == "granted"
    outside = await client.post(url, headers=headers, json=_ask("scope", "db/migrations/001.sql"))
    assert outside.json()["decision"] in {"pending", "granted"}
    forbidden = await client.post(url, headers=headers, json=_ask("scope", ".github/workflows/x.yml"))
    assert forbidden.json()["decision"] == "refused"


async def test_a_malformed_request_is_refused_at_the_door(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    run_id, _, headers = await _run(project)
    url = f"/api/v1/internal/runs/{run_id}/capability"
    for bad in (
        _ask("operation", "not-a-connector"),
        _ask("host", "api.example.com", arguments={"a": 1}),
        {"kind": "tool", "name": "x"},
    ):
        assert (await client.post(url, headers=headers, json=bad)).status_code == 422
