"""A person sees what their lent subscription was used for, and keeps a part of it (S89-94, ADR 0304 §2-§3).

The plan's windows come through the run's own door (`POST /internal/runs/{id}/events`), as its runner
journaled them, and are kept on the account its run used: only a run on the platform, on its work owner's lent
token, and only while that token is the one the run started with. The tokens are the ledger's, summed over the
person's own such runs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core.subscription_usage import MODEL_USAGE_EVENT, PLAN_USAGE_EVENT

from .agent_scopes_kit import add_member, as_user
from .kits.closed_runs import a_run, token_of
from .kits.lent_subscriptions import (
    ADMIN,
    CAROL,
    CAROLS,
    ME,
    NORTHWIND,
    NOTHING_USED,
    SECOND,
    choose,
    ids_of,
    lend,
    lending,  # noqa: F401  (a fixture)
    mine,
    sealed_store,  # noqa: F401  (a fixture)
    withdraw,
)

RUNS = "/api/v1/internal/runs"
pytestmark = pytest.mark.usefixtures("admin", "sealed_store", "lending")


def _in(**delta: int) -> datetime:
    return datetime.now(UTC).replace(microsecond=0) + timedelta(**delta)


def _windows(**windows: tuple[Any, datetime]) -> dict[str, Any]:
    return {
        "windows": {
            name: {"used": used, "resets_at": resets_at.isoformat()}
            for name, (used, resets_at) in windows.items()
        }
    }


async def _run(project: dict[str, Any], user_id: str, **columns: Any) -> str:
    """A run on the platform, on that person's lent subscription, started now."""
    placed: dict[str, Any] = {
        "backend": "claude-code",
        "executed_at": "platform",
        "credential": "subscription",
        "work_owner_user_id": user_id,
        "started_at": datetime.now(UTC) + timedelta(seconds=1),
    }
    return await a_run(project, **{**placed, **columns})


async def _told(client: AsyncClient, run_id: str, *lines: Any, seq: int = 1) -> None:
    events = [{"seq": seq + at, "type": PLAN_USAGE_EVENT, "payload": line} for at, line in enumerate(lines)]
    answer = await client.post(f"{RUNS}/{run_id}/events", headers=token_of(run_id), json={"events": events})
    assert answer.status_code in {200, 202, 204}, answer.text


async def _usage(client: AsyncClient) -> dict[str, Any]:
    [item] = (await mine(client)).json()["items"]
    usage: dict[str, Any] = item["usage"]
    return usage


async def _seen(client: AsyncClient) -> dict[str, float]:
    return {window["window"]: window["used_percent"] for window in (await _usage(client))["windows"]}


