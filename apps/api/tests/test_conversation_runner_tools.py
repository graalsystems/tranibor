# SPDX-License-Identifier: Apache-2.0
"""One toolset for a conversation turn, served to the prompt loop and to the internal tool routes (S89-36,
ADR 0262 §11, ADR 0264 §10).

A turn of a conversation placed on its owner's runner reaches its tools through
`/internal/agent-sessions/{id}/tools` with its turn token. That door serves what `respond` offers its model
(`conversation_toolset.turn_toolset`): the connectors' reads, the needs' reads, the conversation's own tools
(knowledge, memory, the door's readers, the launches). A launch only proposes. The per-turn cap counts the
turn's own calls, not the conversation's running total.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import work_items
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_hosted_sessions import _policy
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_launches import (
    ME,
    TOOL,
    _bound,
    _conversation,
    _propose,
)
from .test_conversation_runner_tokens import (  # noqa: F401
    INTERNAL,
    _turn_state,
    _turn_token,
    runner_http,
)

pytestmark = pytest.mark.usefixtures("synthetic_installation")


async def _row(conversation: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        session.expunge(record)
        return record


async def test_the_runner_is_offered_the_names_respond_offers_its_model(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    runner_http: AsyncClient,
) -> None:
    """The same names, from the same toolset: what the loop's first request carries is what the tools route
    lists to the turn's runner, announced in MCP's shape."""
    await _bound(client, project, offline)
    conversation = await _conversation()
    await _propose(client, upstream, conversation)
    (_, first) = upstream.model.requests[0]
    offered = {tool["function"]["name"] for tool in first["tools"]}
    assert {TOOL, "launch_status"} <= offered

    await _turn_state(conversation, turns=2)
    listed = await runner_http.get(f"{INTERNAL}/{conversation}/tools", headers=_turn_token(conversation, 2))
    assert listed.status_code == 200, listed.text
    tools = listed.json()["tools"]
    assert {tool["name"] for tool in tools} == offered
    launch = next(tool for tool in tools if tool["name"] == TOOL)
    assert launch["description"] and launch["inputSchema"]["properties"]["inputs"]["required"] == [
        "portfolio"
    ]


async def test_a_launch_called_on_the_tools_route_only_proposes(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    runner_http: AsyncClient,
) -> None:
    """`launch__x` through the route is what it is in the loop: a proposal for the person to confirm, no work
    item; a tool the toolset does not hold is 404, as one that does not exist."""
    await _bound(client, project, offline)
    conversation = await _conversation()
    await _turn_state(conversation, turns=1)
    headers = _turn_token(conversation, 1)
    arguments = {"title": "Review of the growth portfolio", "inputs": {"portfolio": "growth"}}

    answer = await runner_http.post(
        f"{INTERNAL}/{conversation}/tools/{TOOL}", json={"arguments": arguments}, headers=headers
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["status_code"] == 200 and "NOTHING was started" in answer.json()["text"]
    (action,) = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]
    assert action["kind"] == "launch" and action["status"] == "proposed" and action["arguments"] == arguments
    assert await work_items() == [], "a proposal files nothing"

    absent = await runner_http.post(
        f"{INTERNAL}/{conversation}/tools/launch__nothing", json={"arguments": {}}, headers=headers
    )
    assert absent.status_code == 404, absent.text


async def test_the_turn_cap_counts_the_turn_s_own_calls(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    runner_http: AsyncClient,
) -> None:
    """Past earlier turns' calls (the conversation's running total is 7), a turn of cap 2 may still make 2
    calls and is refused the third, 429, saying how many THIS turn made; the next turn has its full cap."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_turns import claim_turn

    await _bound(client, project, offline)
    conversation = await _conversation()
    record = await _row(conversation)
    await _policy(client, {"id": record.project_id}, budgets={"tool_calls_per_run": 2})
    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, conversation)
        assert row is not None
        row.tool_calls = 7  # earlier turns' calls, the running total
    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, conversation)
        assert row is not None
        number = await claim_turn(session, row)
    row = await _row(conversation)
    assert row.turn_tool_calls_base == 7, "a turn starts counting where the conversation stood"
    row.placement = "personal_runner"
    await _turn_state(conversation, turns=number)
    headers = _turn_token(conversation, number)
    url = f"{INTERNAL}/{conversation}/tools/launch_status"

    for made in (1, 2):
        answer = await runner_http.post(url, json={"arguments": {}}, headers=headers)
        assert answer.status_code == 200 and answer.json()["status_code"] == 200, (
            f"call {made}: {answer.text}"
        )
    past = (await runner_http.post(url, json={"arguments": {}}, headers=headers)).json()
    assert past["status_code"] == 429, past
    assert past["text"].startswith("tool call cap reached: this turn already called 2 tools"), past["text"]
    assert (await _row(conversation)).tool_calls == 9, "the refused call is not booked"

    async with session_scope(orgs="*") as session:  # the next turn
        row = await session.get(AgentSessionRecord, conversation)
        assert row is not None
        row.turn_lease_until = None  # the answer ended the lease
    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, conversation)
        assert row is not None
        next_number = await claim_turn(session, row)
    await _turn_state(conversation, turns=next_number)
    again = await runner_http.post(
        url, json={"arguments": {}}, headers=_turn_token(conversation, next_number)
    )
    assert again.json()["status_code"] == 200, again.text
