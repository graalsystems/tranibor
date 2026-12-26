"""Who is counted active, by which door, and who never is (S110-02, ADR 0383).

A person is active when they write to an assistant or start work. Each door is played as its client plays it;
each exclusion is a real gesture that must leave no row. `activity()` reads the whole table: a row nobody
expected fails the test as surely as a missing one."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_adapters.fakes import FakeGateway

from .agent_scopes_kit import ADMIN, add_member, as_user
from .conftest import login
from .kits import code_sessions as code_kit
from .kits.assistant_install import MARKET, NEWS, _bind, _connector, _install, _member, _plugin, offline  # noqa: F401
from .kits.conversations import ME, _open, _say
from .kits.human_requests import _request
from .kits.mcp_admin_kit import mint_token, rpc
from .kits.mcp_assistants import _call
from .kits.usage import activity, surface
from .kits.work_item_migration import make_work_item
from .test_agent_realtime import GREETING, Voice, _socket, voice  # noqa: F401
from .test_agent_realtime import _agent as _voice_agent
from .test_agent_release_channels import token_client
from .test_agent_sessions import Upstream, _agent, _ask, upstream  # noqa: F401
from .test_mcp_assistants import installed  # noqa: F401
from .test_triggers import SNOW
from .test_triggers import _call as _pull_trigger
from .test_triggers import _project as _desk
from .test_triggers import _token as _trigger_token

served = code_kit.served
PROJECT = "northwind:billing-api"
READER, INES = "reader@northwind.dev", "ines@northwind.dev"


async def _items(client: AsyncClient, project: dict[str, Any], title: str = "Do it") -> Any:
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": title, "start": False}
    )
    assert created.status_code == 201, created.text
    return created.json()


async def _internal_tracker(client: AsyncClient, project: dict[str, Any]) -> None:
    done = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert done.status_code == 200, done.text


# ───────────────────────── the doors: writing to an assistant ─────────────────────────


@pytest.mark.parametrize("body", [{}, {"detach": True}, {"stream": True}], ids=["whole", "detached", "sse"])
async def test_a_message_in_the_console_is_activity_however_it_is_answered(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, body: dict[str, Any]
) -> None:
    """A detached or streamed turn runs in a session of its own: the door travels with it."""
    await _agent(client)
    conversation = await _open("northwind", ADMIN)
    assert await activity() == {}, "opening a discussion says nothing yet"
    upstream.model.say("Hello.").say("Again.")
    for _ in range(2):
        said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Hi", **body})
        assert said.status_code == 200, said.text
    assert await activity() == {(ADMIN, "console"): 2}


async def test_the_row_is_the_month_s_and_keeps_its_first_and_last_instants(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models.usage import UsageActivity
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_activity import month_of
    from tranibor_core import utcnow

    await _internal_tracker(client, project)
    await _items(client, project)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(UsageActivity))).scalar_one()
        assert row.month == month_of(utcnow()) and row.first_at == row.last_at and row.actions == 1
        first = row.first_at
    await _items(client, project)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(UsageActivity))).scalar_one()
        assert row.first_at == first and row.last_at > first and row.actions == 2


async def test_a_message_the_gateway_answers_after_a_lent_account_did_not_is_one_message(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The account's turn claims the discussion, stops, and the gateway's turn claims it again."""
    from tranibor_api.services import conversations, lent_turns
    from tranibor_api.services.conversation_turns import claim_turn

    claims: list[int] = []

    async def account(*_: Any, **__: Any) -> Any:
        return object()

    async def stops(session: Any, record: Any, *_: Any) -> None:
        claims.append(await claim_turn(session, record))
        record.turn_lease_until = None

    monkeypatch.setattr(lent_turns, "account_for", account)
    monkeypatch.setattr(conversations, "_on_their_account", stops)
    await _agent(client)
    conversation = await _open("northwind", ADMIN)
    upstream.model.say("Hello.")
    said = await _say(client, conversation, "Hi")
    assert said.status_code == 200 and said.json()["status"] == "completed", said.text
    assert claims == [1], "the account's turn did claim it first"
    assert await activity() == {(ADMIN, "console"): 1}


async def test_a_response_of_an_agent_session_is_activity(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, app: Any
) -> None:
    await _agent(client)
    upstream.model.say("One.").say("Two.")
    assert (await _ask(client, "First")).status_code == 200
    async with await token_client(app, client) as script:
        assert (await _ask(script, "Second")).status_code == 200
    assert await activity() == {(ADMIN, "console"): 1, (ADMIN, "api"): 1}


