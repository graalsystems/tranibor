# SPDX-License-Identifier: Apache-2.0
"""A discussion turn's spend is read back once the gateway has written it (ADR 0289).

LiteLLM writes a call's spend to its database in batches, a little after the call: a read right after the
turn found nothing and booked zero tokens. The settlement now reads again, with a pause, off the request,
and revokes the key after the readback; at the timeout it books what the loop measured, marked `estimated`.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
import structlog.testing
from httpx import AsyncClient
from sqlalchemy import select

from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_turns import _opened, _person, _ready, _turn
from .kits.conversations import _record
from .test_agent_sessions import Upstream, upstream  # noqa: F401


async def _ledger(conversation: str) -> list[Any]:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (await session.execute(select(CostLedger).where(CostLedger.session_id == conversation))).scalars()
        )


async def _ended(conversation: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.payload).where(
                AgentSessionEvent.session_id == conversation, AgentSessionEvent.type == "turn.ended"
            )
        )
        return [dict(row) for row in rows.scalars()]


async def _settled() -> None:
    from tranibor_api.services.conversations import _SETTLING

    await asyncio.wait_for(asyncio.gather(*list(_SETTLING)), 10)


async def _read_again(upstream: Upstream, times: int) -> None:
    """Waits until the turn's spend was read `times` times."""
    async with asyncio.timeout(30):
        while max(upstream.gateway.spend_reads.values(), default=0) < times:
            await asyncio.sleep(0.01)


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "turn_spend_readback_step_s", 0.05)
    monkeypatch.setattr(get_settings(), "turn_spend_readback_timeout_s", 3.0)


async def _discussion(client: AsyncClient, app: Any) -> tuple[AsyncClient, str]:
    person = await _person(client, app)
    await _ready(client)
    return person, await _opened(person)


async def test_a_spend_the_gateway_writes_late_is_booked_once_it_shows_and_the_answer_does_not_wait(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
    quick: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import get_settings

    # The gateway writes when the test says so, not after a number of reads: they go on while the test looks.
    monkeypatch.setattr(get_settings(), "turn_spend_readback_timeout_s", 60.0)
    person, conversation = await _discussion(client, app)
    upstream.gateway.spend_delay_reads = 10**6
    with structlog.testing.capture_logs() as logs:
        answer = await _turn(person, conversation)
        assert answer.status_code == 200 and answer.json()["status"] == "completed", answer.text
        assert await _ledger(conversation) == [], "the answer came back before the booking"
        assert upstream.gateway.revoked == [], "the key is not revoked before the readback"
        await _read_again(upstream, 3)
        upstream.gateway.spend_delay_reads = 0
        await _settled()
    (line,) = await _ledger(conversation)
    assert (line.tokens_in, line.tokens_out) == (upstream.tokens_in, upstream.tokens_out), "the real tokens"
    assert line.cost_usd > 0
    assert len(upstream.gateway.revoked) == 1, "the key is revoked after the readback"
    (ended,) = await _ended(conversation)
    assert "estimated" not in ended
    (cache,) = [entry for entry in logs if entry["event"] == "conversation.prompt_cache"]
    assert cache["prompt_tokens"] == upstream.tokens_in, "the log line carries the booked numbers"
    assert (await _record(conversation)).cost_usd == pytest.approx(line.cost_usd)


async def test_a_spend_that_never_shows_books_what_the_loop_measured_marked_estimated(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
    quick: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "turn_spend_readback_timeout_s", 0.3)
    person, conversation = await _discussion(client, app)
    upstream.gateway.spend_delay_reads = 10**6
    upstream.model.usage = {"prompt_tokens": 10, "completion_tokens": 5, "cache_read_input_tokens": 4}
    with structlog.testing.capture_logs() as logs:
        assert (await _turn(person, conversation)).status_code == 200
        await _settled()
    (line,) = await _ledger(conversation)
    assert (line.tokens_in, line.tokens_out) == (10, 5), "the model's own usage, summed over the turn's calls"
    assert line.tokens_cached == 4, "the provider's cache read the loop saw"
    (ended,) = await _ended(conversation)
    assert ended["estimated"] is True
    assert [e for e in logs if e["event"] == "conversation.spend_estimated"]
    assert len(upstream.gateway.revoked) == 1


async def test_a_spend_already_written_is_booked_before_the_answer_with_no_wait(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
) -> None:
    person, conversation = await _discussion(client, app)
    assert (await _turn(person, conversation)).status_code == 200
    (line,) = await _ledger(conversation)
    assert line.tokens_in == upstream.tokens_in
    assert len(upstream.gateway.revoked) == 1


async def test_a_settlement_retried_books_the_turn_once(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
    quick: None,
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversations import _settle_turn

    person, conversation = await _discussion(client, app)
    assert (await _turn(person, conversation)).status_code == 200
    (key_id,) = list(upstream.gateway.spends)
    async with session_scope(orgs="*") as session:
        record = await _record_in(session, conversation)
        await _settle_turn(session, record, upstream.gateway, key_id, 1)  # the same turn, again
    await _settled()
    assert len(await _ledger(conversation)) == 1
    assert len(await _ended(conversation)) == 1


async def _record_in(session: Any, conversation: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord

    record = await session.get(AgentSessionRecord, conversation)
    assert record is not None
    return record
