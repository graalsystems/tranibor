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
from .kits.conversations import _open
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .kits.user_exchange import idp, source  # noqa: F401
from .test_agent_hosted_sessions import _policy
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_launches import (
    ME,
    TOOL,
    _bound,
    _conversation,
    _propose,
    _say,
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
    assert row.turn_calls_served == 0, "a turn starts counting from nothing"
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


async def _capped_turn(
    client: AsyncClient, project: dict[str, Any], offline: Path, cap: int
) -> tuple[str, dict[str, str]]:
    """A conversation whose turn 1 is open on a runner, under a per-turn cap of `cap`."""
    await _bound(client, project, offline)
    conversation = await _conversation()
    record = await _row(conversation)
    await _policy(client, {"id": record.project_id}, budgets={"tool_calls_per_run": cap})
    await _turn_state(conversation, turns=1)
    return conversation, _turn_token(conversation, 1)


async def test_parallel_calls_at_the_cap_are_served_once(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    runner_http: AsyncClient,
) -> None:
    """Four requests of one turn, at cap - 1, arrive together: the cap holds only if taking a place is one
    atomic step (a conditional UPDATE, which SQLite and PostgreSQL both serialise). One is served, three are
    429, and one call is booked, on either database."""
    import asyncio

    conversation, headers = await _capped_turn(client, project, offline, cap=3)
    url = f"{INTERNAL}/{conversation}/tools/launch_status"
    for _ in range(2):  # cap - 1 calls made
        assert (await runner_http.post(url, json={"arguments": {}}, headers=headers)).status_code == 200

    # One burst may not interleave enough to show a lost update on SQLite, so the burst is replayed from the
    # same state: each round puts the turn back at cap - 1 and fires the parallel calls together.
    for round_ in range(8):
        await _set_counts(conversation, served=2, booked=2)
        answers = await asyncio.gather(
            *(runner_http.post(url, json={"arguments": {}}, headers=headers) for _ in range(4))
        )
        statuses = sorted(a.json()["status_code"] for a in answers)
        assert statuses == [200, 429, 429, 429], f"round {round_}: {statuses}"
        row = await _row(conversation)
        assert row.tool_calls == 3, f"round {round_}: only one of the parallel calls is booked"
        assert row.turn_calls_served == 3, f"round {round_}: refused calls take no place"


async def _set_counts(conversation: str, *, served: int, booked: int) -> None:
    """Puts the turn's counters back where a burst starts."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.turn_calls_served = served
        record.tool_calls = booked


async def test_an_inline_proposal_counts_against_the_turn_cap_on_the_route(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    runner_http: AsyncClient,
) -> None:
    """An inline write proposed on the route books nothing, and the loop counts it all the same (every
    dispatch): `cap` proposals are served, the next is 429 and stores no action."""
    from .test_agent_sessions import _agent
    from .test_conversation_actions import ARGUMENTS as WRITE_ARGUMENTS
    from .test_conversation_actions import NEEDS, WRITE, _ready

    ids = await _ready(client)
    await _agent(client, mcp_servers=NEEDS)
    conversation = await _open("northwind", admin, installation_id=ids["installation"])
    record = await _row(conversation)
    await _policy(client, {"id": record.project_id}, budgets={"tool_calls_per_run": 2})
    await _turn_state(conversation, turns=1)
    headers = _turn_token(conversation, 1)
    url = f"{INTERNAL}/{conversation}/tools/{WRITE}"
    for made in (1, 2):
        answer = await runner_http.post(url, json={"arguments": WRITE_ARGUMENTS}, headers=headers)
        assert answer.json()["status_code"] == 200, f"proposal {made}: {answer.text}"
    assert (await _row(conversation)).tool_calls == 0, "a proposal is booked when it is confirmed"
    past = (await runner_http.post(url, json={"arguments": WRITE_ARGUMENTS}, headers=headers)).json()
    assert past["status_code"] == 429, past
    assert "this turn already called 2 tools" in past["text"]
    assert len((await client.get(f"{ME}/{conversation}/actions")).json()["items"]) == 2


async def test_the_loop_counts_a_turns_calls_in_process_and_stops_at_the_cap(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    """`respond` builds its tools through `turn_toolset` and passes the turn's count to each call
    (`TurnToolset.call(turn_calls=...)`): cap + 1 calls in one respond end with the last 429, and the row's
    route counter is never touched (a loop with no count would fall back on the route's reservation)."""
    from .kits.conversation_bases import _tool_results

    await _bound(client, project, offline)
    conversation = await _conversation()
    record = await _row(conversation)
    await _policy(client, {"id": record.project_id}, budgets={"tool_calls_per_run": 2})
    for _ in range(3):
        upstream.model.call("launch_status", {})
    upstream.model.say("Done.")
    answer = await _say(client, conversation, "Where do my launches stand?")
    assert answer.status_code == 200, answer.text
    told = _tool_results(upstream)
    assert ["429" in t for t in told] == [False, False, True], told
    assert "this turn already called 2 tools (cap 2)" in told[-1]
    assert (await _row(conversation)).turn_calls_served == 0, "the loop counts in its own process"
