"""A person's coding CLI opened on a project (ADR 0344, S104-02): a code session opens on a person's session,
beats, closes and is revoked, under the organisation's key or the person's lent account.

The gateway is the `FakeGateway`; nothing here starts a real Claude Code or reaches a real LiteLLM."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeGateway

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits import code_sessions as code_kit
from .kits import lent_subscriptions as lent_kit
from .kits.code_sessions import DOOR, ME, ORG, item_of, open_session, row_of, turn_on
from .kits.lent_subscriptions import choose, lend
from .kits.work_item_migration import signals_of
from .test_agent_release_channels import token_client

served = code_kit.served
sealed_store = lent_kit.sealed_store
lending = lent_kit.lending

DEV = "dev@northwind.dev"
VIEWER = "viewer@northwind.dev"


async def audit_actions() -> list[str]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        rows = await session.execute(select(AuditLog.action).where(AuditLog.action.like("code_session.%")))
        return list(rows.scalars())


async def key_rows() -> list[Any]:
    from tranibor_api.db.models import GatewayKeyRow
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        found = await session.execute(select(GatewayKeyRow).where(GatewayKeyRow.run_id.like("code:%")))
        return list(found.scalars())


async def tokens_of_sessions() -> list[Any]:
    from tranibor_api.db.models import ApiToken
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        found = await session.execute(select(ApiToken).where(ApiToken.name.like("code session %")))
        return list(found.scalars())


# ───────────────────────────── the two locks, the person's session, the rights ─────────────────────────────


async def test_the_deployments_switch_off_answers_404_everywhere(
    client: AsyncClient, project: dict[str, Any], app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_CODE_SESSIONS", "false")
    reset_settings_cache()
    assert (await open_session(client, project)).status_code == 404
    assert (await client.get(ME, params=ORG)).status_code == 404
    assert (await client.get("/api/v1/orgs/northwind/code-sessions")).status_code == 404


async def test_the_organisations_setting_off_refuses_403(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    refused = await open_session(client, project)
    assert refused.status_code == 403 and refused.json()["code"] == "code_sessions_off", refused.text
    assert served.keys == {}, "nothing was minted"


async def test_an_api_token_never_opens_one(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, app: Any
) -> None:
    await turn_on(client)
    async with await token_client(app, client) as machine:
        refused = await machine.post(ME, params=ORG, json={"project": project["slug"]})
    assert refused.status_code == 403 and refused.json()["code"] == "code_session_requires_session"
    assert served.keys == {}


async def test_a_viewer_without_item_control_is_refused(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    await add_member(client, VIEWER, "viewer")
    await as_user(client, VIEWER)
    refused = await open_session(client, project)
    assert refused.status_code == 403, refused.text
    assert served.keys == {}


async def test_the_platform_place_is_not_offered(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    refused = await open_session(client, project, place="platform")
    assert refused.status_code == 422 and refused.json()["code"] == "place_not_offered", refused.text


# ───────────────────────────── under the organisation's key ─────────────────────────────


async def test_it_opens_under_a_key_of_its_own_capped_and_short_lived(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    opened = await open_session(client, project, workspace_url="git@github.com:northwind/billing-api.git")
    assert opened.status_code == 201, opened.text
    body = opened.json()
    access, shown = body["access"], body["session"]
    assert access["model_door_url"] == DOOR and access["heartbeat_seconds"] == 300
    assert access["model_key"] and access["mcp_token"]
    assert access["mcp_url"].endswith("/mcp/projects/northwind:billing-api")
    assert shown["credential"] == "gateway" and shown["status"] == "open" and shown["budget_usd"] == 20
    assert shown["spent_usd"] is None and shown["tokens"] is None and shown["no_change"] is False
    assert "key" not in str(shown).lower() or "model_key" not in shown
    assert body["handoff"] is None, "a session without a work item has none"

    (key,) = served.keys.values()
    assert key.budget_usd == 20 and key.models == [shown["model"]]
    assert key.metadata["code_session"] == shown["id"] and key.metadata["tool"] == "claude-code"
    assert key.metadata["project"] == "billing-api"
    assert (
        timedelta(hours=7, minutes=59) < key.expires_at - shown_opened(shown) <= timedelta(hours=8, seconds=5)
    )
    (key_row,) = await key_rows()
    assert key_row.run_id == f"code:{shown['id']}" and key_row.budget_usd == 20 and not key_row.revoked
    row = await row_of(shown["id"])
    assert row.gateway_key_id == key.key_id and row.mcp_token_id
    (token,) = await tokens_of_sessions()
    assert (
        token.scopes == ["mcp:write"] and token.project_id == project["id"] and token.expires_at is not None
    )
    assert await audit_actions() == ["code_session.opened"]
    assert access["model_key"] not in str(row.__dict__), "the key is in the answer only"


def shown_opened(shown: dict[str, Any]) -> Any:
    from datetime import datetime

    return datetime.fromisoformat(shown["opened_at"].replace("Z", "+00:00"))


async def test_the_organisations_numbers_bound_the_key(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client, code_session_budget_usd=7.5, code_session_max_hours=2)
    opened = (await open_session(client, project)).json()
    (key,) = served.keys.values()
    assert key.budget_usd == 7.5 and opened["session"]["budget_usd"] == 7.5
    assert key.expires_at - shown_opened(opened["session"]) <= timedelta(hours=2, seconds=5)
    org = (await client.get("/api/v1/orgs")).json()
    mine = next(o for o in (org["items"] if isinstance(org, dict) else org) if o["slug"] == "northwind")
    assert (mine["code_sessions"], mine["code_session_budget_usd"], mine["code_session_max_hours"]) == (
        "on",
        7.5,
        2,
    )
    reset = await client.patch("/api/v1/orgs/northwind", json={"code_session_budget_usd": None})
    assert reset.json()["code_session_budget_usd"] == 20


async def test_only_an_administrator_changes_the_setting(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await add_member(client, DEV, "contributor")
    await as_user(client, DEV)
    refused = await client.patch("/api/v1/orgs/northwind", json={"code_sessions": "on"})
    assert refused.status_code == 403, refused.text


async def test_a_spent_budget_opens_nothing(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client, code_session_budget_usd=0.001)
    refused = await open_session(client, project)
    assert refused.status_code == 409 and refused.json()["code"] == "budget_spent", refused.text
    assert served.keys == {} and await key_rows() == [] and await tokens_of_sessions() == []


async def test_a_second_session_is_reserved_against_the_first(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    """The first key's cap is an open reservation: the project's day budget leaves the second what is left."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import ALL_ORGS, session_scope

    await turn_on(client)
    async with session_scope(orgs=ALL_ORGS) as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        org.settings = {
            **(org.settings or {}),
            "policy_ceiling": {"ceiling": {"budgets": {"monthly_org_usd": 25}}},
        }
    first = await open_session(client, project)
    second = await open_session(client, project)
    assert first.status_code == 201 and second.status_code == 201, (first.text, second.text)
    assert sorted(k.budget_usd for k in served.keys.values()) == [5, 20]


