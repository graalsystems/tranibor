"""What an agent asked for, and *Add it to the agent* (S91-24, ADR 0256 §5, §7)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import tranibor_contracts
from httpx import AsyncClient
from tranibor_api.schemas import AgentSpec
from tranibor_api.services.capability_proposals import CannotAdd, with_capability

SPEC: dict[str, Any] = {
    "instructions": "Prepares the access plan of an arrival.",
    "model": "profile:standard",
    "network": {"domains": ["api.example.com"]},
    "mcp_servers": [{"connector": "entra", "tools": ["entra_read_user"]}],
    "tools": {"catalogue": ["jira_search"], "scripts": "off"},
}
AGENT = "/api/v1/orgs/northwind/agents/asker"


async def _agent(client: AsyncClient) -> None:
    created = await client.post(
        "/api/v1/orgs/northwind/agents", json={"slug": "asker", "display_name": "Asker", "spec": SPEC}
    )
    assert created.status_code == 201, created.text


_n = [0]


async def _run(project: dict[str, Any]) -> tuple[str, str, dict[str, str]]:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token
    from tranibor_contracts import StageInput

    _n[0] += 1
    key = f"northwind/billing-api#{_n[0]}"
    example = Path(tranibor_contracts.schemas_dir()) / "examples" / "stage-input.example.json"
    stage_input = StageInput.model_validate(json.loads(example.read_text()))
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key=key, title="T", state="ready")
        session.add(item)
        await session.flush()
        run = Run(
            id=f"run-asker-{_n[0]}",
            work_item_id=item.id,
            project_id=project["id"],
            stage_role="implement",
            transition_id="t-implement",
            status="running",
            stage_input=stage_input.model_dump(mode="json", by_alias=True),
            allowed_paths=["src/orders/**"],
            agent_slug="asker",
            agent_version=1,
        )
        session.add(run)
        run_id, item_id = run.id, item.id
    token = mint_run_token(run_id, project_slug="billing-api", work_item_key=key, ttl_minutes=30)
    return run_id, item_id, {"Authorization": f"Bearer {token}"}


async def _ask(
    client: AsyncClient, project: dict[str, Any], kind: str, name: str, reason: str
) -> tuple[str, str]:
    run_id, item_id, headers = await _run(project)
    asked = await client.post(
        f"/api/v1/internal/runs/{run_id}/capability",
        headers=headers,
        json={"kind": kind, "name": name, "reason": reason},
    )
    assert asked.status_code == 200, asked.text
    return asked.json()["request_id"], item_id


async def _answer(client: AsyncClient, item_id: str, request_id: str, approve: bool) -> None:
    from tranibor_api.db.models import HumanRequest, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.capabilities import grant
    from tranibor_core import utcnow

    if approve:
        # The grant a person's approval gives the run, written as it was before an approved exact host also
        # opened the host in the project's policy (TRANIBOR-48): through the API, an agent whose own
        # `network.domains` leaves the host out is refused (AC12), which is what these tests are not about.
        async with session_scope(orgs="*") as session:
            row = await session.get(HumanRequest, request_id)
            assert row is not None
            owner = await session.get(Project, row.project_id)
            assert owner is not None
            row.decided_at, row.decided_by = utcnow(), "admin@northwind.dev"
            row.decision = {"approved": True}
            await grant(session, row, owner, "admin@northwind.dev")
        return
    body: dict[str, Any] = {"kind": "approve" if approve else "reject", "request_id": request_id}
    if not approve:
        body["reason"] = "not for this agent"
    assert (await client.post(f"/api/v1/work-items/{item_id}/decisions", json=body)).status_code == 202


async def test_requests_group_by_capability_and_a_proposal_adds_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _agent(client)
    first, item = await _ask(client, project, "host", "new.example.com", "needs <b>docs</b>")
    await _answer(client, item, first, True)
    second, _ = await _ask(client, project, "host", "new.example.com", "again")
    refused, item3 = await _ask(client, project, "host", "bad.example.com", "x")
    await _answer(client, item3, refused, False)

    listed = (await client.get(f"{AGENT}/capability-requests")).json()["items"]
    by_name = {c["name"]: c for c in listed}
    host = by_name["new.example.com"]
    assert (host["status"], host["runs"], host["can_propose"], host["proposed_version"]) == (
        "granted",
        2,
        True,
        None,
    )
    assert host["reason"] == "again" and second  # data, kept as the model wrote it
    assert (by_name["bad.example.com"]["status"], by_name["bad.example.com"]["refused_reason"]) == (
        "refused",
        "not for this agent",
    )
    assert by_name["bad.example.com"]["can_propose"] is False

    proposed = await client.post(
        f"{AGENT}/capability-requests/propose", json={"kind": "host", "name": "new.example.com"}
    )
    assert proposed.status_code == 201, proposed.text
    version = proposed.json()
    assert version["version"] == 2 and version["message"].startswith("proposed by run run-asker-")
    assert version["spec"]["network"]["domains"] == ["api.example.com", "new.example.com"]
    # Saved, not released: production still serves v1.
    detail = (await client.get(AGENT)).json()
    assert detail["latest_version"] == 2 and detail["stable_version"] == 1

    again = await client.post(
        f"{AGENT}/capability-requests/propose", json={"kind": "host", "name": "new.example.com"}
    )
    assert again.status_code == 409 and again.json()["code"] == "already_proposed"
    listed = (await client.get(f"{AGENT}/capability-requests")).json()["items"]
    assert {c["name"]: c["proposed_version"] for c in listed}["new.example.com"] == 2


async def test_nothing_is_proposed_for_what_was_not_granted(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _agent(client)
    request, item = await _ask(client, project, "host", "wait.example.com", "x")
    pending = (await client.get(f"{AGENT}/capability-requests")).json()["items"][0]
    assert pending["status"] == "pending" and pending["pending_request_id"] == request
    for name in ("wait.example.com", "never.example.com"):
        refused = await client.post(
            f"{AGENT}/capability-requests/propose", json={"kind": "host", "name": name}
        )
        assert refused.status_code == 422, refused.text
    assert item


async def test_a_stale_base_is_refused(client: AsyncClient, project: dict[str, Any]) -> None:
    await _agent(client)
    request, item = await _ask(client, project, "host", "h.example.com", "x")
    await _answer(client, item, request, True)
    stale = await client.post(
        f"{AGENT}/capability-requests/propose",
        json={"kind": "host", "name": "h.example.com", "base_version": 7},
    )
    assert stale.status_code == 409 and stale.json()["code"] == "stale_base"


async def test_a_host_the_organisation_has_not_opened_links_to_its_egress_request(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _agent(client)
    request, item = await _ask(client, project, "host", "closed.example.com", "x")
    await _answer(client, item, request, True)
    listed = (await client.get(f"{AGENT}/capability-requests")).json()["items"]
    needs = {c["name"]: c["needs"] for c in listed}["closed.example.com"]
    assert needs == [
        {"kind": "egress", "target": "closed.example.com", "state": "closed", "link": "/admin/egress"}
    ]


async def test_a_proposal_above_the_ceiling_is_refused_at_creation(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _agent(client)
    request, item = await _ask(client, project, "host", "lowered.example.com", "x")
    await _answer(client, item, request, True)
    put = await client.put(
        "/api/v1/orgs/northwind/policy-ceiling",
        json={"ceiling": {"network": {"deny_domains": ["lowered.example.com"]}}},
    )
    assert put.status_code == 200, put.text
    refused = await client.post(
        f"{AGENT}/capability-requests/propose", json={"kind": "host", "name": "lowered.example.com"}
    )
    assert refused.status_code == 422 and "ceiling" in refused.text, refused.text
    assert (await client.get(AGENT)).json()["latest_version"] == 1


async def test_a_request_pending_when_its_run_ends_expires(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, HumanRequest, Project, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.capabilities import expire_pending

    await _agent(client)
    request, _ = await _ask(client, project, "host", "*.late.example.com", "x")
    async with session_scope() as session:
        row = await session.get(HumanRequest, request)
        assert row is not None
        run = await session.get(Run, row.payload["run_id"])
        owner = await session.get(Project, row.project_id)
        assert run is not None and owner is not None
        assert await expire_pending(session, run, owner) == 1
        assert await expire_pending(session, run, owner) == 0  # once
        events = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "capability.expired")))
            .scalars()
            .all()
        )
        assert [e.target_id for e in events] == [run.id]
    listed = (await client.get(f"{AGENT}/capability-requests")).json()["items"]
    late = {c["name"]: c for c in listed}["*.late.example.com"]
    assert late["status"] == "refused" and "run ended" in late["refused_reason"]


def _spec() -> AgentSpec:
    return AgentSpec.model_validate(SPEC)


def test_each_kind_lands_where_adr_0256_says() -> None:
    spec = _spec()
    assert with_capability(spec, "tool", "jira_comment", None).tools.catalogue == [
        "jira_search",
        "jira_comment",
    ]  # type: ignore[union-attr]
    assert with_capability(spec, "tool", "fetch", None).tools.web == ["fetch"]  # type: ignore[union-attr]
    assert with_capability(spec, "tool", "entra/entra_list_groups", None).mcp_servers[0].tools == [
        "entra_read_user",
        "entra_list_groups",
    ]
    granted = with_capability(spec, "operation", "connector:entra.update_user", {"mode": "dry"})
    last = granted.mcp_servers[0].tools[-1]
    assert (last.name, last.arguments) == ("update_user", {"mode": "dry"})  # type: ignore[union-attr]
    assert with_capability(spec, "host", "x.example.com", None).network.domains == [
        "api.example.com",
        "x.example.com",
    ]
    assert spec.network.domains == ["api.example.com"], "the input is not changed"


@pytest.mark.parametrize(
    ("kind", "name"),
    [
        ("scope", "src/**"),
        ("host", "api.example.com"),
        ("tool", "entra/entra_read_user"),
        ("operation", "connector:unknown.read"),
    ],
)
def test_what_is_not_a_line_of_the_version_is_refused(kind: str, name: str) -> None:
    with pytest.raises(CannotAdd):
        with_capability(_spec(), kind, name, None)


def test_a_version_that_follows_its_project_has_no_host_list_to_add_to() -> None:
    bare = AgentSpec.model_validate({"instructions": "x", "model": "profile:standard"})
    with pytest.raises(CannotAdd):
        with_capability(bare, "host", "x.example.com", None)
