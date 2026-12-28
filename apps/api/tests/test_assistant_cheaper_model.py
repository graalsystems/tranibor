# SPDX-License-Identifier: Apache-2.0
"""From 80 % of an installation's month, its discussions answer with the organisation's cheap tier, when the
installation asks for it (ADR 0389): off by default, through the path a person's choice takes, never over
their choice, and never past 100 %."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select
from tranibor_core import utcnow

from .conftest import without_postgres
from .kits.assistant_install import ORG, offline  # noqa: F401
from .kits.assistant_rights import AUDIENCE, _as, _member, _open, _ready, _turn
from .kits.assistant_tasks import _installation_id, as_admin
from .kits.conversations import ME, _record
from .kits.data_reach import ATTESTED, attest, policy
from .kits.discussion_images import image, upload, vision
from .kits.on_postgres import on_postgres  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

SLUG = "investment-assistant"
STANDARD, CHEAP, STRONG = "platform/standard", "platform/cheap", "platform/strong"
#: A share of the cap of `_month_at`, spent.
NEAR, BELOW = 0.85, 0.79
CAP = 10.0


async def _settings(admin: AsyncClient, *, on: bool | None = True, cap: float = CAP) -> None:
    await as_admin(admin)
    overrides: dict[str, Any] = {"budget": {"per_installation_month_usd": cap}}
    if on is not None:
        overrides["cheaper_model_near_cap"] = on
    changed = await admin.patch(f"{ORG}/assistants/{SLUG}", json={"policy_overrides": overrides})
    assert changed.status_code == 200, changed.text


async def _month_at(usd: float) -> None:
    """The installation's month is `usd`: its ledger lines replaced by one."""
    from tranibor_api.db.models import AssistantInstallation, CostLedger
    from tranibor_api.db.session import session_scope

    installation = await _installation_id()
    async with session_scope(orgs="*") as session:
        row = await session.get(AssistantInstallation, installation)
        assert row is not None
        await session.execute(delete(CostLedger).where(CostLedger.installation_id == installation))
        session.add(
            CostLedger(org_id=row.org_id, kind="model", cost_usd=usd, ts=utcnow(), installation_id=row.id)
        )


@pytest.fixture
async def reader(client: AsyncClient, org: str, app: Any, offline: Path, upstream: Upstream) -> Any:
    await _member(client, "reader@northwind.dev", [AUDIENCE])
    await _ready(client)
    for n in range(12):
        upstream.model.say(f"Answer {n}.")
    return await _as(app, "reader@northwind.dev")


def _called(upstream: Upstream) -> list[str]:
    return [body["model"] for _, body in upstream.model.requests if not (body.get("metadata") or {})]


async def _answered_by(person: AsyncClient, conversation: str, upstream: Upstream) -> str:
    answer = await _turn(person, conversation)
    assert answer.status_code == 200, answer.text
    model = str(answer.json()["model"])
    assert _called(upstream)[-1] == model, "the answer names the model the gateway was called with"
    return model


async def _budget_of(person: AsyncClient, conversation: str) -> dict[str, Any]:
    return dict((await person.get(f"{ME}/{conversation}")).json()["budget"])


async def _payloads(conversation: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.payload)
            .where(AgentSessionEvent.session_id == conversation, AgentSessionEvent.type == "turn.started")
            .order_by(AgentSessionEvent.seq)
        )
        return [dict(p or {}) for p in rows.scalars()]


async def _booked(conversation: str) -> list[str]:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(CostLedger.model)
            .where(CostLedger.session_id == conversation, CostLedger.kind == "model")
            .order_by(CostLedger.ts)
        )
        return [str(m) for m in rows.scalars()]


@pytest.mark.parametrize("setting", [None, False])
async def test_it_is_off_unless_the_installation_asks(
    client: AsyncClient, reader: Any, upstream: Upstream, setting: bool | None
) -> None:
    await _settings(client, on=setting)
    await _month_at(NEAR * CAP)
    conversation = await _open(reader)
    assert await _answered_by(reader, conversation, upstream) == STANDARD


