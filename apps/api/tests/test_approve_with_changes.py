"""An approver may approve a run's call with its arguments changed, when a second person confirms the change
(ADR 0251 §5, S90-17).

The changed call is checked as a new call of the run would be (the operation's schema, every level's
constraint), the action keeps both versions and who changed what, and whoever changed it wrote the call that
will run: their approval counts as one and another approver must approve the changed call. Under a rule of
one approval the change is refused with what to do instead.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from .conftest import login

ORG = "/api/v1/orgs/northwind"
RUN = "run-approve-with-changes"
TOOL = f"/api/v1/internal/runs/{RUN}/tools/pfsense__update_firewall_rule"
CHANGE = {"tracker": "1700000102", "changes": {"destination_port": "9443"}}
FIXED = {"tracker": "1700000102", "changes": {"destination_port": "8443"}}
TWO = {"approvers": [{"role": "project_owner", "min": 2}]}


@pytest.fixture
def firewall(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.netops import FakePfSense

    fake = FakePfSense()
    monkeypatch.setattr(tranibor_adapters, "FAKE_NETOPS", {"pfsense": fake})
    monkeypatch.setenv("CONNECTOR_APPROVE_CHANGES_PFSENSE_KEY", "-".join(("pfsense", "approve", "changes")))
    yield fake


async def _run(client: AsyncClient, project: dict[str, Any]) -> dict[str, str]:
    """The pfSense connector (its rule update needs a person), an agent bound to one rule, one of its runs."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    body = {"name": "pfsense", "type": "pfsense", "config": {"base_url": "https://fw.example.test"},
            "secret_refs": {"api_key": "env:CONNECTOR_APPROVE_CHANGES_PFSENSE_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    only_this_rule = {"properties": {"tracker": {"const": "1700000102"}}, "required": ["tracker"]}
    tools = [{"name": "update_firewall_rule", "arguments": only_this_rule}]
    spec = {"mcp_servers": [{"connector": "pfsense", "tools": tools}]}
    agent = await client.post(
        f"{ORG}/agents", json={"slug": "netops", "display_name": "Netops", "spec": spec}
    )
    assert agent.status_code == 201, agent.text
    async with session_scope() as session:
        item = WorkItem(project_id=project["id"], tracker_key="northwind/net#11", title="open", state="ready")
        session.add(item)
        await session.flush()
        session.add(
            Run(
                id=RUN,
                work_item_id=item.id,
                project_id=project["id"],
                stage_role="x",
                transition_id="t",
                status="running",
                agent_slug="netops",
                agent_version=1,
            )
        )
    token = mint_run_token(RUN, project_slug="billing-api", work_item_key="northwind/net#11", ttl_minutes=30)
    return {"Authorization": f"Bearer {token}"}


async def _proposed(client: AsyncClient, project: dict[str, Any], approval: dict[str, Any] | None) -> str:
    """The run's call, proposed; `approval` replaces the rule the action was given (one project owner)."""
    from sqlalchemy import update
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    headers = await _run(client, project)
    proposed = await client.post(TOOL, headers=headers, json=CHANGE)
    assert proposed.status_code == 200 and proposed.json()["status_code"] == 202, proposed.text
    action_id = str(proposed.json()["result"]["action"])
    if approval is not None:
        async with session_scope() as session:
            await session.execute(update(Action).where(Action.id == action_id).values(approval=approval))
    return action_id


async def _person(client: AsyncClient, app: Any, email: str) -> AsyncClient:
    member = await client.post(f"{ORG}/members", json={"email": email, "role": "project_owner"})
    assert member.status_code in {200, 201}, member.text
    other = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await login(other, email)
    return other


def _decision(project: dict[str, Any], action_id: str) -> str:
    return f"/api/v1/projects/{project['id']}/actions/{action_id}/decision"


async def test_a_changed_call_needs_a_second_approver_and_runs_as_changed(
    client: AsyncClient, project: dict[str, Any], app: Any, firewall: Any
) -> None:
    from tranibor_api.temporal import get_temporal

    action_id = await _proposed(client, project, TWO)
    url = _decision(project, action_id)
    lea = await _person(client, app, "lea@northwind.dev")
    try:
        changed = await lea.post(url, json={"decision": "approve", "reason": "8443, not the admin UI",
                                            "arguments": FIXED})  # fmt: skip
        again = await lea.post(url, json={"decision": "approve"})
    finally:
        await lea.aclose()

    assert changed.status_code == 200, changed.text
    body = changed.json()
    assert body["status"] == "pending_approval", "whoever changed the call does not approve it alone"
    assert body["effects"][0]["with"]["arguments"] == FIXED
    assert body["effects"][0]["as_written"] is True, "checked as it is, so sent as it is"
    assert body["params"]["arguments"] == FIXED
    (entry,) = body["decisions"]
    assert entry["arguments"] == FIXED and entry["replaces"] == CHANGE, "both versions are kept"
    assert again.status_code == 409, "the changer's approval is one, not two"
    assert f"action-{action_id}" not in get_temporal().started  # type: ignore[attr-defined]

    po = await _person(client, app, "po@northwind.dev")
    try:
        confirmed = await po.post(url, json={"decision": "approve"})
    finally:
        await po.aclose()
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "approved"
    assert confirmed.json()["effects"][0]["with"]["arguments"] == FIXED, "the effect runs as changed"
    assert f"action-{action_id}" in get_temporal().started  # type: ignore[attr-defined]


async def test_an_approval_given_before_the_change_does_not_count_for_the_changed_call(
    client: AsyncClient, project: dict[str, Any], app: Any, firewall: Any
) -> None:
    action_id = await _proposed(client, project, TWO)
    url = _decision(project, action_id)
    po = await _person(client, app, "po@northwind.dev")
    try:
        first = await po.post(url, json={"decision": "approve"})
        assert first.status_code == 200 and first.json()["status"] == "pending_approval"
        lea = await _person(client, app, "lea@northwind.dev")
        try:
            changed = await lea.post(url, json={"decision": "approve", "arguments": FIXED})
        finally:
            await lea.aclose()
        assert changed.status_code == 200, changed.text
        assert changed.json()["status"] == "pending_approval", "po approved 9443, not 8443"
        again = await po.post(url, json={"decision": "approve"})
    finally:
        await po.aclose()
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "approved", "po approves the changed call in turn"


async def test_under_one_approval_a_change_is_refused_with_what_to_do(
    client: AsyncClient, project: dict[str, Any], app: Any, firewall: Any
) -> None:
    action_id = await _proposed(client, project, {"approvers": [{"role": "project_owner", "min": 1}]})
    lea = await _person(client, app, "lea@northwind.dev")
    try:
        refused = await lea.post(
            _decision(project, action_id), json={"decision": "approve", "arguments": FIXED}
        )
    finally:
        await lea.aclose()

    assert refused.status_code == 422, refused.text
    assert "reject it with a message" in refused.text
    action = await client.get(f"/api/v1/projects/{project['id']}/actions/{action_id}")
    assert action.json()["status"] == "pending_approval" and action.json()["decisions"] == []


async def test_a_change_outside_a_constraint_or_the_schema_is_a_400(
    client: AsyncClient, project: dict[str, Any], app: Any, firewall: Any
) -> None:
    action_id = await _proposed(client, project, TWO)
    url = _decision(project, action_id)
    lea = await _person(client, app, "lea@northwind.dev")
    try:
        outside = await lea.post(url, json={"decision": "approve", "arguments": {**FIXED, "tracker": "1"}})
        malformed = await lea.post(url, json={"decision": "approve", "arguments": {"tracker": "1700000102"}})
    finally:
        await lea.aclose()
    assert outside.status_code == 400, outside.text
    assert outside.json()["code"] == "arguments_outside_grant" and outside.json()["level"] == "agent"
    assert malformed.status_code == 400, malformed.text
    assert "changes" in malformed.text

    action = await client.get(f"/api/v1/projects/{project['id']}/actions/{action_id}")
    assert action.json()["effects"][0]["with"]["arguments"] == CHANGE, "nothing was kept of a refused change"


async def test_a_rejection_does_not_change_arguments(
    client: AsyncClient, project: dict[str, Any], app: Any, firewall: Any
) -> None:
    action_id = await _proposed(client, project, TWO)
    lea = await _person(client, app, "lea@northwind.dev")
    try:
        refused = await lea.post(
            _decision(project, action_id), json={"decision": "reject", "reason": "no", "arguments": FIXED}
        )
    finally:
        await lea.aclose()
    assert refused.status_code == 422, refused.text
