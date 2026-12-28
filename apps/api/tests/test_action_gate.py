# SPDX-License-Identifier: Apache-2.0
"""What a proposal says of a call that depends on a result to come (`services/action_gate.py`)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient


def _call(operation: str, connector: str = "c", **arguments: Any) -> dict[str, Any]:
    call = {"connector": connector, "operation": operation, "arguments": arguments}
    return {"effect": "connector.call", "with": call}


@pytest.fixture
def allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every known operation is allowed, `closed` is forbidden."""
    from tranibor_api.services import connectors

    async def policy(_s: Any, _p: Any, _c: str, operation: str, _a: Any, **_: Any) -> tuple[str, None]:
        return ("forbidden" if operation == "closed" else "allowed"), None

    monkeypatch.setattr(connectors, "policy_for_call", policy)


async def _policy(project: dict[str, Any], effects: list[dict[str, Any]]) -> tuple[str, list[str]]:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import action_policy

    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return await action_policy(session, row, effects, {"op": "read", "n": "5"})


@pytest.mark.parametrize(
    ("call", "worst"),
    [
        (_call("read"), "allowed"),
        (_call("{{ params.op }}", n="{{ params.n }}"), "allowed"),
        (_call("{{ 'delete' if effects else 'read' }}"), "forbidden"),
        (_call("{{ effects[0].operation }}"), "forbidden"),
        (_call("read", connector="{{ 'd' if effects else 'c' }}"), "forbidden"),
        (_call("{{ ['read', 'delete'] | random }}"), "forbidden"),
        (_call("read", n="{{ '5000' if effects else '5' }}"), "approval"),
        (_call("read", n={"deep": ["{{ effects[0].id }}"]}), "approval"),
        (_call("closed", n="{{ effects[0].id }}"), "forbidden"),
    ],
)
async def test_a_call_is_judged_on_what_can_be_known_of_it(
    client: AsyncClient, project: dict[str, Any], allowed: None, call: dict[str, Any], worst: str
) -> None:
    assert (await _policy(project, [_call("read"), call]))[0] == worst
    undone = _call("read") | {"compensate": call}
    assert (await _policy(project, [undone]))[0] == worst, "a compensation is a call like another"


async def test_a_compensation_reads_its_effect_s_result(
    client: AsyncClient, project: dict[str, Any], allowed: None
) -> None:
    for operation, worst in (("read", "approval"), ("{{ result.op | default('read') }}", "forbidden")):
        undo = _call(operation, id="{{ result.id | default('') }}")
        assert (await _policy(project, [_call("read") | {"compensate": undo}]))[0] == worst


async def test_the_refusal_says_what_to_write_instead(
    client: AsyncClient, project: dict[str, Any], allowed: None
) -> None:
    """A workflow that names its connector from a field waited for a person, then failed when it ran: an
    effect does not know `fields`. It is told so when it is proposed."""
    for call in (_call("read", connector="{{ fields.connector }}"), _call("{{ work_item.title }}")):
        worst, (reason,) = await _policy(project, [call])
        assert worst == "forbidden" and "knows only the action's `params`" in reason
        assert "{{ params.connector }}" in reason and "result" not in reason
    _, (reason,) = await _policy(project, [_call("read"), _call("{{ effects[0].op }}")])
    assert "never taken from a result" in reason and "params" not in reason


async def test_only_the_platform_says_that_a_call_is_data(
    client: AsyncClient, project: dict[str, Any], allowed: None
) -> None:
    """The mark that keeps a call from being filled in: refused on an effect from the API and in a workflow,
    and judged as a template on a compensation, whose schema is open."""
    from pydantic import ValidationError
    from tranibor_contracts.workflow import ActionEffectSpec

    marked = _call("read") | {"as_written": True}
    body = {"kind": "test.call", "title": "A call", "effects": [marked]}
    answer = await client.post(f"/api/v1/projects/{project['id']}/actions", json=body)
    assert answer.status_code == 422 and "as_written" in answer.text
    with pytest.raises(ValidationError):
        ActionEffectSpec.model_validate(marked)
    undo = _call("{{ result.op | default('read') }}") | {"as_written": True}
    assert (await _policy(project, [_call("read") | {"compensate": undo}]))[0] == "forbidden"


async def test_a_call_that_is_data_is_judged_as_it_is_written(
    client: AsyncClient, project: dict[str, Any], allowed: None
) -> None:
    text = "{{ effects[0].x }} {% if"
    assert (await _policy(project, [_call("read", note=text)]))[0] == "approval"
    assert (await _policy(project, [_call("read", note=text) | {"as_written": True}]))[0] == "allowed"