async def test_a_voice_session_is_activity_when_it_opens(
    client: AsyncClient, project: dict[str, Any], voice: Voice
) -> None:
    await _voice_agent(client)
    voice.model.say(GREETING)
    async with _socket(client) as socket:
        await socket.until("response.done")
    assert await activity() == {(ADMIN, "console"): 1}


async def test_the_embedded_assistant_is_a_door_of_its_own(
    client: AsyncClient, org: str, app: Any, offline: Any, upstream: Upstream
) -> None:
    from tranibor_api import embed_frame

    slug = "investment-assistant"
    await _member(client, READER, ["investors"])
    await _plugin(client)
    await _install(client, audience_groups=["investors"])
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    await _bind(client, "news", "news-feed")
    await _bind(client, "market_data", "markets")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as reader:
        await login(reader, READER)
        minted = await reader.post(f"/api/v1/me/assistants/northwind/{slug}/embed-token")
        assert minted.status_code == 200, minted.text
    token = {embed_frame.HEADER: minted.json()["token"]}
    async with AsyncClient(transport=transport, base_url="http://test", headers=token) as frame:
        opened = await frame.post(f"/api/v1/me/assistants/northwind/{slug}/conversations", json={})
        assert opened.status_code == 201, opened.text
        assert await activity() == {}
        upstream.model.say("Hello.")
        said = await _say(frame, opened.json()["id"], "Hi")
        assert said.status_code == 200, said.text
    assert await activity() == {(READER, "embed"): 1}


async def test_asking_an_assistant_from_an_mcp_client_is_activity(
    client: AsyncClient,
    installed: str,
    upstream: Upstream,
) -> None:
    """`ask_assistant` runs its turn in a session of its own: the door travels with it."""
    upstream.model.say("The market is up.")
    client.cookies.clear()
    asked = await _call(
        client,
        installed,
        "ask_assistant",
        {"assistant": "northwind:investment-assistant", "message": "How is the market?"},
    )
    assert asked["status"] == "completed", asked
    assert await activity() == {(INES, "mcp"): 1}


# ───────────────────────── the doors: starting work ─────────────────────────


@pytest.mark.parametrize("kind", ["cli", "editor"])
async def test_work_started_from_a_developer_surface_is_that_surface_s(
    client: AsyncClient, project: dict[str, Any], app: Any, kind: str
) -> None:
    await _internal_tracker(client, project)
    async with surface(app, client, kind) as developer:
        assert (await developer.get("/api/v1/me")).status_code == 200
        assert await activity() == {}, "signing in and reading are not activity"
        await _items(developer, project)
    assert await activity() == {(ADMIN, kind): 1}


