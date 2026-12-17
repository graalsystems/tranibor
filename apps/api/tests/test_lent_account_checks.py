"""A person asks whether the AI account they lent still answers (S89-96, ADR 0306).

The question is theirs alone, one at a time; its workflow carries two ids and no token; its pod speaks as
`check-{id}`, reaches its vendor's hosts and one route, and is heard once, for as long as the check is the
account's. What it learnt is kept as a run's would be."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core.account_check import LOST

from .agent_scopes_kit import add_member, as_user
from .kits.lent_subscriptions import (
    ADMIN,
    CAROL,
    CAROLS,
    ME,
    NORTHWIND,
    SECOND,
    TOKEN,
    ids_of,
    lend,
    lending,  # noqa: F401  (a fixture)
    mine,
    sealed_store,  # noqa: F401  (a fixture)
    switch_lending,
    withdraw,
)

INTERNAL = "/api/v1/internal"
pytestmark = pytest.mark.usefixtures("admin", "sealed_store", "lending")


@pytest.fixture
def temporal(app: Any) -> Any:
    from tranibor_api.temporal import get_temporal

    return get_temporal()


async def _check(client: AsyncClient, provider: str = "anthropic") -> Any:
    return await client.post(f"{ME}/{provider}/check", params=NORTHWIND)


def _asked(temporal: Any) -> list[tuple[str, dict[str, Any]]]:
    return [(id_, payload) for id_, payload in temporal.started.items() if id_.startswith("account-check-")]


async def _checking(client: AsyncClient, temporal: Any) -> str:
    """A check just asked for: the id its pod speaks with."""
    assert (await _check(client)).status_code == 202
    return f"check-{_asked(temporal)[-1][1]['check_id']}"


def _pod(run_id: str) -> dict[str, str]:
    from tranibor_api.security import mint_run_token

    token = mint_run_token(run_id, project_slug="x", work_item_key=run_id, ttl_minutes=5)
    return {"Authorization": f"Bearer {token}"}


async def _answer(client: AsyncClient, run_id: str, verdict: str, **windows: Any) -> Any:
    body = {"verdict": verdict, "windows": windows}
    return await client.post(f"{INTERNAL}/account-checks/{run_id}", headers=_pod(run_id), json=body)


async def _account(client: AsyncClient) -> dict[str, Any]:
    return dict((await mine(client)).json()["items"][0])


async def _row(**columns: Any) -> Any:
    """The administrator's account, with `columns` written first."""
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import ALL_ORGS, session_scope

    org_id, user_id = await ids_of(ADMIN)
    async with session_scope(orgs=ALL_ORGS) as session:
        row = (
            await session.execute(
                select(LentAccount).where(LentAccount.org_id == org_id, LentAccount.user_id == user_id)
            )
        ).scalar_one()
        for name, value in columns.items():
            setattr(row, name, value)
        return row


async def test_a_check_starts_once_for_the_person_s_own_account_and_carries_no_token(
    client: AsyncClient, temporal: Any
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import ALL_ORGS, session_scope

    assert (await lend(client)).json()["check"] is None, "nothing asks on its own"
    first = await _check(client)
    assert first.status_code == 202 and first.json()["check"]["state"] == "running", first.text
    assert (await _check(client)).json()["check"] == first.json()["check"], "the one that runs"

    ((workflow_id, payload),) = _asked(temporal)
    org_id, user_id = await ids_of(ADMIN)
    assert workflow_id == f"account-check-{payload['check_id']}"
    assert set(payload) == {"check_id", "org_id", "project_id"} and payload["org_id"] == org_id
    async with session_scope(orgs=ALL_ORGS) as session:
        space = await session.get(Project, payload["project_id"])
        assert space is not None and space.owner_user_id == user_id, "in the person's own space"


async def test_only_its_person_s_session_asks_and_only_for_what_they_lent(
    client: AsyncClient, temporal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await _check(client)).status_code == 404, "nothing lent"
    assert (await _check(client, "nobody")).status_code == 404
    await lend(client)
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await _check(client)).status_code == 404, "another person's account is not seen"
    await as_user(client, ADMIN)
    switch_lending(monkeypatch, False)
    assert (await _check(client)).status_code == 404, "the operator turned it off"
    assert _asked(temporal) == []


async def test_an_api_token_cannot_ask(client: AsyncClient, temporal: Any) -> None:
    await lend(client)
    made = await client.post("/api/v1/me/tokens", json={"name": "t"})
    assert made.status_code in {200, 201}, made.text
    headers = {"Authorization": f"Bearer {made.json()['token']}"}
    client.cookies.clear()
    refused = await client.post(f"{ME}/anthropic/check", params=NORTHWIND, headers=headers)
    assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
    assert _asked(temporal) == []


async def test_an_answer_says_how_full_the_plan_is_and_clears_the_last_stop(
    client: AsyncClient, temporal: Any
) -> None:
    await lend(client)
    await _row(stopped_reason="subscription_login_required", stopped_at=datetime.now(UTC))
    run_id = await _checking(client, temporal)
    resets = datetime.now(UTC).replace(microsecond=0) + timedelta(hours=3)

    answer = await _answer(client, run_id, "ok", five_hour={"used": 0.12, "resets_at": resets.isoformat()})
    assert answer.json() == {"status": "recorded"}

    account = await _account(client)
    assert account["check"]["state"] == "ok" and account["stopped"] is None
    ((window, used),) = [(w["window"], w["used_percent"]) for w in account["usage"]["windows"]]
    assert (window, used) == ("five_hour", pytest.approx(12)) and account["usage"]["measured_at"]
    assert account["usage"]["runs"] == 0, "a check is not a run"


