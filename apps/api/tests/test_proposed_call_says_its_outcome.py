"""A call repeated under approval says what became of its action (ADR 0251 §1, #2535, S90-06).

The same call is the same action (#1379). Before this change, the agent that repeated a call after a person
decided was answered `202` with the action's real status but the message "proposed: a person approves it",
and the model read "NOT FINISHED YET … has no outcome yet" for an action that was rejected, with the reason a
person had to type, or one that had succeeded. Now a settled action answers as an allowed write does: `200`
with the effect's result, `422` with the person's reason or the error.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .kits.proposed_calls import CHANGE, TOOL, firewall_fixture
from .kits.proposed_calls import headers as _headers
from .kits.proposed_calls import propose as _propose
from .kits.proposed_calls import settle as _settle

firewall = pytest.fixture(firewall_fixture, name="firewall")


async def test_a_rejected_proposal_is_told_rejected_with_the_persons_reason(
    client: AsyncClient, project: dict[str, Any], firewall: Any
) -> None:
    headers = await _headers(client, project)
    action_id = await _propose(client, headers)
    decision = {"by": "approver@northwind.test", "decision": "reject", "reason": "port 9443 is the admin UI"}
    await _settle(action_id, status="rejected", decisions=[decision])

    again = await client.post(TOOL, headers=headers, json=CHANGE)

    assert again.status_code == 200, again.text
    answer = again.json()
    assert answer["status_code"] == 422, "a rejected action is not a pending one"
    result = answer["result"]
    assert result["status"] == "rejected" and result["code"] == "action_rejected"
    assert result["action"] == action_id
    assert result["reason"] == "port 9443 is the admin UI"
    assert "port 9443 is the admin UI" in result["error"]
    assert "approves it" not in str(result), "the former 'proposed: a person approves it' message is gone"
    assert firewall.writes == 0


async def test_a_succeeded_proposal_answers_the_effects_result(
    client: AsyncClient, project: dict[str, Any], firewall: Any
) -> None:
    from tranibor_api.db.models import Action, ActionEffect
    from tranibor_api.db.session import session_scope

    headers = await _headers(client, project)
    action_id = await _propose(client, headers)
    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        session.add(
            ActionEffect(
                org_id=action.org_id,
                action_id=action_id,
                position=0,
                key=f"{action_id}:0",
                effect="connector.call",
                params={},
                status="done",
                result={"rule": "1700000102", "destination_port": "9443"},
            )
        )
    await _settle(action_id, status="succeeded")

    again = await client.post(TOOL, headers=headers, json=CHANGE)

    answer = again.json()
    assert answer["status_code"] == 200, again.text
    assert answer["result"]["action"] == action_id
    assert answer["result"]["structuredContent"] == {"rule": "1700000102", "destination_port": "9443"}


async def test_a_failed_proposal_answers_its_error(
    client: AsyncClient, project: dict[str, Any], firewall: Any
) -> None:
    headers = await _headers(client, project)
    action_id = await _propose(client, headers)
    await _settle(action_id, status="failed", error="the firewall refused the rule: port in use")

    answer = (await client.post(TOOL, headers=headers, json=CHANGE)).json()

    assert answer["status_code"] == 422
    assert answer["result"]["code"] == "action_failed"
    assert answer["result"]["error"] == "the firewall refused the rule: port in use"


async def test_an_approved_proposal_is_told_running_not_waiting_for_a_person(
    client: AsyncClient, project: dict[str, Any], firewall: Any
) -> None:
    headers = await _headers(client, project)
    action_id = await _propose(client, headers)
    await _settle(action_id, status="running")

    answer = (await client.post(TOOL, headers=headers, json=CHANGE)).json()

    assert answer["status_code"] == 202
    assert answer["result"]["status"] == "running"
    assert answer["result"]["message"].startswith("approved by a person")