async def test_the_person_sees_how_full_their_plan_is_and_when_each_window_is_reset(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    assert (await lend(client)).status_code == 200
    _, user_id = await ids_of(ADMIN)
    run_id = await _run(project, user_id)
    evening, sunday = _in(hours=4), _in(days=3)
    await _told(client, run_id, _windows(five_hour=(0.2, evening)), _windows(five_hour=(0.31, evening)))
    await _told(client, run_id, _windows(seven_day=(0.4512, sunday)), seq=10)

    usage = await _usage(client)
    assert [(w["window"], w["used_percent"]) for w in usage["windows"]] == [
        ("five_hour", 31.0),
        ("seven_day", 45.1),
    ], "the last word on each; one that an answer does not name is kept"
    assert [datetime.fromisoformat(w["resets_at"]) for w in usage["windows"]] == [evening, sunday]
    assert datetime.fromisoformat(usage["measured_at"]) > _in(minutes=-1)


async def test_a_window_past_its_reset_is_shown_empty_and_one_said_to_last_for_ever_is_not_kept(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    assert (await lend(client)).status_code == 200
    _, user_id = await ids_of(ADMIN)
    run_id = await _run(project, user_id)
    await _told(client, run_id, _windows(five_hour=(0.9, _in(seconds=-1)), seven_day=(1.0, _in(days=400))))
    assert await _seen(client) == {"five_hour": 0.0}


@pytest.mark.parametrize(
    "elsewhere",
    [
        {"credential": "gateway"},
        {"executed_at": "outpost:op-1"},
        {"backend": "codex"},
        {"work_owner_user_id": None},
        {"started_at": datetime(2020, 1, 1, tzinfo=UTC)},
    ],
    ids=["on-the-gateway", "on-their-own-runner", "another-provider", "nobody-s", "before-the-token"],
)
async def test_only_a_run_on_the_lent_token_itself_says_anything_of_it(
    client: AsyncClient, project: dict[str, Any], elsewhere: dict[str, Any]
) -> None:
    """Their own runner may be signed in to another account; a token replaced since the run started too."""
    assert (await lend(client)).status_code == 200
    _, user_id = await ids_of(ADMIN)
    await _told(client, await _run(project, user_id, **elsewhere), _windows(seven_day=(0.99, _in(days=3))))
    assert await _usage(client) == NOTHING_USED


async def test_a_teammate_s_run_says_nothing_of_another_person_s_account(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    assert (await lend(client)).status_code == 200
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await lend(client, CAROLS)).status_code == 200
    _, carol_id = await ids_of(CAROL)
    await _told(client, await _run(project, carol_id), _windows(seven_day=(0.7, _in(days=3))))
    assert await _seen(client) == {"seven_day": 70.0}
    await as_user(client, ADMIN)
    assert await _seen(client) == {}


async def test_what_is_known_of_the_plan_goes_with_the_token(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    assert (await lend(client)).status_code == 200
    _, user_id = await ids_of(ADMIN)
    await _told(client, await _run(project, user_id), _windows(seven_day=(0.7, _in(days=3))))
    chosen = await choose(client, serves="all", reserve_percent=20)
    assert chosen.json()["choice"]["reserve_percent"] == 20
    assert await _seen(client) == {"seven_day": 70.0}, "another choice is the same account"

    replaced = await lend(client, SECOND)
    assert replaced.json()["usage"] == NOTHING_USED, "another account, perhaps"
    assert replaced.json()["choice"]["reserve_percent"] == 20
    assert (await withdraw(client)).status_code == 204
    assert (await lend(client)).json()["choice"]["reserve_percent"] == 0


async def test_placement_reads_the_reserve_and_the_windows(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import lent_subscriptions as service

    lent = {"value": SECOND, "choice": {"serves": "all", "reserve_percent": 30}}
    assert (await client.put(f"{ME}/anthropic", params=NORTHWIND, json=lent)).status_code == 200
    org_id, user_id = await ids_of(ADMIN)

    async def reserved() -> bool:
        async with session_scope(orgs=ALL_ORGS) as session:
            [choice] = (await service.lent_choices(session, org_id, user_id)).values()
        return choice.reserved(datetime.now(UTC)) is not None

    run_id = await _run(project, user_id)
    sunday = _in(days=3)
    await _told(client, run_id, _windows(seven_day=(0.69, sunday)))
    assert not await reserved() and (await _usage(client))["reserved_until"] is None
    await _told(client, run_id, _windows(seven_day=(0.7, sunday)), seq=2)
    assert await reserved()
    assert datetime.fromisoformat((await _usage(client))["reserved_until"]) == sunday, (
        "and its person is told"
    )


async def test_the_last_week_s_tokens_are_those_of_the_person_s_own_lent_runs(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    assert (await lend(client)).status_code == 200
    _, user_id = await ids_of(ADMIN)
    await add_member(client, CAROL, "contributor")
    _, carol_id = await ids_of(CAROL)

    async def booked(run_id: str, *, kind: str = "subscription", days_ago: int = 0) -> None:
        async with session_scope(orgs="*") as session:
            session.add(
                CostLedger(
                    project_id=project["id"],
                    run_id=run_id,
                    kind=kind,
                    tokens_in=1000,
                    tokens_out=200,
                    tokens_cached=700,
                    cost_usd=0,
                    cost_eur=0,
                    ts=datetime.now(UTC) - timedelta(days=days_ago),
                )
            )

    await booked(await _run(project, user_id))
    await booked(await _run(project, user_id), days_ago=6)
    await booked(await _run(project, user_id), days_ago=8)
    await booked(await _run(project, carol_id))
    await booked(await _run(project, user_id, executed_at="outpost:op-1"))
    await booked(await _run(project, user_id, credential="gateway"), kind="llm")

    usage = await _usage(client)
    assert (usage["days"], usage["runs"]) == (7, 2)
    assert (usage["tokens_in"], usage["tokens_out"], usage["tokens_cached"]) == (2000, 400, 1400)


async def test_the_journal_the_project_reads_keeps_the_tokens_and_not_the_plan_s_windows(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    assert (await lend(client)).status_code == 200
    _, user_id = await ids_of(ADMIN)
    run_id = await _run(project, user_id)
    tokens = {"models": {"claude-sonnet-5-5": {"tokens_in": 4}}}
    events = [{"seq": 1, "type": MODEL_USAGE_EVENT, "payload": tokens}]
    await client.post(f"{RUNS}/{run_id}/events", headers=token_of(run_id), json={"events": events})
    await _told(client, run_id, {"windows": "forged"}, _windows(seven_day=(0.4242, _in(days=3))), seq=2)
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(RunEvent).where(RunEvent.run_id == run_id))).scalars().all()
    assert [(row.seq, row.type, row.payload) for row in sorted(rows, key=lambda row: row.seq)] == [
        (1, MODEL_USAGE_EVENT, tokens),
        (2, PLAN_USAGE_EVENT, {}),
        (3, PLAN_USAGE_EVENT, {}),
    ]
    assert await _seen(client) == {"seven_day": 42.4}, "its owner's account has it"
