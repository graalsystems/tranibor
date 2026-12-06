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
from .test_agent_sessions import _agent, _supplier, supplier, upstream  # noqa: F401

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
    """Even live, a turn token opens the tools routes and its own turn's three (S89-37: `turns/next`, the
    result and the deltas of the turn it names): not the pod's input, another turn's answer, or its socket."""
    conversation = await _conversation(client, admin)
    await _turn_state(conversation, turns=1)
    headers = _turn_token(conversation, 1)

    assert (await runner_http.get(f"{INTERNAL}/{conversation}/tools", headers=headers)).status_code == 200
    for method, route, body in (
        ("GET", "input", {}),
        ("POST", "turns/t1", {"status": "answered"}),
        ("POST", "turns/t1/deltas", {"chunks": [{"n": 1, "text": "x"}]}),
        ("GET", "socket/next", {}),
        ("POST", "socket/out", {}),
    ):
        refused = await runner_http.request(
            method, f"{INTERNAL}/{conversation}/{route}", headers=headers, json=body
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


async def _booked_calls(conversation_id: str) -> tuple[int, list[Any]]:
    """The conversation's call count and its tool lines of the ledger."""
    from sqlalchemy import select
    from tranibor_api.db.models import AgentSessionRecord, CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation_id)
        assert record is not None
        lines = (await session.execute(select(CostLedger).where(CostLedger.kind == "tool"))).scalars()
        return record.tool_calls, [line for line in lines if line.session_id == conversation_id]


async def test_a_call_in_flight_when_the_turn_ends_is_not_booked(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    registry: Any,  # noqa: F811
    supplier: Any,  # noqa: F811
    runner_http: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The lease is held at the start of the call and again where the call is booked: the connector is awaited
    with no connection held, so the answer (or a lapse) can land meanwhile. Such a call books nothing and the
    runner is told `lease_lost`; the same call with the lease kept is booked."""
    from tranibor_api.services import broker

    await _supplier(client)
    await _agent(client, mcp_servers=[{"connector": "fournisseur", "tools": ["suivi_*"]}])
    conversation = await _open("northwind", admin)
    url = f"{INTERNAL}/{conversation}/tools/fournisseur__suivi_commande"
    body = {"arguments": {"numero": "42"}}
    real_call = broker.call
    in_flight: list[Any] = []

    async def call_then_end(*args: Any, **kwargs: Any) -> Any:
        outcome = await real_call(*args, **kwargs)
        for change in in_flight:
            await change()
        return outcome

    monkeypatch.setattr(broker, "call", call_then_end)

    await _turn_state(conversation, turns=2)
    kept = await runner_http.post(url, json=body, headers=_turn_token(conversation, 2))
    assert kept.status_code == 200, kept.text
    assert (await _booked_calls(conversation))[0] == 1, "a call whose lease holds is booked"

    for label, after in (
        ("answered", lambda: _turn_state(conversation, turns=2, lease=None)),
        ("lapsed", lambda: _turn_state(conversation, turns=2, lease=timedelta(seconds=-1))),
        ("taken over", lambda: _turn_state(conversation, turns=3)),
    ):
        await _turn_state(conversation, turns=2)
        in_flight[:] = [after]
        late = await runner_http.post(url, json=body, headers=_turn_token(conversation, 2))
        assert late.status_code == 409 and late.json()["code"] == "lease_lost", f"{label}: {late.text}"
        calls, lines = await _booked_calls(conversation)
        assert calls == 1 and len(lines) == 1, f"{label}: the call of a turn that is over is not booked"

    # A pod's call is not a turn's: nothing of its lease applies.
    assert supplier.calls, "the connector was reached"
