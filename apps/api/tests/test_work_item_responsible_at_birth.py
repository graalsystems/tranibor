"""Each door sets the responsible person at birth (S89-77, ADR 0247 §7).

The console and REST say `me` or a member's address; a person who confirms a launch or an event proposal
carries the work item they just started; an HTTP trigger's pointer only offers it; an address that names
nobody who may hold the item is refused and nothing is created. Whatever the door, a person who did not make
the gesture themself is only offered the item (or, in a personal space, nothing), and every door that names
a holder leaves a `birth` row in the history, an audit row and an event.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient
from sqlalchemy import func, select, update
from tranibor_api.config import Settings, get_settings

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import work_items
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_release_channels import token_client
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_launches import _bound, _conversation, _propose
from .test_event_proposals import _proposed, door, people  # noqa: F401
from .test_event_rules import intake_clock  # noqa: F401
from .test_mcp_door import _internal_tracker, _rpc, _token, _tool
from .test_triggers import _call, _received
from .test_triggers import _project as _trigger_project
from .test_triggers import _token as _trigger_token

ADMIN = "admin@northwind.dev"
ADA, VIEW = "ada@northwind.dev", "viewer@northwind.dev"
ME = "/api/v1/me/conversations"
PROPOSALS = "/api/v1/me/event-proposals"
SNOW = {"sys_id": "a1", "number": "INC1", "short_description": "Disk full", "category": "ops"}


async def _create(client: AsyncClient, project: dict[str, Any], **body: Any) -> Any:
    await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    return await client.post(
        f"/api/v1/projects/{project['id']}/work-items",
        json={"title": "Renew the lease", "start": False, **body},
    )


async def _user_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == email))).scalar_one())


async def _holder(item: str) -> tuple[str | None, str | None, str | None]:
    """The holder's e-mail, state and source, as the database keeps them."""
    from tranibor_api.db.models import User, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item)
        assert row is not None
        if row.responsible_user_id is None:
            assert (row.responsible_state, row.responsible_since, row.responsible_source) == (
                None,
                None,
                None,
            )
            return None, None, None
        user = await session.get(User, row.responsible_user_id)
        assert user is not None
        return user.email, row.responsible_state, row.responsible_source


async def _history(item: str) -> list[tuple[str, str | None, str | None, str | None, str]]:
    """Each history row: the gesture, the holder given, its state, its source and the credential."""
    from tranibor_api.db.models import WorkItemResponsibility
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(WorkItemResponsibility)
                .where(WorkItemResponsibility.work_item_id == item)
                .order_by(WorkItemResponsibility.at)
            )
        ).scalars()
        return [(r.gesture, r.to_user_id, r.state, r.source, r.via) for r in rows]


async def _count(model: Any) -> int:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return int((await session.execute(select(func.count()).select_from(model))).scalar_one())


# ───────────────────────────── the console and REST ─────────────────────────────


