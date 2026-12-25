# SPDX-License-Identifier: Apache-2.0
"""S102-28: a discussion shows what it has left to spend, read by the code that refuses its turn.

Found in production: a person building a tool with Ask in one long discussion had spent 3.85 $ of its 5 $
without the discussion ever saying so, and the next long turns would have been refused mid-work. The
conversation (`GET /me/conversations/{id}`) now carries `budget`: what the discussion spent against its cap,
and the person's month on the installation against theirs. Each figure comes from the pieces the turn is
checked with (`conversation_cap`, `caps_of`, `person_month`), so a discussion shown at its cap is the one
whose turn is refused, and the refusal names that cap (`cap`), so the console says what to do.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_rights import AUDIENCE, ME, _as, _budget, _member, _open, _ready, _record, _turn
from .test_agent_sessions import Upstream, upstream  # noqa: F401


async def _book(conversation: str, usd: float, *, at: Any = None, user_id: str | None = None) -> None:
    """A ledger line of the conversation's installation, as a settled turn books it (by default its person's,
    now), and the conversation's own spend when it is the person's."""
    from tranibor_api.db.models import AgentSessionRecord, CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        session.add(
            CostLedger(
                project_id=record.project_id,
                org_id=record.org_id,
                kind="model",
                cost_usd=usd,
                ts=at or utcnow(),
                installation_id=record.installation_id,
                user_id=user_id or record.user_id,
                session_id=record.id,
            )
        )
        if user_id is None and at is None:
            record.cost_usd = record.cost_usd + usd


async def _budget_of(person: AsyncClient, conversation: str) -> dict[str, Any]:
    read = await person.get(f"{ME}/conversations/{conversation}")
    assert read.status_code == 200, read.text
    return dict(read.json()["budget"])


async def test_a_discussion_shows_its_spend_and_the_persons_month_against_their_caps(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
) -> None:
    from tranibor_api.services.budgets import start_of_month

    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _member(client, "other@northwind.dev", [AUDIENCE])
    await _ready(client)
    await _budget(client, per_conversation_usd=3, per_user_month_usd=40)
    reader = await _as(app, "reader@northwind.dev")
    conversation = await _open(reader)
    assert await _budget_of(reader, conversation) == {
        "conversation_spent_usd": 0.0,
        "conversation_cap_usd": 3.0,
        "month_spent_usd": 0.0,
        "month_cap_usd": 40.0,
        "extension_usd": 3.0,
    }

    await _book(conversation, 1.25)
    # The month is the person's, from the first of the month (UTC): the last second of the month before, and
    # another person's turn on the same assistant, are not theirs.
    await _book(conversation, 7.0, at=start_of_month() - timedelta(seconds=1))
    await _book(conversation, 0.5, at=start_of_month())
    other = await _as(app, "other@northwind.dev")
    await _book(conversation, 2.0, user_id=(await _record(await _open(other))).user_id)
    budget = await _budget_of(reader, conversation)
    assert budget["conversation_spent_usd"] == pytest.approx(1.25)
    assert budget["conversation_cap_usd"] == 3.0
    assert budget["month_spent_usd"] == pytest.approx(1.75), "this month's lines, the person's alone"
    assert budget["month_cap_usd"] == 40.0

    # The installation's cap lowered after the opening binds the next turn, so it is the one shown.
    await _budget(client, per_conversation_usd=2, per_user_month_usd=40)
    assert (await _budget_of(reader, conversation))["conversation_cap_usd"] == 2.0
    # The list does not read the ledger for each row: the budget is on one conversation.
    (listed, *_) = (await reader.get(f"{ME}/conversations")).json()["items"]
    assert "budget" not in listed


async def test_a_discussion_of_an_installation_without_caps_shows_the_default_and_no_month(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import assistants
    from tranibor_api.services.conversations import DEFAULT_CONVERSATION_USD

    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    declared = assistants.manifest

    async def uncapped(session: Any, row: Any) -> Any:
        document = await declared(session, row)
        return {**document, "policy": {**document["policy"], "budget": {}}} if document else document

    monkeypatch.setattr(assistants, "manifest", uncapped)
    reader = await _as(app, "reader@northwind.dev")
    conversation = await _open(reader)
    await _book(conversation, 0.75)
    # A discussion is never uncapped: its turn checks the platform's default, so the default is shown.
    assert await _budget_of(reader, conversation) == {
        "conversation_spent_usd": pytest.approx(0.75),
        "conversation_cap_usd": DEFAULT_CONVERSATION_USD,
        "month_spent_usd": None,
        "month_cap_usd": None,
        "extension_usd": DEFAULT_CONVERSATION_USD,
    }


async def test_the_cap_the_discussion_shows_reached_is_the_one_its_refused_turn_names(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
) -> None:
    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    await _budget(client, per_conversation_usd=3, per_user_month_usd=40)
    reader = await _as(app, "reader@northwind.dev")

    # The person's month: shown spent, and the turn refused naming it, before the model.
    first = await _open(reader)
    await _book(first, 2.0)
    # The overrides are replaced whole: the discussion's cap is given again.
    await _budget(client, per_conversation_usd=3, per_user_month_usd=2.005)
    budget = await _budget_of(reader, first)
    assert budget["month_cap_usd"] - budget["month_spent_usd"] < 0.01
    refused = await _turn(reader, first)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "budget_exhausted" and refused.json()["cap"] == "person_month"

    # The discussion's own: shown spent, and the turn refused naming it.
    await _budget(client, per_conversation_usd=3, per_user_month_usd=40)
    second = await _open(reader)
    await _book(second, 3.0)
    budget = await _budget_of(reader, second)
    assert budget["conversation_spent_usd"] == budget["conversation_cap_usd"] == 3.0
    refused = await _turn(reader, second)
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "budget_exhausted" and refused.json()["cap"] == "conversation"
    assert upstream.model.requests == [], "both refused before the model"

    # Streamed, the refusal is an `error` event that names the cap too.
    streamed = await reader.post(
        f"{ME}/conversations/{second}/messages", json={"input": "Hello", "stream": True}
    )
    assert streamed.status_code == 200, streamed.text
    assert '"code": "budget_exhausted"' in streamed.text and '"cap": "conversation"' in streamed.text


async def _extend(person: AsyncClient, conversation: str, seen: float) -> Any:
    return await person.post(f"{ME}/conversations/{conversation}/extend", json={"seen_cap_usd": seen})


async def test_a_person_extends_a_spent_discussion_and_its_next_turn_runs(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
) -> None:
    """S102-29: the discussion goes on with its history instead of a new one, one step at a time."""
    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _member(client, "other@northwind.dev", [AUDIENCE])
    await _ready(client)
    await _budget(client, per_conversation_usd=3, per_user_month_usd=40)
    reader = await _as(app, "reader@northwind.dev")
    conversation = await _open(reader)
    await _book(conversation, 3.0)
    assert (await _turn(reader, conversation)).status_code == 409
    assert (await _budget_of(reader, conversation))["extension_usd"] == 3.0

    # Another member of the audience does not find it.
    other = await _as(app, "other@northwind.dev")
    assert (await _extend(other, conversation, 3.0)).status_code == 404

    extended = await _extend(reader, conversation, 3.0)
    assert extended.status_code == 200, extended.text
    assert extended.json()["budget"]["conversation_cap_usd"] == 6.0
    # The same gesture sent twice (a double click) adds once.
    again = await _extend(reader, conversation, 3.0)
    assert again.status_code == 200 and again.json()["budget"]["conversation_cap_usd"] == 6.0

    turn = await _turn(reader, conversation)
    assert turn.status_code == 200, turn.text
    assert upstream.model.requests, "the turn reached the model"

    # The extension is the discussion's: the installation's cap, lowered, still counts below it.
    await _budget(client, per_conversation_usd=2, per_user_month_usd=40)
    assert (await _budget_of(reader, conversation))["conversation_cap_usd"] == 5.0


async def test_extending_a_discussion_never_goes_past_the_persons_month(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    upstream: Upstream,
) -> None:
    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    await _budget(client, per_conversation_usd=3, per_user_month_usd=4)
    reader = await _as(app, "reader@northwind.dev")
    conversation = await _open(reader)
    await _book(conversation, 3.0)
    assert (await _extend(reader, conversation, 3.0)).status_code == 200
    await _book(conversation, 1.0)

    # The discussion has room, the month has none: the turn is refused, and extending is no longer offered.
    budget = await _budget_of(reader, conversation)
    assert budget["conversation_cap_usd"] == 6.0 and budget["extension_usd"] is None
    refused = await _turn(reader, conversation)
    assert refused.status_code == 409 and refused.json()["cap"] == "person_month"
    refused = await _extend(reader, conversation, 6.0)
    assert refused.status_code == 409 and refused.json()["cap"] == "person_month"
    assert (await _budget_of(reader, conversation))["conversation_cap_usd"] == 6.0
    assert upstream.model.requests == []


async def test_an_extension_is_in_the_audit(client: AsyncClient, org: str, app: Any, offline: Path) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    await _budget(client, per_conversation_usd=3, per_user_month_usd=40)
    reader = await _as(app, "reader@northwind.dev")
    conversation = await _open(reader)
    assert (await _extend(reader, conversation, 3.0)).status_code == 200
    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(select(AuditLog).where(AuditLog.action == "conversation.extend"))
        ).scalars()
        (row,) = list(rows)
    assert row.target_id == conversation