async def test_no_model_door_refuses_the_organisations_key_only(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import reset_settings_cache

    await turn_on(client)
    monkeypatch.setenv("TRANIBOR_MODEL_DOOR_URL", "")
    reset_settings_cache()
    refused = await open_session(client, project)
    assert refused.status_code == 409 and refused.json()["code"] == "model_door_not_configured"
    assert served.keys == {}


async def test_a_model_the_organisation_does_not_list_is_refused(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    refused = await open_session(client, project, model="nobody/knows-this-model")
    assert refused.status_code == 422 and refused.json()["code"] == "model_not_allowed", refused.text
    assert served.keys == {}
    named = await open_session(client, project, model="platform/standard")
    assert named.status_code == 201, named.text
    assert named.json()["access"]["model"] == next(iter(served.keys.values())).models[0]


# ───────────────────────────── under the person's own account ─────────────────────────────


async def test_opencode_is_never_on_a_subscription(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    refused = await open_session(client, project, tool="opencode", credential="personal")
    assert refused.status_code == 422 and refused.json()["code"] == "subscription_not_for_tool"
    free = await open_session(client, project, tool="opencode")
    assert free.status_code == 201 and free.json()["session"]["credential"] == "gateway"


async def test_a_personal_session_with_nothing_lent_says_why(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, lending: None
) -> None:
    await turn_on(client)
    refused = await open_session(client, project, credential="personal")
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] in {"project_subscriptions_off", "no_lent_subscription"}
    assert served.keys == {}


@pytest.fixture
async def lent(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, sealed_store: None, lending: None
) -> None:
    await turn_on(client)
    assert (await lend(client)).status_code == 200


async def test_each_obstacle_of_the_lent_account_is_the_code_of_the_refusal(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, lent: None
) -> None:
    async def code() -> str:
        refused = await open_session(client, project, credential="personal")
        assert refused.status_code == 422, refused.text
        return str(refused.json()["code"])

    assert await code() == "project_subscriptions_off"
    assert (
        await client.patch("/api/v1/orgs/northwind", json={"project_subscriptions": "every_project"})
    ).status_code == 200
    assert await code() == "lent_not_for_this_project", "a lent account serves their own space until chosen"
    assert (await choose(client, serves="all", on_stop="organisation")).status_code == 200
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs=ALL_ORGS) as session:
        account = (await session.execute(select(LentAccount))).scalar_one()
        account.stopped_reason, account.stopped_at = "subscription_login_required", utcnow()
    assert await code() == "lent_at_rest"
    async with session_scope(orgs=ALL_ORGS) as session:
        account = (await session.execute(select(LentAccount))).scalar_one()
        account.stopped_reason, account.stopped_at = None, None
    assert served.keys == {}


async def test_a_lent_account_that_covers_the_project_serves_and_mints_no_key(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, lent: None
) -> None:
    assert (
        await client.patch("/api/v1/orgs/northwind", json={"project_subscriptions": "every_project"})
    ).status_code == 200
    assert (await choose(client, serves="all")).status_code == 200
    # No credential asked: the person's own account is the rule's answer.
    opened = await open_session(client, project)
    assert opened.status_code == 201, opened.text
    body = opened.json()
    assert body["session"]["credential"] == "subscription" and body["session"]["provider"] == "anthropic"
    assert body["session"]["budget_usd"] is None and body["session"]["spent_usd"] is None
    assert body["access"]["model_key"] is None and body["access"]["model_door_url"] is None
    assert body["access"]["mcp_token"], "the platform's tools are reached either way"
    assert served.keys == {} and await key_rows() == []
    # And the organisation's key, when they ask for it.
    other = await open_session(client, project, credential="organisation")
    assert other.json()["session"]["credential"] == "gateway" and other.json()["access"]["model_key"]


# ───────────────────────────── a work item is held and handed back ─────────────────────────────


async def item_row(item_id: str) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        return await session.get(WorkItem, item_id)


def controls() -> list[str]:
    return [str(s[2].get("action")) for s in signals_of() if s[1] == "control"]


async def test_a_session_on_a_work_item_pauses_and_holds_it(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    opened = await open_session(client, project, work_item=item["tracker_key"])
    assert opened.status_code == 201, opened.text
    shown = opened.json()["session"]
    assert shown["work_item_id"] == item["id"] and shown["work_item_key"] == item["tracker_key"]
    assert (await item_row(item["id"])).paused is True and controls() == ["pause"]
    assert (await row_of(shown["id"])).item_paused_by_session is True
    second = await open_session(client, project, work_item=item["id"])
    assert second.status_code == 409 and second.json()["code"] == "work_item_held", second.text
    assert len(served.keys) == 1, "the refused session minted nothing"


async def test_the_open_answer_carries_the_handoff_of_the_item_and_none_without_one(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    held = await open_session(client, project, work_item=item["tracker_key"])
    assert held.status_code == 201, held.text
    handoff = held.json()["handoff"]
    assert handoff["work_item_id"] == item["id"] and handoff["key"] == item["tracker_key"]
    assert handoff["held_by"]["code_session_id"] == held.json()["session"]["id"]
    assert {"workspace", "check_log", "refused_gates", "recap", "last_run"} <= set(handoff)
    plain = await open_session(client, project)
    assert plain.status_code == 201 and plain.json()["handoff"] is None


async def test_the_handoff_says_who_holds_the_item_until_the_session_ends(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    before = await client.get(f"/api/v1/work-items/{item['id']}/handoff")
    assert before.status_code == 200 and before.json()["held_by"] is None
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    during = (await client.get(f"/api/v1/work-items/{item['id']}/handoff")).json()["held_by"]
    assert during["code_session_id"] == shown["id"] and during["user_display"]
    assert during["since"].startswith(shown["opened_at"][:19])
    closed = await client.post(
        f"{ME}/{shown['id']}/close",
        json={"revisions": 0, "files_changed": 0, "pushed": False, "then": "keep"},
    )
    assert closed.status_code == 200, closed.text
    after = await client.get(f"/api/v1/work-items/{item['id']}/handoff")
    assert after.json()["held_by"] is None


async def test_a_run_in_flight_and_a_closed_item_are_refused(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_core import utcnow

    await turn_on(client)
    item = await item_of(client, project)
    async with session_scope(orgs=ALL_ORGS) as session:
        session.add(
            Run(
                id="r-1",
                work_item_id=item["id"],
                project_id=project["id"],
                stage_role="coder",
                status="running",
            )
        )
    busy = await open_session(client, project, work_item=item["tracker_key"])
    assert busy.status_code == 409 and busy.json()["code"] == "work_item_run_in_flight", busy.text
    async with session_scope(orgs=ALL_ORGS) as session:
        run = await session.get(Run, "r-1")
        assert run is not None
        run.status = "failed"
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.closed_at = utcnow()
    closed = await open_session(client, project, work_item=item["tracker_key"])
    assert closed.status_code == 409 and closed.json()["code"] == "work_item_closed", closed.text
    assert served.keys == {}
    assert (await open_session(client, project, work_item="NOPE-1")).status_code == 404


@pytest.mark.parametrize(
    ("then", "action", "controls_after", "paused"),
    [("rerun", "rerun_stage", ["pause", "resume", "rerun_stage"], False),
     ("resume", "resume", ["pause", "resume"], False),
     ("keep", None, ["pause"], True)],
)  # fmt: skip
async def test_closing_applies_what_the_person_chose_and_revokes_key_and_token(
    client: AsyncClient,
    project: dict[str, Any],
    served: FakeGateway,
    then: str,
    action: str | None,
    controls_after: list[str],
    paused: bool,
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    head = "a" * 40
    closed = await client.post(
        f"{ME}/{shown['id']}/close",
        json={"final_head": head, "revisions": 3, "files_changed": 5, "pushed": True, "then": then},
    )
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["handed_back"] == then and body["work_item_action"] == action
    assert body["session"]["status"] == "closed" and body["session"]["reason"] == "closed"
    assert (body["session"]["revisions"], body["session"]["files_changed"], body["session"]["pushed"]) == (
        3,
        5,
        True,
    )
    assert body["session"]["final_head"] == head and body["session"]["then"] == then
    assert controls() == controls_after
    assert (await item_row(item["id"])).paused is paused
    assert served.revoked == ["key-1"] and not served.keys, "the key was revoked at the gateway"
    assert all(r.revoked for r in await key_rows()) and await tokens_of_sessions() == []
    assert "code_session.closed" in await audit_actions()
    again = await client.post(
        f"{ME}/{shown['id']}/close",
        json={"revisions": 0, "files_changed": 0, "pushed": False, "then": "keep"},
    )
    assert again.status_code == 409 and again.json()["code"] == "code_session_not_open"
    # The item is free for the next session.
    assert (await open_session(client, project, work_item=item["tracker_key"])).status_code == 201


async def test_then_is_required_with_an_item_and_refused_without(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    held = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    free = (await open_session(client, project)).json()["session"]
    plain = {"revisions": 0, "files_changed": 0, "pushed": False}
    missing = await client.post(f"{ME}/{held['id']}/close", json=plain)
    assert missing.status_code == 422 and missing.json()["code"] == "then_required"
    extra = await client.post(f"{ME}/{free['id']}/close", json={**plain, "then": "keep"})
    assert extra.status_code == 422 and extra.json()["code"] == "then_without_work_item"
    assert (await client.post(f"{ME}/{free['id']}/close", json=plain)).status_code == 200
    bad = await client.post(f"{ME}/{free['id']}/close", json={**plain, "final_head": "nothex"})
    assert bad.status_code == 422


async def test_closing_calls_the_spend_hook_that_s104_06_fills(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import code_sessions

    booked: list[str] = []

    async def book(session: Any, row: Any) -> None:
        booked.append(row.id)

    monkeypatch.setattr(code_sessions, "book_code_session_spend", book)
    await turn_on(client)
    one = (await open_session(client, project)).json()["session"]
    two = (await open_session(client, project)).json()["session"]
    await client.post(f"{ME}/{one['id']}/close", json={"revisions": 1, "files_changed": 1, "pushed": False})
    await as_user(client, ADMIN)
    revoked = await client.post(
        f"/api/v1/orgs/northwind/code-sessions/{two['id']}/revoke", json={"reason": "left open"}
    )
    assert revoked.status_code == 200
    assert booked == [one["id"], two["id"]]


# ───────────────────────────── beat, expiry, revoke, reads ─────────────────────────────


async def test_a_beat_renews_and_a_silent_session_expires(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_core import utcnow

    await turn_on(client)
    item = await item_of(client, project)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    before = (await row_of(shown["id"])).last_seen_at
    beat = await client.post(f"{ME}/{shown['id']}/heartbeat")
    assert beat.status_code == 200 and beat.json()["status"] == "open" and beat.json()["spent_usd"] is None
    assert (await row_of(shown["id"])).last_seen_at >= before
    async with session_scope(orgs=ALL_ORGS) as session:
        row = await session.get(CodeSession, shown["id"])
        assert row is not None
        row.last_seen_at = utcnow() - timedelta(minutes=21)
    ended = await client.post(f"{ME}/{shown['id']}/heartbeat")
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "expired" and ended.json()["reason"] == "no_heartbeat"
    assert all(r.revoked for r in await key_rows()) and await tokens_of_sessions() == []
    assert (await item_row(item["id"])).paused is True, "released, still paused"
    assert (await open_session(client, project, work_item=item["tracker_key"])).status_code == 201
    assert "code_session.expired" in await audit_actions()


async def test_a_session_past_its_expiry_ends_expired(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.code_sessions import expire_due
    from tranibor_core import utcnow

    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    async with session_scope(orgs=ALL_ORGS) as session:
        row = await session.get(CodeSession, shown["id"])
        assert row is not None
        row.expires_at = utcnow() - timedelta(seconds=1)
    async with session_scope(orgs=ALL_ORGS) as session:
        assert await expire_due(session) == 1
    got = (await client.get(f"{ME}/{shown['id']}")).json()
    assert got["status"] == "expired" and got["reason"] == "expired"


async def test_a_maintainer_and_an_administrator_revoke_and_the_beat_says_so(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    await add_member(client, DEV, "contributor", project["slug"])
    await add_member(client, "owner@northwind.dev", "project_owner", project["slug"])
    await add_member(client, "peer@northwind.dev", "contributor", project["slug"])
    item = await item_of(client, project)
    await as_user(client, DEV)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    url = f"/api/v1/orgs/northwind/code-sessions/{shown['id']}/revoke"

    await as_user(client, "peer@northwind.dev")
    refused = await client.post(url, json={"reason": "no right"})
    assert refused.status_code == 403, refused.text
    assert (await client.get(f"{ME}/{shown['id']}")).status_code == 404, "theirs alone, whatever the project"
    assert (await client.get("/api/v1/orgs/northwind/code-sessions")).status_code == 403

    await as_user(client, "owner@northwind.dev")
    listed = (await client.get("/api/v1/orgs/northwind/code-sessions")).json()
    assert [i["id"] for i in listed["items"]] == [shown["id"]] and "model_key" not in str(listed)
    assert (await client.post(url, json={})).status_code == 422, "a reason is required"
    done = await client.post(url, json={"reason": "not on this project"})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "revoked" and done.json()["revoke_reason"] == "not on this project"
    assert done.json()["revoked_by"]
    assert all(r.revoked for r in await key_rows()) and await tokens_of_sessions() == []
    again = await client.post(url, json={"reason": "twice"})
    assert again.status_code == 409 and again.json()["code"] == "code_session_not_open"

    await as_user(client, DEV)
    beat = (await client.post(f"{ME}/{shown['id']}/heartbeat")).json()
    assert (
        beat["status"] == "revoked"
        and beat["reason"] == "revoked"
        and beat["revoke_reason"] == "not on this project"
    )
    assert (await item_row(item["id"])).paused is True
    assert "code_session.revoked" in await audit_actions()


async def test_the_lists_are_paged_filtered_and_the_persons_own(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    await add_member(client, DEV, "contributor", project["slug"])
    mine = [(await open_session(client, project)).json()["session"]["id"] for _ in range(3)]
    await client.post(f"{ME}/{mine[0]}/close", json={"revisions": 0, "files_changed": 0, "pushed": False})
    page = (await client.get(ME, params={**ORG, "limit": 2})).json()
    assert len(page["items"]) == 2 and page["meta"]["has_more"] is True
    rest = (await client.get(ME, params={**ORG, "limit": 2, "cursor": page["meta"]["next_cursor"]})).json()
    assert {i["id"] for i in page["items"]} | {i["id"] for i in rest["items"]} == set(mine)
    only_open = (await client.get(ME, params={**ORG, "status": "open"})).json()
    assert len(only_open["items"]) == 2
    await as_user(client, DEV)
    assert (await client.get(ME, params=ORG)).json()["items"] == []
    assert (await client.get(f"{ME}/{mine[1]}")).status_code == 404
    assert (await client.get(ME, params={"org": "nowhere"})).status_code == 404
    await as_user(client, ADMIN)
    org_wide = (
        await client.get("/api/v1/orgs/northwind/code-sessions", params={"project": project["slug"]})
    ).json()
    assert len(org_wide["items"]) == 3
    by_person = (await client.get("/api/v1/orgs/northwind/code-sessions", params={"person": DEV})).json()
    assert by_person["items"] == []


async def test_a_closed_session_that_spent_and_made_no_commit_is_marked(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import ALL_ORGS, session_scope

    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    closed = await client.post(
        f"{ME}/{shown['id']}/close", json={"revisions": 0, "files_changed": 0, "pushed": False}
    )
    assert closed.json()["session"]["no_change"] is False, "unknown spend is never a verdict"
    async with session_scope(orgs=ALL_ORGS) as session:
        row = await session.get(CodeSession, shown["id"])
        assert row is not None
        row.spent_usd = 1.5
    assert (await client.get(f"{ME}/{shown['id']}")).json()["no_change"] is True


async def test_the_work_items_timeline_says_who_held_it_and_handed_it_back(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    await client.post(
        f"{ME}/{shown['id']}/close", json={"revisions": 2, "files_changed": 1, "pushed": True, "then": "keep"}
    )
    entries = (await client.get(f"/api/v1/work-items/{item['id']}/timeline")).json()["items"]
    titles = [e["title"] for e in entries]
    assert any(t.startswith("held by a code session") for t in titles), titles
    assert any(t.startswith("handed back from a code session: keep") for t in titles), titles


# ───────────────────────────── the work item says who holds it (S104-13) ─────────────────────────────


async def _read_held_by(client: AsyncClient, project: dict[str, Any], item_id: str) -> tuple[Any, Any]:
    """`held_by` of the item read alone and listed in its project (None when the answer leaves it out)."""
    alone = await client.get(f"/api/v1/work-items/{item_id}")
    listed = await client.get(f"/api/v1/projects/{project['id']}/work-items")
    assert alone.status_code == 200 and listed.status_code == 200, (alone.text, listed.text)
    row = next(i for i in listed.json()["items"] if i["id"] == item_id)
    return alone.json().get("held_by"), row.get("held_by")


async def test_the_work_item_says_which_code_session_holds_it_until_the_session_ends(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    item = await item_of(client, project)
    other = await item_of(client, project)
    assert await _read_held_by(client, project, item["id"]) == (None, None)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    alone, listed = await _read_held_by(client, project, item["id"])
    assert alone == listed and alone["code_session_id"] == shown["id"] and alone["user_display"]
    assert alone["since"].startswith(shown["opened_at"][:19])
    assert await _read_held_by(client, project, other["id"]) == (None, None), "only the held item says so"
    closed = await client.post(
        f"{ME}/{shown['id']}/close",
        json={"revisions": 0, "files_changed": 0, "pushed": False, "then": "keep"},
    )
    assert closed.status_code == 200, closed.text
    assert await _read_held_by(client, project, item["id"]) == (None, None)


async def test_a_revoked_or_expired_session_no_longer_holds_the_item(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_core import utcnow

    await turn_on(client)
    item = await item_of(client, project)
    shown = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    await as_user(client, ADMIN)
    revoked = await client.post(
        f"/api/v1/orgs/northwind/code-sessions/{shown['id']}/revoke", json={"reason": "left open"}
    )
    assert revoked.status_code == 200, revoked.text
    assert await _read_held_by(client, project, item["id"]) == (None, None)
    again = (await open_session(client, project, work_item=item["tracker_key"])).json()["session"]
    assert (await _read_held_by(client, project, item["id"]))[0]["code_session_id"] == again["id"]
    async with session_scope(orgs=ALL_ORGS) as session:
        row = await session.get(CodeSession, again["id"])
        assert row is not None
        row.expires_at = utcnow() - timedelta(seconds=1)  # still `open` in the table, past its expiry
    assert await _read_held_by(client, project, item["id"]) == (None, None), "a silent session holds nothing"


async def test_a_session_of_another_organisation_never_shows_on_the_item(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    from httpx import ASGITransport
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    from .conftest import login

    await turn_on(client)
    item = await item_of(client, project)
    await open_session(client, project, work_item=item["tracker_key"])
    async with session_scope(orgs="*") as session:
        other = Organization(slug="acme", name="Acme")
        user = User(email="boss@acme.test", display_name="boss")
        session.add_all([other, user])
        await session.flush()
        session.add(Membership(user_id=user.id, org_id=other.id, role="org_admin"))
    monkeypatch.setenv("TRANIBOR_OIDC_DEFAULT_ORG", "acme")
    reset_settings_cache()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=client._transport.app),  # type: ignore[attr-defined]
            base_url="http://test",
        ) as foreign:
            await login(foreign, "boss@acme.test")
            answer = await foreign.get(f"/api/v1/work-items/{item['id']}")
            assert answer.status_code in (403, 404), answer.text  # 404 under RLS, 403 without it
            assert "held_by" not in answer.text and "code_session_id" not in answer.text
    finally:
        reset_settings_cache()


# ───────── a subscription session declares its tokens (S104-09) ─────────

DECLARED = {"input": 1200, "output": 300, "cache_read": 8000, "cache_write": 500}


async def open_subscription(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    assert (
        await client.patch("/api/v1/orgs/northwind", json={"project_subscriptions": "every_project"})
    ).status_code == 200
    assert (await choose(client, serves="all")).status_code == 200
    opened = await open_session(client, project)
    assert opened.json()["session"]["credential"] == "subscription"
    return dict(opened.json()["session"])


async def test_a_subscription_session_declares_its_tokens_and_none_is_booked_as_spend(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, lent: None
) -> None:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import ALL_ORGS, session_scope

    shown = await open_subscription(client, project)
    assert shown["tokens"] is None and shown["tokens_declared"] is False
    plain = {"revisions": 1, "files_changed": 2, "pushed": False}
    closed = await client.post(f"{ME}/{shown['id']}/close", json={**plain, "declared_tokens": DECLARED})
    assert closed.status_code == 200, closed.text
    session = closed.json()["session"]
    assert session["tokens"] == DECLARED and session["tokens_declared"] is True
    assert session["spent_usd"] is None, "a subscription costs the organisation nothing"
    async with session_scope(orgs=ALL_ORGS) as db:
        assert (
            await db.execute(select(CostLedger).where(CostLedger.code_session_id == shown["id"]))
        ).all() == []
    # Activity carries the declaration apart from the spend, which stays unknown.
    listed = (await client.get("/api/v1/orgs/northwind/activity?kind=code_session")).json()
    entry = next(e for e in listed["finished"] if e["id"] == shown["id"])
    assert entry["declared_tokens"] == DECLARED and entry["spend"] is None


async def test_a_subscription_session_may_close_without_declaring(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, lent: None
) -> None:
    shown = await open_subscription(client, project)
    closed = await client.post(
        f"{ME}/{shown['id']}/close", json={"revisions": 0, "files_changed": 0, "pushed": False}
    )
    assert closed.json()["session"]["tokens"] is None and closed.json()["session"]["tokens_declared"] is False


async def test_a_gateway_session_refuses_a_declaration_and_stays_open(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway
) -> None:
    await turn_on(client)
    shown = (await open_session(client, project)).json()["session"]
    assert shown["credential"] == "gateway"
    body = {"revisions": 0, "files_changed": 0, "pushed": False, "declared_tokens": DECLARED}
    refused = await client.post(f"{ME}/{shown['id']}/close", json=body)
    assert refused.status_code == 422 and refused.json()["code"] == "declared_tokens_not_allowed"
    assert (await client.get(f"{ME}/{shown['id']}")).json()["status"] == "open"
