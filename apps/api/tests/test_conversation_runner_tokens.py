# SPDX-License-Identifier: Apache-2.0
"""A turn token speaks for its turn only, on the internal session routes (S89-35, ADR 0262 §11,
ADR 0264 §10, ADR 0080's amendment).

A conversation placed on its owner's personal runner has one `turn-{conversation}-{n}` run token per turn,
minted when the runner claims it. `/internal/agent-sessions/{id}/...` takes it when the conversation is
placed `personal_runner`, `n` is the conversation's current turn, the turn's lease is live and the turn is not
yet answered (the answer ends the lease); otherwise 409 `lease_lost`. A hosted session's pod keeps its
`session-{id}` token, which no turn token replaces, and the routes only a pod uses refuse a turn token.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from .kits.conversations import _open
from .test_agent_hosted_sessions import registry  # noqa: F401
from .test_agent_sessions import _agent, upstream  # noqa: F401

INTERNAL = "/api/v1/internal/agent-sessions"


@pytest.fixture
async def runner_http(app: Any) -> AsyncIterator[AsyncClient]:
    """The runner's own client: no person's cookie, only the token it is given."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


def _turn_token(conversation_id: str, number: int, *, subject: str | None = None) -> dict[str, str]:
    from tranibor_api.security import mint_run_token

    token = mint_run_token(
        subject or f"turn-{conversation_id}-{number}",
        project_slug="personal",
        work_item_key=f"conversation:{conversation_id}",
        ttl_minutes=30,
    )
    return {"Authorization": f"Bearer {token}"}


async def _turn_state(
    conversation_id: str,
    *,
    placement: str | None = "personal_runner",
    turns: int = 1,
    lease: timedelta | None = timedelta(minutes=5),
) -> None:
    """The row as the platform leaves it while a turn runs: its number taken, its lease set."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation_id)
        assert record is not None
        record.placement = placement
        record.turns = turns
        record.turn_lease_until = None if lease is None else utcnow() + lease


async def _conversation(client: AsyncClient, admin: str) -> str:
    await _agent(client)
    return await _open("northwind", admin)


async def _lost(http: AsyncClient, conversation_id: str, headers: dict[str, str]) -> None:
    refused = await http.get(f"{INTERNAL}/{conversation_id}/tools", headers=headers)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "lease_lost", refused.text


async def test_a_turn_token_works_for_its_turn_only(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    registry: Any,  # noqa: F811
    runner_http: AsyncClient,
) -> None:
    """Its own turn, under its lease: served. Then every way it stops speaking: a later turn took the number,
    the lease lapsed, the answer ended the lease, the conversation is not on a runner, or the token is another
    conversation's. Each is refused, and the refusals of a turn that is over are `lease_lost`."""
    conversation = await _conversation(client, admin)
    url = f"{INTERNAL}/{conversation}/tools"

    await _turn_state(conversation, turns=3)
    served = await runner_http.get(url, headers=_turn_token(conversation, 3))
    assert served.status_code == 200, served.text
    assert "tools" in served.json()

    await _lost(runner_http, conversation, _turn_token(conversation, 2))  # an earlier turn's token
    await _lost(runner_http, conversation, _turn_token(conversation, 4))  # a turn not yet taken

    await _turn_state(conversation, turns=3, lease=timedelta(seconds=-1))
    await _lost(runner_http, conversation, _turn_token(conversation, 3))  # the lease lapsed

    await _turn_state(conversation, turns=3, lease=None)
    await _lost(runner_http, conversation, _turn_token(conversation, 3))  # answered: the lease is ended

    await _turn_state(conversation, turns=3, placement="platform")
    await _lost(runner_http, conversation, _turn_token(conversation, 3))  # not a runner's conversation
    await _turn_state(conversation, turns=3, placement=None)
    await _lost(runner_http, conversation, _turn_token(conversation, 3))  # NULL reads as platform

    await _turn_state(conversation, turns=3)
    other = await runner_http.get(url, headers=_turn_token("someone-else", 3))
    assert other.status_code == 403, "another conversation's turn token"
    assert (await runner_http.get(url, headers=_turn_token(conversation, 3))).status_code == 200


async def test_a_turn_token_is_no_pods_token(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    registry: Any,  # noqa: F811
    runner_http: AsyncClient,
) -> None:
    """Even live, a turn token opens the tools routes only: not the pod's input, its turns, its answers or its
    socket."""
    conversation = await _conversation(client, admin)
    await _turn_state(conversation, turns=1)
    headers = _turn_token(conversation, 1)

    assert (await runner_http.get(f"{INTERNAL}/{conversation}/tools", headers=headers)).status_code == 200
    for method, route in (
        ("GET", "input"),
        ("GET", "turns/next"),
        ("POST", "turns/t1"),
        ("GET", "socket/next"),
        ("POST", "socket/out"),
    ):
        refused = await runner_http.request(
            method, f"{INTERNAL}/{conversation}/{route}", headers=headers, json={}
        )
        assert refused.status_code == 403, f"{method} {route}: {refused.status_code} {refused.text}"


async def test_a_turn_token_calls_no_tool_of_a_turn_that_is_over(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    registry: Any,  # noqa: F811
    runner_http: AsyncClient,
) -> None:
    """The call route is held the same way: a late call of an answered turn is `lease_lost`, not a 404 that
    would say whether the tool exists."""
    conversation = await _conversation(client, admin)
    await _turn_state(conversation, turns=2, lease=None)
    late = await runner_http.post(
        f"{INTERNAL}/{conversation}/tools/anything",
        json={"arguments": {}},
        headers=_turn_token(conversation, 2),
    )
    assert late.status_code == 409 and late.json()["code"] == "lease_lost", late.text