async def test_a_person_session_that_says_me_is_accepted_and_leaves_its_trace(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AuditLog, Event
    from tranibor_api.db.session import session_scope

    created = await _create(client, project, responsible="me")
    assert created.status_code == 201, created.text
    held = created.json()["responsible"]
    assert (held["email"], held["state"], held["source"]) == (ADMIN, "accepted", "door")
    item = created.json()["id"]
    assert created.json()["initiated_by"] == f"person:{ADMIN}", "the initiator stays what the door wrote"
    assert await _holder(item) == (ADMIN, "accepted", "door")
    me = await _user_id(ADMIN)
    assert await _history(item) == [("birth", me, "accepted", "door", "cookie")]
    async with session_scope(orgs="*") as session:
        actions = (
            (await session.execute(select(AuditLog.action).where(AuditLog.target_id == item))).scalars().all()
        )
        gestures = [
            (e.payload["gesture"], e.payload["state"], e.payload["to_user_id"])
            for e in (await session.execute(select(Event).where(Event.work_item_id == item))).scalars()
            if e.type == "tranibor.workitem.responsible_changed"
        ]
    assert "workitem.responsible.birth" in actions and "workitem.create" in actions
    assert gestures == [("birth", "accepted", me)]


async def test_a_member_s_address_is_offered_to_them_and_nothing_is_the_default(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await add_member(client, ADA, "contributor")
    await as_user(client, ADMIN)
    offered = await _create(client, project, responsible=ADA.upper())
    assert offered.status_code == 201, offered.text
    held = offered.json()["responsible"]
    assert (held["email"], held["state"], held["source"]) == (ADA, "offered", "door")
    ((gesture, to, state, source, via),) = await _history(offered.json()["id"])
    assert (gesture, to, state, source, via) == ("birth", await _user_id(ADA), "offered", "door", "cookie")

    nobody = await _create(client, project)
    assert nobody.status_code == 201 and nobody.json()["responsible"] is None
    assert await _history(nobody.json()["id"]) == [], "a work item nobody holds has no history"
    explicit = await _create(client, project, responsible=None)
    assert explicit.json()["responsible"] is None


async def test_a_token_that_says_me_is_only_offered(
    client: AsyncClient, admin: str, project: dict[str, Any], app: Any
) -> None:
    await _create(client, project)  # the internal tracker
    async with await token_client(app, client) as machine:
        created = await machine.post(
            f"/api/v1/projects/{project['id']}/work-items",
            json={"title": "From CI", "start": False, "responsible": "me"},
        )
    assert created.status_code == 201, created.text
    held = created.json()["responsible"]
    assert (held["email"], held["state"], held["source"]) == (ADMIN, "offered", "door")
    ((gesture, _, state, _, via),) = await _history(created.json()["id"])
    assert (gesture, state) == ("birth", "offered") and via != "cookie", (
        "an API token is not a person session"
    )


async def test_an_unknown_address_is_refused_and_nothing_is_created(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AuditLog, WorkItem, WorkItemResponsibility

    await add_member(client, VIEW, "viewer")
    await add_member(client, ADA, "contributor", "billing-api")
    await as_user(client, ADMIN)
    await _create(client, project)
    before = await _count(WorkItem)
    for who, condition in (
        ("stranger@elsewhere.dev", "not_a_member"),
        (VIEW, "no_item_control"),
        ("bot@northwind.dev", "not_a_member"),
    ):
        refused = await _create(client, project, responsible=who)
        assert refused.status_code == 422, (who, refused.text)
        assert refused.json()["code"] == "cannot_hold" and condition in refused.text, (who, refused.text)
    assert await _count(WorkItem) == before, "nothing was created"
    assert await _count(WorkItemResponsibility) == 0
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        births = (
            await session.execute(select(AuditLog.id).where(AuditLog.action == "workitem.responsible.birth"))
        ).all()
    assert births == []


async def test_a_machine_account_is_refused_even_when_it_is_the_one_asking(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """`me` from a principal that is not a person names nobody who may hold the item."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    await _create(client, project)
    async with session_scope(orgs="*") as session:
        await session.execute(update(User).where(User.email == ADMIN).values(is_service=True))
    refused = await _create(client, project, responsible="me")
    assert refused.status_code == 422 and refused.json()["code"] == "cannot_hold", refused.text
    assert "not_a_person" in refused.text


async def test_a_principal_that_is_not_a_user_row_is_refused_when_it_says_me(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """An agent or system principal is no person: `me` is `not_a_person` even before `why_not_hold` runs."""
    import pytest
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.services.responsibility import birth_holder

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        for kind in ("agent", "system"):
            agent = Principal(user_id=await _user_id(ADMIN), email=ADMIN, kind=kind)
            with pytest.raises(ApiError) as caught:
                await birth_holder(session, agent, row, "me")
            assert "names none" in str(caught.value.detail), "the explicit guard, not `why_not_hold`"


# ───────────────────────────── the MCP door ─────────────────────────────


async def test_the_mcp_door_offers_what_it_names_and_never_accepts(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _internal_tracker(client, project)
    token = await _token(client, "mcp:write")
    client.cookies.clear()
    made = (
        await _tool(
            client, token, "create_work_item", project="northwind:billing-api", title="Hi", responsible="me"
        )
    )["result"]
    assert made["isError"] is False, made
    assert await _holder(made["structuredContent"]["work_item"]) == (ADMIN, "offered", "door")

    refused = (
        await _tool(
            client,
            token,
            "create_work_item",
            project="northwind:billing-api",
            title="Hi",
            responsible="stranger@elsewhere.dev",
        )
    )["result"]
    assert refused["isError"] is True and "names nobody who may hold" in str(refused)
    tools = (await _rpc(client, token, "tools/list")).json()["result"]["tools"]
    create = next(t for t in tools if t["name"] == "create_work_item")
    assert "responsible" in create["inputSchema"]["properties"]


# ───────────────────────────── a launch or an event proposal, confirmed ─────────────────────────────


async def test_a_launch_confirmed_by_a_person_makes_them_responsible(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _bound(client, project, offline)
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation)
    confirmed = await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    (item,) = await work_items()
    assert await _holder(item.id) == (ADMIN, "accepted", "launch")
    assert item.initiated_by == f"person:{ADMIN}"
    assert [h[0] for h in await _history(item.id)] == ["birth"]


async def test_a_launch_confirmed_through_a_legacy_token_is_only_offered(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, app: Any
) -> None:
    await _bound(client, project, offline)
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation)
    app.dependency_overrides[get_settings] = lambda: Settings(legacy_decision_routes="conversation_actions")
    try:
        async with await token_client(app, client) as machine:
            confirmed = await machine.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert confirmed.status_code == 200, confirmed.text
    (item,) = await work_items()
    assert await _holder(item.id) == (ADMIN, "offered", "launch"), "a token confirms nothing in person"


async def test_a_launch_confirmed_through_a_legacy_token_in_a_personal_space_offers_nothing(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, app: Any
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    await _bound(client, project, offline)
    conversation = await _conversation()
    (action,) = await _propose(client, upstream, conversation)
    async with session_scope(orgs="*") as session:
        owner = await _user_id(ADMIN)
        # one personal space per owner: the one the sign-in made gives way to this one
        await session.execute(
            update(Project).where(Project.owner_user_id == owner).values(kind="shared", owner_user_id=None)
        )
        await session.execute(
            update(Project).where(Project.id == project["id"]).values(kind="personal", owner_user_id=owner)
        )
    app.dependency_overrides[get_settings] = lambda: Settings(legacy_decision_routes="conversation_actions")
    try:
        async with await token_client(app, client) as machine:
            confirmed = await machine.post(f"{ME}/{conversation}/actions/{action['id']}/confirm")
    finally:
        app.dependency_overrides.pop(get_settings, None)
    assert confirmed.status_code == 200, confirmed.text
    (item,) = await work_items()
    assert await _holder(item.id) == (None, None, None), "a personal space offers nothing, whatever the door"
    assert await _history(item.id) == []


async def test_an_event_proposal_confirmed_by_a_person_makes_them_responsible(
    door: AsyncClient, people: dict[str, AsyncClient]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    ann = people["ann"]
    pid = await _proposed(door, ann)
    done = await ann.post(f"{PROPOSALS}/{pid}/confirm")
    assert done.status_code == 200, done.text
    async with session_scope(orgs="*") as session:
        item = (await session.execute(select(WorkItem))).scalar_one()
    assert await _holder(item.id) == ("ann@northwind.dev", "accepted", "event")
    assert item.initiated_by == "person:ann@northwind.dev"
    assert [(h[0], h[2], h[3], h[4]) for h in await _history(item.id)] == [
        ("birth", "accepted", "event", "cookie")
    ]


# ───────────────────────────── a trigger's pointer ─────────────────────────────


async def _trigger_in(client: AsyncClient, responsible: str | None, slug: str = "desk") -> dict[str, Any]:
    from . import test_triggers

    original = test_triggers.TRIGGERS
    test_triggers.TRIGGERS = [
        {
            "name": "incident",
            "title": "{/number}",
            "key": "/sys_id",
            "workflow": "incident",
            "fields": {"number": "/number"},
        }
        | ({"responsible": responsible} if responsible else {})
    ]
    try:
        return await _trigger_project(client, slug)
    finally:
        test_triggers.TRIGGERS = original


async def test_a_trigger_pointer_only_offers(client: AsyncClient, admin: str) -> None:
    await add_member(client, ADA, "contributor")
    await as_user(client, ADMIN)
    project = await _trigger_in(client, ADA)
    minted = await _trigger_token(client, project, "incident")
    answer = await _call(client, "incident", minted["token"], SNOW)
    assert answer.status_code == 202, answer.text
    assert answer.json()["outcome"] == "created_work_item"
    key = answer.json()["work_item_id"]
    assert await _holder(key) == (ADA, "offered", "trigger")
    ((gesture, to, state, source, via),) = await _history(key)
    assert (gesture, to, state, source) == ("birth", await _user_id(ADA), "offered", "trigger")
    assert via != "cookie", "no person made the gesture"
    (received,) = await _received(client, project)
    assert received["outcome"] == "created_work_item"


async def test_a_trigger_pointer_that_names_nobody_gives_an_item_nobody_holds(
    client: AsyncClient, admin: str
) -> None:
    await add_member(client, VIEW, "viewer")
    await as_user(client, ADMIN)
    for slug, who in (("desk", "stranger@elsewhere.dev"), ("desk2", VIEW)):
        project = await _trigger_in(client, who, slug)
        minted = await _trigger_token(client, project, "incident")
        answer = await client.post(
            f"/api/v1/webhooks/triggers/northwind/{slug}/incident",
            json=SNOW,
            headers={"Authorization": f"Bearer {minted['token']}"},
        )
        assert answer.status_code == 202, answer.text
        ack = answer.json()
        assert ack["outcome"] == "responsible_not_offered" and ack["work_item_id"], ack
        assert await _holder(ack["work_item_id"]) == (None, None, None), "never guessed"
        assert await _history(ack["work_item_id"]) == []
        outcomes = [r["outcome"] for r in await _received(client, project)]
        assert outcomes == ["responsible_not_offered"], outcomes
        assert "responsible_not_offered" in str(
            [r.get("summary") for r in await _received(client, project)]
        ), "the received-event summary says why nobody was offered"


async def test_a_trigger_without_a_pointer_leaves_nobody(client: AsyncClient, admin: str) -> None:
    project = await _trigger_in(client, None)
    minted = await _trigger_token(client, project, "incident")
    answer = await _call(client, "incident", minted["token"], SNOW)
    assert answer.status_code == 202 and answer.json()["outcome"] == "created_work_item"
    assert await _holder(answer.json()["work_item_id"]) == (None, None, None)


# ───────────────────────────── a personal space ─────────────────────────────


async def _personal(client: AsyncClient, project: dict[str, Any], owner: str) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    # The tracker first: the project frame's connectors are not a space's (ADR 0348 §5).
    await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Project)
            .where(Project.id == project["id"])
            .values(kind="personal", owner_user_id=await _user_id(owner))
        )


async def test_a_scheduled_item_in_a_personal_space_offers_nothing(
    client: AsyncClient, admin: str, project: dict[str, Any], app: Any
) -> None:
    """The owner is the space's work owner anyway: a token, a schedule or a trigger offers nothing, so no
    notice and no pending entry; the owner's own person session accepts."""
    await _personal(client, project, ADMIN)
    async with await token_client(app, client) as machine:
        # a token that even asks for `me`: still nobody, never an offer
        by_token = await machine.post(
            f"/api/v1/projects/{project['id']}/work-items",
            json={"title": "Scheduled", "start": False, "responsible": "me"},
        )
        plain = await machine.post(
            f"/api/v1/projects/{project['id']}/work-items", json={"title": "Scheduled 2", "start": False}
        )
    for response in (by_token, plain):
        assert response.status_code == 201, response.text
        assert response.json()["responsible"] is None
        assert await _history(response.json()["id"]) == []

    owner = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Mine", "start": False}
    )
    assert owner.status_code == 201, owner.text
    assert await _holder(owner.json()["id"]) == (ADMIN, "accepted", "door")
    assert [h[0] for h in await _history(owner.json()["id"])] == ["birth"]


async def test_a_trigger_in_a_personal_space_offers_nothing(client: AsyncClient, admin: str) -> None:
    """The pointer names the owner, who may hold the item; only the personal-space rule stops the offer."""
    project = await _trigger_in(client, ADMIN)
    # Minted first: a trigger's token is a route of the project frame, which a space is not (ADR 0348 §5).
    minted = await _trigger_token(client, project, "incident")
    await _personal(client, project, ADMIN)
    answer = await _call(client, "incident", minted["token"], SNOW)
    assert answer.status_code == 202, answer.text
    ack = answer.json()
    assert ack["outcome"] == "responsible_not_offered" and ack["work_item_id"], ack
    assert await _holder(ack["work_item_id"]) == (None, None, None)
    assert await _history(ack["work_item_id"]) == []


async def test_a_personal_space_offers_nobody_but_its_owner(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await add_member(client, ADA, "contributor")
    await as_user(client, ADMIN)
    await _personal(client, project, ADMIN)
    refused = await client.post(
        f"/api/v1/projects/{project['id']}/work-items",
        json={"title": "For Ada", "start": False, "responsible": ADA},
    )
    assert refused.status_code == 422 and "not_the_owner" in refused.text, refused.text