async def test_work_started_in_the_console_with_a_token_and_from_mcp(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _internal_tracker(client, project)
    await _items(client, project)
    async with await token_client(app, client) as script:
        await _items(script, project)
        await _items(script, project)
    token = await mint_token(app, ADMIN, "mcp:write")
    opened = await rpc(
        app,
        token,
        "tools/call",
        {"name": "create_work_item", "arguments": {"project": PROJECT, "title": "T", "start": False}},
    )
    assert opened["result"]["isError"] is False, opened
    assert await activity() == {(ADMIN, "console"): 1, (ADMIN, "api"): 2, (ADMIN, "mcp"): 1}


async def test_launching_and_replaying_a_work_item_are_activity_pausing_is_not(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    item = await make_work_item(client, project)
    await add_member(client, READER, "contributor")
    await as_user(client, READER)
    url = f"/api/v1/work-items/{item['id']}/actions"
    for action in ("mark_agent_ready", "pause", "resume", "rerun_stage"):
        done = await client.post(url, json={"action": action})
        assert done.status_code == 202, done.text
    assert await activity() == {(ADMIN, "console"): 1, (READER, "console"): 2}


async def test_a_replay_through_the_shared_control_is_activity(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The replay a person confirms in a discussion, or chooses when they close a code session."""
    from sqlalchemy import select
    from tranibor_api.db.models import Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user
    from tranibor_api.services.usage_activity import CONSOLE, state_door
    from tranibor_api.services.work_item_controls import rerun_stage

    item = await make_work_item(client, project)
    started = await client.post(
        f"/api/v1/work-items/{item['id']}/actions", json={"action": "mark_agent_ready"}
    )
    assert started.status_code == 202, started.text
    before = (await activity())[(ADMIN, "console")]
    for door in (CONSOLE, None):  # a person's request, then the same call where nobody is at a door
        async with session_scope(orgs="*") as session:
            user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
            principal = await principal_for_user(session, user, narrow=False)
            state_door(session, user.id, door)
            row, held = await session.get(WorkItem, item["id"]), await session.get(Project, project["id"])
            assert row is not None and held is not None
            await rerun_stage(session, principal, held, row, "again")
    assert await activity() == {(ADMIN, "console"): before + 1}


async def test_starting_the_work_a_finding_asks_for_is_activity_triaging_it_is_not(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Finding
    from tranibor_api.db.session import session_scope

    item = await make_work_item(client, project)
    async with session_scope(orgs="*") as session:
        finding = Finding(
            project_id=project["id"],
            title="f",
            type="bug",
            severity="low",
            evidence="seen",
            status="created",
            created_work_item_id=item["id"],
        )
        session.add(finding)
        await session.flush()
        finding_id = finding.id
    await add_member(client, READER, "contributor")
    await as_user(client, READER)
    url = f"/api/v1/findings/{finding_id}/actions"
    assert (await client.post(url, json={"action": "mark_relevant"})).status_code == 200
    assert (READER, "console") not in await activity()
    ready = await client.post(url, json={"action": "agent_ready"})
    assert ready.status_code == 200, ready.text
    assert (await activity())[(READER, "console")] == 1


async def test_a_code_session_is_a_door_of_its_own(
    client: AsyncClient, project: dict[str, Any], served: FakeGateway, app: Any
) -> None:
    await code_kit.turn_on(client)
    async with surface(app, client, "cli") as developer:
        opened = await code_kit.open_session(developer, project)
    assert opened.status_code == 201, opened.text
    assert await activity() == {(ADMIN, "code_session"): 1}


# ───────────────────────── who and what is never counted ─────────────────────────


async def test_reading_deciding_and_signing_in_are_not_activity(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await add_member(client, READER, "approver")
    item_id, _, request_id = await _request(client, project["id"], "Ship it", user=READER)
    before = await activity()
    await as_user(client, READER)
    for path in ("me", "orgs/northwind/projects", f"projects/{project['id']}/work-items", "me/conversations"):
        assert (await client.get(f"/api/v1/{path}")).status_code == 200, path
    decided = await client.post(
        f"/api/v1/work-items/{item_id}/decisions",
        json={"kind": "approve", "request_id": request_id, "attested": True},
    )
    assert decided.status_code in {200, 201, 202}, decided.text
    assert await activity() == before, "neither the reads nor the decision"


async def test_a_machine_account_is_nobody_by_the_api_or_by_mcp(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    """`current_principal` calls whoever holds a token a `user`: the account itself says it is a machine."""
    from sqlalchemy import select
    from tranibor_api.db.models import ApiToken, Membership, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import hash_api_token

    from .kits.usage import org_id_of

    await _internal_tracker(client, project)
    org_id = await org_id_of()
    secrets = {"*": "chg_machine_rest", "mcp:write": "chg_machine_mcp"}  # gitleaks:allow
    async with session_scope(orgs="*") as session:
        robot = User(email="robot@machines.test", display_name="Robot", is_service=True)
        session.add(robot)
        await session.flush()
        session.add(Membership(user_id=robot.id, org_id=org_id, role="contributor"))
        for scope, secret in secrets.items():
            session.add(ApiToken(user_id=robot.id, name=scope, hash=hash_api_token(secret), scopes=[scope]))
    bearer = {"Authorization": f"Bearer {secrets['*']}"}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=bearer
    ) as robot_client:
        await _items(robot_client, project)
    async with session_scope(orgs="*") as session:
        filed = (await session.execute(select(WorkItem.reporter))).scalars().all()
    assert filed == ["robot@machines.test"], "the work item was made, by the machine"
    assert await activity() == {}


async def test_a_client_attached_to_an_agent_acts_as_the_agent(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    await _internal_tracker(client, project)
    created = await client.post(
        "/api/v1/orgs/northwind/agents",
        json={"slug": "claude-of-lea", "kind": "external", "display_name": "Lea's client", "spec": {}},
    )
    assert created.status_code == 201, created.text
    token = (await client.post("/api/v1/me/tokens", json={"name": "t", "scopes": ["mcp:write"]})).json()
    attached = await client.post(
        "/api/v1/orgs/northwind/agents/claude-of-lea/credentials",
        json={"kind": "token", "token_id": token["id"]},
    )
    assert attached.status_code == 201, attached.text
    opened = await rpc(
        app,
        token["token"],
        "tools/call",
        {"name": "create_work_item", "arguments": {"project": PROJECT, "title": "T", "start": False}},
    )
    assert opened["result"]["isError"] is False, opened
    assert await activity() == {}


async def test_a_trigger_pulled_by_another_system_is_nobody_s_activity(
    client: AsyncClient, admin: str
) -> None:
    project = await _desk(client)
    minted = await _trigger_token(client, project, "incident")
    answer = await _pull_trigger(client, "incident", minted["token"], SNOW)
    assert answer.status_code in {200, 201, 202}, answer.text
    assert await activity() == {}


@pytest.mark.parametrize(
    ("initiated_by", "counted"),
    [
        (None, True),
        ("person:a@b.test", True),
        ("mcp:a@b.test", True),
        ("subscriber:a@b.test", False),
        ("schedule:nightly", False),
        ("trigger:incident", False),
        ("a2a:partner", False),
        ("machine:robot", False),
        ("work_item:X-1", False),
        ("tracker:github", False),
        ("finding:f-1", False),
        ("eval", False),
        ("demo", False),
        ("trial:a@b.test", False),
        ("system", False),
    ],
)
async def test_a_work_item_counts_when_the_person_started_it_themselves(
    client: AsyncClient, project: dict[str, Any], initiated_by: str | None, counted: bool
) -> None:
    """At a door or not, what a standing rule, an eval, a trial or the demonstration files is not theirs."""
    from sqlalchemy import select
    from tranibor_api.db.models import Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user
    from tranibor_api.schemas import WorkItemCreate
    from tranibor_api.services.tickets import create_work_item
    from tranibor_api.services.usage_activity import CONSOLE, state_door

    await _internal_tracker(client, project)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        principal = await principal_for_user(session, user, narrow=False)
        state_door(session, user.id, CONSOLE)
        held = await session.get(Project, project["id"])
        assert held is not None
        request = WorkItemCreate(title="T", start=False)
        await create_work_item(session, principal, held, request, initiated_by=initiated_by)
    assert await activity() == ({(ADMIN, "console"): 1} if counted else {})


async def test_nothing_is_recorded_without_a_door_or_for_another(client: AsyncClient, admin: str) -> None:
    """A worker, a schedule or a webhook acts for a person whom nobody authenticated there."""
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_activity import record_activity, state_door

    from .kits.usage import org_id_of

    org_id = await org_id_of()
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        assert await record_activity(session, org_id, user.id) is False
        assert await record_activity(session, org_id, user.id, through="code_session") is False
        state_door(session, "somebody-else", "console")
        assert await record_activity(session, org_id, user.id) is False
        with pytest.raises(ValueError, match="unknown door"):
            state_door(session, user.id, "fax")
    assert await activity() == {}


async def test_an_action_that_is_rolled_back_was_not_one(client: AsyncClient, admin: str) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_activity import record_activity, state_door

    from .kits.usage import org_id_of

    org_id = await org_id_of()
    with pytest.raises(RuntimeError):
        async with session_scope(orgs="*") as session:
            user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
            state_door(session, user.id, "console")
            assert await record_activity(session, org_id, user.id) is True
            raise RuntimeError("the action failed")
    assert await activity() == {}


# ───────────────────────── two accounts of one person ─────────────────────────


async def test_merging_two_accounts_adds_the_months_both_were_active_in(
    client: AsyncClient, admin: str
) -> None:
    from datetime import date

    from sqlalchemy import select
    from tranibor_api.db.models.usage import UsageActivity
    from tranibor_api.db.session import session_scope

    from .kits.usage import org_id_of, were_active

    org_id = await org_id_of()
    june, july = date(2026, 6, 1), date(2026, 7, 1)
    ids = await were_active(
        org_id,
        june,
        [("old@b.test", "console", None), ("old@b.test", "mcp", None), ("new@b.test", "console", None)],
    )
    await were_active(org_id, july, [("old@b.test", "console", None)])
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(UsageActivity).where(UsageActivity.month == june))).scalars()
        for row in rows:
            if row.user_id == ids["old@b.test"]:
                row.first_at -= timedelta(hours=3)
                row.last_at += timedelta(days=4)
                row.actions = 5
    merged = await client.post(f"/api/v1/platform/users/{ids['old@b.test']}/merge-into/{ids['new@b.test']}")
    assert merged.status_code == 200, merged.text
    assert merged.json()["moved"]["usage_activity"] == 2 and merged.json()["dropped"]["usage_activity"] == 1
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(UsageActivity))).scalars().all()
        assert {(row.user_id, row.month, row.door): row.actions for row in rows} == {
            (ids["new@b.test"], june, "console"): 6,
            (ids["new@b.test"], june, "mcp"): 5,
            (ids["new@b.test"], july, "console"): 1,
        }
        both = next(row for row in rows if row.actions == 6)
        assert (both.first_at.hour, both.last_at.day) == (6, 6)
