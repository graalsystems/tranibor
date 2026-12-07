"""My work: `GET /me/work-items` and the board's `responsible` filter (S89-80, ADR 0247 §11).

What a person holds or is offered, across the organisation's projects, readable and holdable items only;
and the board's Mine, Unheld and holder views, which never tell a person who holds what they may not read.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user, make_project

ADA, GRACE, VIEW = "ada@northwind.dev", "grace@northwind.dev", "viewer@northwind.dev"
CLAIM, OFFER = "/responsible/claim", "/responsible/offer"


async def _born(client: AsyncClient, project: dict[str, Any], title: str) -> str:
    pid = project["id"]
    await client.put(f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}})
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": title, "start": False})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _as_claims(client: AsyncClient, email: str, item: str) -> None:
    await as_user(client, email)
    claimed = await client.post(f"/api/v1/work-items/{item}{CLAIM}")
    assert claimed.status_code == 200, claimed.text


async def _offer(client: AsyncClient, item: str, to: str) -> None:
    await as_user(client, ADMIN)
    offered = await client.post(f"/api/v1/work-items/{item}{OFFER}", json={"to": to, "reason": "your turn"})
    assert offered.status_code == 200, offered.text


async def _mine(client: AsyncClient, email: str, **params: Any) -> dict[str, Any]:
    await as_user(client, email)
    response = await client.get("/api/v1/me/work-items", params=params)
    assert response.status_code == 200, response.text
    return dict(response.json())


def _titles(page: dict[str, Any]) -> list[str]:
    return [entry["title"] for entry in page["items"]]


async def _user_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == email))).scalar_one())


async def _team(client: AsyncClient) -> None:
    await add_member(client, ADA, "contributor")
    await add_member(client, GRACE, "contributor")
    await add_member(client, VIEW, "viewer")


async def test_my_work_lists_only_what_i_hold_and_what_is_offered_to_me(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    other = await make_project(client, "hr-tools")
    mine = await _born(client, project, "Mine, taken")
    offered = await _born(client, project, "Mine, offered")
    abroad = await _born(client, other, "Mine, in the other project")
    await _born(client, project, "Nobody's")
    theirs = await _born(client, project, "Grace's")
    await _as_claims(client, ADA, mine)
    await _as_claims(client, ADA, abroad)
    await _as_claims(client, GRACE, theirs)
    await _offer(client, offered, ADA)

    page = await _mine(client, ADA)
    assert _titles(page) == ["Mine, offered", "Mine, in the other project", "Mine, taken"], (
        "the latest change first, whatever the project"
    )
    assert {entry["title"]: entry["responsible"]["state"] for entry in page["items"]} == {
        "Mine, taken": "accepted",
        "Mine, offered": "offered",
        "Mine, in the other project": "accepted",
    }
    assert {entry["responsible"]["can_hold"] for entry in page["items"]} == {True}
    assert _titles(await _mine(client, GRACE)) == ["Grace's"]
    assert (await _mine(client, ADMIN))["items"] == [], "the administrator holds nothing"
    assert (await _mine(client, VIEW))["items"] == []


async def test_my_work_is_newest_change_first_and_paged(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    first = await _born(client, project, "First")
    second = await _born(client, project, "Second")
    third = await _born(client, project, "Third")
    for item in (first, second, third):
        await _as_claims(client, ADA, item)
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(3):
        page = await _mine(client, ADA, limit=1, **({"cursor": cursor} if cursor else {}))
        assert len(page["items"]) == 1
        seen += _titles(page)
        cursor = page["meta"]["next_cursor"]
        if not page["meta"]["has_more"]:
            break
    assert seen == ["Third", "Second", "First"]
    assert cursor is None


async def test_a_closed_item_and_an_item_the_holder_may_no_longer_hold_are_not_listed(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _team(client)
    done = await _born(client, project, "Done")
    marked = await _born(client, project, "Salary bands")
    kept = await _born(client, project, "Kept")
    for item in (done, marked, kept):
        await _as_claims(client, ADA, item)
    assert len((await _mine(client, ADA))["items"]) == 3

    await as_user(client, ADMIN)
    created = await client.post(f"{ORG}/knowledge", json={"slug": "hr", "name": "HR", "restricted": True})
    assert created.status_code == 201, created.text
    async with session_scope(orgs="*") as session:
        (await session.get(WorkItem, done)).closed_at = utcnow()  # type: ignore[union-attr]
        (await session.get(WorkItem, marked)).restricted_knowledge = ["hr"]  # type: ignore[union-attr]
    assert _titles(await _mine(client, ADA)) == ["Kept"]


async def test_an_item_is_not_listed_once_its_holder_loses_the_role_that_lets_them_hold_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    await _team(client)
    lowered = await _born(client, project, "Role lowered")
    await _as_claims(client, ADA, lowered)
    assert _titles(await _mine(client, ADA)) == ["Role lowered"]
    ada = await _user_id(ADA)

    # The role changes under the item (the API lowering releases it in the same transaction, ADR 0247 §6;
    # this is the row left behind when that did not run, so the list must still not show it).
    async with session_scope(orgs="*") as session:
        membership = (await session.execute(select(Membership).where(Membership.user_id == ada))).scalar_one()
        membership.role = "viewer"  # reads, but holds no `item:control`
    assert (await _mine(client, ADA))["items"] == [], "a viewer may not hold it"
    async with session_scope(orgs="*") as session:
        membership = (await session.execute(select(Membership).where(Membership.user_id == ada))).scalar_one()
        membership.role = "contributor"
    assert _titles(await _mine(client, ADA)) == ["Role lowered"], "the role back, the item is listed again"


async def test_an_item_of_another_persons_personal_space_is_not_listed(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    await _team(client)
    theirs = await _born(client, project, "In Grace's space")
    own = await _born(client, project, "In Ada's space")
    await _as_claims(client, ADA, theirs)
    await _as_claims(client, ADA, own)
    other = await make_project(client, "ada-space")
    in_own = await _born(client, other, "In Ada's own space")
    await _as_claims(client, ADA, in_own)
    assert len((await _mine(client, ADA))["items"]) == 3
    async with session_scope(orgs="*") as session:
        shared = await session.get(Project, project["id"])
        shared.kind, shared.owner_user_id = "personal", await _user_id(GRACE)  # type: ignore[union-attr]
        mine = await session.get(Project, other["id"])
        mine.kind, mine.owner_user_id = "personal", await _user_id(ADA)  # type: ignore[union-attr]
    assert _titles(await _mine(client, ADA)) == ["In Ada's own space"], (
        "only the owner holds work in a personal space"
    )


async def test_a_page_is_filled_from_the_items_that_stay(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api import keyset
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await _team(client)
    ids = {title: await _born(client, project, title) for title in ("One", "Two", "Three", "Four")}
    for title in ("One", "Two", "Three", "Four"):
        await _as_claims(client, ADA, ids[title])
    async with session_scope(orgs="*") as session:
        for title in ("Three", "Two"):  # the middle of the list is closed
            (await session.get(WorkItem, ids[title])).closed_at = utcnow()  # type: ignore[union-attr]
    monkeypatch.setattr(keyset, "SCAN_BATCH", 1)  # every fill crosses several batches
    first = await _mine(client, ADA, limit=1)
    assert _titles(first) == ["Four"] and first["meta"]["has_more"] is True
    second = await _mine(client, ADA, limit=1, cursor=first["meta"]["next_cursor"])
    assert _titles(second) == ["One"], "the hidden items are skipped, never an empty page"
    assert second["meta"]["has_more"] is False
    both = await _mine(client, ADA, limit=2)
    assert _titles(both) == ["Four", "One"] and both["meta"]["has_more"] is False
    await as_user(client, ADA)
    url = f"/api/v1/projects/{project['id']}/work-items"
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(5):  # the board's filter pages to its end, hidden rows or not
        params: dict[str, Any] = {"responsible": "me", "limit": 1}
        if cursor:
            params["cursor"] = cursor
        board = await client.get(url, params=params)
        assert board.status_code == 200, board.text
        seen += _titles(board.json())
        cursor = board.json()["meta"]["next_cursor"]
        if not board.json()["meta"]["has_more"]:
            break
    assert cursor is None and sorted(seen) == sorted(set(seen)) and "Four" in seen and "One" in seen


async def test_the_board_filters_mine_unheld_and_a_person(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    ada_item = await _born(client, project, "Ada's")
    offered = await _born(client, project, "Offered to Ada")
    grace_item = await _born(client, project, "Grace's")
    await _born(client, project, "Nobody's")
    await _as_claims(client, ADA, ada_item)
    await _as_claims(client, GRACE, grace_item)
    await _offer(client, offered, ADA)
    url = f"/api/v1/projects/{project['id']}/work-items"

    async def titles(as_who: str, chosen: str) -> list[str]:
        await as_user(client, as_who)
        response = await client.get(url, params={"responsible": chosen})
        assert response.status_code == 200, response.text
        return sorted(_titles(response.json()))

    assert await titles(ADA, "me") == ["Ada's", "Offered to Ada"]
    assert await titles(GRACE, "me") == ["Grace's"]
    assert await titles(ADA, "none") == ["Nobody's"]
    assert await titles(ADA, await _user_id(GRACE)) == ["Grace's"]
    assert await titles(ADA, "no-such-person") == []
    await as_user(client, ADA)
    assert len((await client.get(url)).json()["items"]) == 4, "without the filter, every work item"


async def test_the_filter_does_not_tell_who_holds_what_the_caller_may_not_read(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _team(client)
    secret = await _born(client, project, "Salary bands")
    await _as_claims(client, ADA, secret)
    await as_user(client, ADMIN)
    created = await client.post(f"{ORG}/knowledge", json={"slug": "hr", "name": "HR", "restricted": True})
    assert created.status_code == 201, created.text
    async with session_scope(orgs="*") as session:
        (await session.get(WorkItem, secret)).restricted_knowledge = ["hr"]  # type: ignore[union-attr]
    ada = await _user_id(ADA)
    url = f"/api/v1/projects/{project['id']}/work-items"
    await as_user(client, GRACE)
    assert (await client.get(url, params={"responsible": ada})).json()["items"] == [], (
        "a member who may not read the item does not learn, by asking, that Ada holds it"
    )
    listed = (await client.get(url)).json()["items"]
    redacted = [entry for entry in listed if entry["redacted"]]
    assert [entry["title"] for entry in redacted] == ["Salary bands"]
    assert all(entry.get("responsible") is None for entry in redacted)
    await as_user(client, ADMIN)
    assert _titles((await client.get(url, params={"responsible": ada})).json()) == ["Salary bands"]