async def test_from_80_percent_the_cheap_tier_answers_and_the_next_month_goes_back(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    conversation = await _open(reader)
    await _month_at(BELOW * CAP)
    assert await _answered_by(reader, conversation, upstream) == STANDARD
    assert "reduced_model" not in await _budget_of(reader, conversation)

    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    budget = await _budget_of(reader, conversation)
    assert (budget["reduced_model"], budget["reduced_from"]) == (CHEAP, STANDARD)
    assert (await _booked(conversation))[-1] == CHEAP, "the ledger books what answered"
    assert (await _payloads(conversation))[-1]["reduced_from"] == STANDARD
    record = await _record(conversation)
    assert (record.model, record.reduced_from, record.model_choice) == (CHEAP, STANDARD, None)
    # A second turn under the same month keeps the way back.
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    assert (await _record(conversation)).reduced_from == STANDARD

    await _month_at(0.0)  # the month turned over
    assert "reduced_model" not in await _budget_of(reader, conversation), "said only while it holds"
    assert await _answered_by(reader, conversation, upstream) == STANDARD
    assert (await _record(conversation)).reduced_from is None


async def test_the_persons_choice_is_kept_and_comes_back(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    conversation = await _open(reader)
    chosen = await reader.patch(f"{ME}/{conversation}", json={"model": STRONG})
    assert chosen.status_code == 200, chosen.text
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    assert (await _record(conversation)).model_choice == STRONG
    await _settings(client, on=False)  # switched off: the next turn is the choice's again
    assert await _answered_by(reader, conversation, upstream) == STRONG


async def test_a_model_chosen_while_reduced_is_the_one_to_go_back_to(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    chosen = await reader.patch(f"{ME}/{conversation}", json={"model": STRONG})
    assert chosen.status_code == 200, chosen.text
    assert (await _record(conversation)).reduced_from is None
    await _month_at(0.0)
    assert await _answered_by(reader, conversation, upstream) == STRONG


async def test_at_100_percent_the_turn_is_still_refused(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    conversation = await _open(reader)
    await _month_at(CAP)
    refused = await _turn(reader, conversation)
    assert refused.status_code == 409 and refused.json()["cap"] == "installation_month", refused.text
    assert _called(upstream) == []


def _priced(upstream: Upstream, name: str, price_in: float | None, price_out: float | None) -> None:
    upstream.gateway.models = [
        m.model_copy(update={"input_cost_per_1k": price_in, "output_cost_per_1k": price_out})
        if m.model_name == name
        else m
        for m in upstream.gateway.models
    ]


@pytest.mark.parametrize(
    ("price_in", "price_out"),
    [(0.003, 0.015), (0.001, 0.02), (None, None)],
    ids=["the same price", "cheaper in and dearer out", "no price known"],
)
async def test_a_tier_not_known_to_cost_less_changes_nothing(
    client: AsyncClient, reader: Any, upstream: Upstream, price_in: float | None, price_out: float | None
) -> None:
    _priced(upstream, CHEAP, price_in, price_out)  # the discussion's model costs 0.003 and 0.015
    await _settings(client)
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == STANDARD
    assert (await _record(conversation)).reduced_from is None


async def test_a_cheap_tier_the_rules_refuse_is_never_used(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    denied = await client.put(
        f"{ORG}/policy-ceiling", json={"ceiling": {"permissions": {"deny": [f"model({CHEAP})"]}}}
    )
    assert denied.status_code == 200, denied.text
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == STANDARD


async def test_a_cheap_tier_the_catalogue_disabled_is_never_used(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    assert (await client.post(f"{ORG}/models/sync")).status_code == 200
    rows = (await client.get(f"{ORG}/models")).json()["entries"]
    cheap = next(r for r in rows if r["model_name"] == CHEAP)
    assert (await client.patch(f"{ORG}/models/{cheap['id']}", json={"enabled": False})).status_code == 200
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == STANDARD


async def test_a_cheap_tier_that_may_not_see_the_data_is_never_used(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    await attest(STANDARD, ATTESTED)  # the cheap one states nothing of its data handling
    await policy(client, "enforce", "secret")
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == STANDARD
    await attest(CHEAP, ATTESTED)
    assert await _answered_by(reader, conversation, upstream) == CHEAP


@pytest.mark.parametrize("cheap_reads", [False, True])
async def test_a_discussion_with_an_image_moves_only_to_a_model_that_reads_it(
    client: AsyncClient, reader: Any, upstream: Upstream, cheap_reads: bool
) -> None:
    await vision(STANDARD, True)
    await vision(CHEAP, cheap_reads)
    upstream.gateway.models = [
        m.model_copy(update={"supports_vision": cheap_reads if m.model_name == CHEAP else True})
        for m in upstream.gateway.models
    ]
    await _settings(client)
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    sent = await upload(reader, conversation, "shot.png", image("PNG"))
    assert sent.status_code == 201, sent.text
    files = [f["id"] for f in sent.json()["items"]]
    said = {"input": "What is this?", "files": files}
    answer = await reader.post(f"{ME}/{conversation}/messages", json=said)
    assert answer.status_code == 200, answer.text
    expected = CHEAP if cheap_reads else STANDARD
    assert answer.json()["model"] == expected
    # The history holds the image: the next turn, without one, is held to the same.
    assert await _answered_by(reader, conversation, upstream) == expected
    # And a message with an image is judged on the discussion's own model, not the reduced one.
    again = await reader.post(f"{ME}/{conversation}/messages", json=said)
    assert again.status_code == 200, again.text


async def test_an_image_is_not_refused_because_the_last_turn_was_reduced(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await vision(STANDARD, True)
    await vision(CHEAP, False)
    upstream.gateway.models = [
        m.model_copy(update={"supports_vision": m.model_name != CHEAP}) for m in upstream.gateway.models
    ]
    await _settings(client)
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    sent = await upload(reader, conversation, "shot.png", image("PNG"))
    said = {"input": "What is this?", "files": [f["id"] for f in sent.json()["items"]]}
    answer = await reader.post(f"{ME}/{conversation}/messages", json=said)
    assert answer.status_code == 200, answer.text
    assert answer.json()["model"] == STANDARD


async def test_the_effort_is_written_for_the_model_that_answers(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    upstream.gateway.models = [
        m.model_copy(update={"supports_reasoning": m.model_name != CHEAP}) for m in upstream.gateway.models
    ]
    await _settings(client)
    conversation = await _open(reader)
    assert (await reader.patch(f"{ME}/{conversation}", json={"effort": "high"})).status_code == 200
    assert await _answered_by(reader, conversation, upstream) == STANDARD
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    sent = [b.get("reasoning_effort") for _, b in upstream.model.requests if not (b.get("metadata") or {})]
    assert sent == ["high", None]


async def _window(client: AsyncClient, name: str, tokens: int | None) -> None:
    """The organisation's catalogue, read from the gateway, states `tokens` as the input window of `name`."""
    from tranibor_api.db.models import ModelCatalogueRow
    from tranibor_api.db.session import session_scope

    await as_admin(client)
    assert (await client.post(f"{ORG}/models/sync")).status_code == 200
    async with session_scope(orgs="*") as session:
        rows = await session.execute(select(ModelCatalogueRow).where(ModelCatalogueRow.model_name == name))
        row = rows.scalars().one()
        row.gateway_facts = {**(row.gateway_facts or {}), "max_input_tokens": tokens}


#: The others have 200,000: their history is whole up to 48,000 tokens; 20,000 allow 10,000, unknown 6,000.
@pytest.mark.parametrize(
    ("window", "expected"), [(20_000, STANDARD), (None, STANDARD), (200_000, CHEAP)], ids=str
)
async def test_a_history_the_cheap_tier_would_compress_keeps_its_model(
    client: AsyncClient, reader: Any, upstream: Upstream, window: int | None, expected: str
) -> None:
    await _settings(client)
    await _window(client, CHEAP, window)
    conversation = await _open(reader)
    for n in range(6):  # past the turns a compression always keeps
        said = await _turn(reader, conversation, f"Part {n} " + "x" * 8_000)
        assert said.status_code == 200, said.text
    before = (await _record(conversation)).messages
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == expected
    record = await _record(conversation)
    assert record.messages[: len(before)] == before, "nothing of the history was summarised"
    assert not record.archived_messages
    assert record.reduced_from == (STANDARD if expected == CHEAP else None)


async def test_a_short_history_moves_and_a_long_message_does_not(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    await _window(client, CHEAP, 20_000)
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    long = await _turn(reader, conversation, "x" * 41_000)  # counted with the history, before it is in it
    assert long.status_code == 200, long.text
    assert long.json()["model"] == STANDARD


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_it_holds_on_postgresql_under_row_level_security(
    client: AsyncClient, reader: Any, upstream: Upstream
) -> None:
    await _settings(client)
    conversation = await _open(reader)
    await _month_at(NEAR * CAP)
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    budget = await _budget_of(reader, conversation)
    assert (budget["reduced_model"], budget["reduced_from"]) == (CHEAP, STANDARD)