@pytest.mark.parametrize(
    ("verdict", "reason"),
    [("signed_out", "subscription_login_required"), ("limited", "subscription_limit"), ("failed", None)],
)
async def test_a_refusal_or_a_limit_is_the_account_s_last_stop_and_a_failed_check_says_nothing_of_it(
    client: AsyncClient, temporal: Any, verdict: str, reason: str | None
) -> None:
    await lend(client)
    await _answer(client, await _checking(client, temporal), verdict)
    account = await _account(client)
    assert account["check"]["state"] == verdict
    assert (account["stopped"] or {}).get("reason") == reason


async def test_it_is_heard_once_and_only_while_it_is_the_account_s(
    client: AsyncClient, temporal: Any
) -> None:
    over = {"status": "already_over"}
    await lend(client)
    run_id = await _checking(client, temporal)
    await _answer(client, run_id, "ok")
    assert (await _answer(client, run_id, "signed_out")).json() == over
    assert (await _account(client))["stopped"] is None, "a second answer changes nothing"

    replaced = await _checking(client, temporal)
    assert replaced != run_id, "asked again, it is another one"
    await lend(client, SECOND)
    assert (await _account(client))["check"] is None, "nothing is known of the new token"
    assert (await _answer(client, replaced, "signed_out")).json() == over

    withdrawn = await _checking(client, temporal)
    await withdraw(client)
    assert (await _answer(client, withdrawn, "ok")).json() == over


async def test_a_check_s_token_opens_its_own_route_only(client: AsyncClient, temporal: Any) -> None:
    await lend(client)
    run_id = await _checking(client, temporal)
    body = {"verdict": "ok", "windows": {}}
    other = await client.post(f"{INTERNAL}/account-checks/{run_id}", headers=_pod("check-another"), json=body)
    assert other.status_code == 403, "another check's token"
    assert (await _answer(client, "a-run", "ok")).status_code == 404, "a run is no check"
    for path in ("input", "git-token"):
        method = client.get if path == "input" else client.post
        refused = await method(f"{INTERNAL}/runs/{run_id}/{path}", headers=_pod(run_id))
        assert refused.status_code == 404, f"{path}: a check is no run"


async def test_its_pod_reaches_its_vendor_s_hosts_and_nothing_else_until_it_is_over(
    client: AsyncClient, temporal: Any
) -> None:
    await lend(client)
    run_id = await _checking(client, temporal)
    network = await client.get(f"{INTERNAL}/runs/{run_id}/network", headers=_pod(run_id))
    assert network.status_code == 200, network.text
    said = network.json()
    assert "api.anthropic.com" in said["allow"] and said["listed"] is True
    assert all(host.endswith(("anthropic.com", "claude.ai", "claude.com")) for host in said["allow"])
    assert said["builtin_web_tools"] is False

    batch = {"decisions": []}
    noted = await client.post(f"{INTERNAL}/runs/{run_id}/network/decisions", headers=_pod(run_id), json=batch)
    assert noted.status_code == 202, "its proxy is not told to try again"
    await _answer(client, run_id, "ok")
    closed = await client.get(f"{INTERNAL}/runs/{run_id}/network", headers=_pod(run_id))
    assert closed.status_code == 409, "over, it has no network"


async def test_one_that_never_ended_has_failed_and_can_be_asked_again(
    client: AsyncClient, temporal: Any
) -> None:
    await lend(client)
    lost = await _checking(client, temporal)
    await _row(checked_at=datetime.now(UTC) - LOST)
    assert (await _account(client))["check"]["state"] == "failed"
    assert await _checking(client, temporal) != lost


async def test_one_that_cannot_start_has_failed(
    client: AsyncClient, temporal: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuse(*_: Any) -> None:
        raise RuntimeError("no Temporal")

    await lend(client)
    monkeypatch.setattr(temporal, "start_account_check", refuse)
    assert (await _check(client)).status_code == 202
    assert (await _account(client))["check"]["state"] == "failed"


async def test_the_worker_opens_the_token_of_its_own_check_only(client: AsyncClient, temporal: Any) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import lent_checks

    await lend(client)
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    await lend(client, CAROLS)
    await _checking(client, temporal)
    await as_user(client, ADMIN)
    await _checking(client, temporal)
    (_, carols), (_, admins) = _asked(temporal)
    async with session_scope(orgs=ALL_ORGS) as session:
        opened = await lent_checks.opened(session, admins["check_id"], admins["project_id"])
        assert opened is not None and opened.token == TOKEN and TOKEN not in repr(opened)
        crossed = await lent_checks.opened(session, admins["check_id"], carols["project_id"])
        assert crossed is None, "not in another person's space"
        await lent_checks.settle(session, admins["check_id"], "ok", [])
        assert await lent_checks.opened(session, admins["check_id"], admins["project_id"]) is None, "over"


async def test_it_is_audited_without_a_value(client: AsyncClient, temporal: Any) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import ALL_ORGS, session_scope

    await lend(client)
    await _checking(client, temporal)
    async with session_scope(orgs=ALL_ORGS) as session:
        rows = (
            await session.execute(select(AuditLog).where(AuditLog.action == "subscription.checked"))
        ).scalars()
        (line,) = list(rows)
        assert TOKEN not in str(vars(line))
