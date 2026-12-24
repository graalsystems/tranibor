# SPDX-License-Identifier: Apache-2.0
"""A paid provider-route model the gateway counted at nothing raises a cost alert (#3593, ADR 0350).

The gateway prices a call by the provider's `usage.cost`, else by its own price map, else 0: for a model in
neither, the run key's budget is never consumed. The activity that settles the key's spend compares what the
gateway logged with the catalogue's price."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from tranibor_core import Spend, notice_events, utcnow

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

PAID = "openrouter/acme/paid"
PRICES = {"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002}
LOGGED = Spend(tokens_in=1_000, tokens_out=500, requests=2, models_used=[PAID])


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    from tranibor_orchestrator.activities import outcome

    seen: list[tuple[str, str]] = []

    async def record(session: Any, org_id: str, event: str, reference: str, **words: Any) -> bool:
        seen.append((event, reference))
        return True

    monkeypatch.setattr(outcome, "tell_organisation", record)
    return seen


async def _entry(setup: Fixture, name: str, facts: dict[str, Any]) -> None:
    from tranibor_api.db.models import ModelCatalogueRow, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        session.add(
            ModelCatalogueRow(
                org_id=project.org_id,
                model_name=name,
                display_name=name,
                source="gateway",
                enabled=True,
                allowed_roles=[],
                usages=["agent"],
                notes="",
                gateway_facts=facts,
            )
        )


async def _settle(setup: Fixture, model: str, spend: Spend) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.outcome import collect_spend

    key = await setup.adapters.gateway.mint_key({}, 5.0, 600, [model])
    setup.adapters.gateway.spends[key.key_id] = spend
    async with session_scope() as session:
        session.add(
            Run(
                id="run-zero",
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                model=model,
                status="running",
                gateway_key_id=key.key_id,
                started_at=utcnow(),
            )
        )
    payload = {"project_id": setup.project_id, "run_id": "run-zero"}
    await collect_spend(payload)
    await collect_spend(payload)  # Temporal replays an activity whose answer was lost (ADR 0008)


async def _alerts() -> list[dict[str, Any]]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import EventType

    async with session_scope() as session:
        rows = await session.execute(select(Event.payload).where(Event.type == EventType.COST_ALERT.value))
        return [dict(p) for p in rows.scalars() if p.get("reason") == "provider_zero_spend"]


async def test_a_paid_model_counted_at_nothing_is_said_once(
    setup: Fixture, told: list[tuple[str, str]]
) -> None:
    await _entry(setup, PAID, PRICES)
    await _settle(setup, PAID, LOGGED)
    [alert] = await _alerts()
    assert alert["model"] == PAID and alert["run_id"] == "run-zero"
    assert (alert["tokens_in"], alert["tokens_out"]) == (1_000, 500)
    assert alert["expected_usd"] == pytest.approx(0.002)
    assert told == [(notice_events.MODEL_ZERO_SPEND, "run-zero")]


async def test_the_notice_is_an_event_an_organisation_can_route() -> None:
    names = [event.name for event in notice_events.notice_events("organisation")]
    assert notice_events.MODEL_ZERO_SPEND in names


@pytest.mark.parametrize(
    ("model", "facts", "spend"),
    [
        (PAID, {"input_cost_per_1k": 0.0, "output_cost_per_1k": 0.0, "free": True}, LOGGED),
        (PAID, {}, LOGGED),
        ("platform/standard", PRICES, LOGGED),
        (PAID, PRICES, LOGGED.model_copy(update={"cost_usd": 0.002})),
        (PAID, PRICES, Spend()),
        (PAID, {"input_cost_per_1k": 0.0001, "output_cost_per_1k": 0.0001}, Spend(tokens_in=1, requests=1)),
    ],
    ids=["free", "unpriced", "not-a-provider-route", "counted", "no-tokens", "below-the-ledger"],
)
async def test_a_legitimate_zero_is_silent(
    setup: Fixture, told: list[tuple[str, str]], model: str, facts: dict[str, Any], spend: Spend
) -> None:
    await _entry(setup, model, facts)
    await _settle(setup, model, spend)
    assert await _alerts() == [] and told == []


async def test_a_check_that_fails_does_not_fail_the_run(
    setup: Fixture, told: list[tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import CostLedger, Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities import outcome

    def broken(*args: Any) -> Any:
        raise RuntimeError("no price today")

    monkeypatch.setattr(outcome, "price_from", broken)
    await _entry(setup, PAID, PRICES)
    await _settle(setup, PAID, LOGGED)
    async with session_scope() as session:
        run = await session.get(Run, "run-zero")
        assert run is not None and run.spend_collected
        line = (await session.execute(select(CostLedger).where(CostLedger.run_id == "run-zero"))).scalar_one()
        assert line.tokens_in == 1_000
    assert await _alerts() == []
