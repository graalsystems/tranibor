"""Take charge, hand over, accept, refuse and release a work item (S89-76, ADR 0247 §2-§6).

Each gesture is a compare-and-set on the holder and the state; `accepted` is only ever the holder's own
gesture, from a person session with a fresh authentication; every gesture leaves a history row, an audit row
and an event; and a membership that ends, or loses `item:control`, releases what the person held, even when
a gesture races it (`release_after_membership`).
"""

from __future__ import annotations

import time
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_api.errors import ApiError

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user
from .conftest import SUITE_ON_POSTGRES, without_postgres
from .kits.spaces import become_space

ADA, GRACE, LINUS, VIEW = (
    "ada@northwind.dev",
    "grace@northwind.dev",
    "linus@northwind.dev",
    "viewer@northwind.dev",
)
CLAIM, OFFER, ACCEPT, REFUSE, RELEASE = (
    "/responsible/claim",
    "/responsible/offer",
    "/responsible/accept",
    "/responsible/refuse",
    "/responsible/release",
)


async def _born(client: AsyncClient, project: dict[str, Any], title: str = "Renew the lease") -> str:
    pid = project["id"]
    await client.put(f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}})
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": title, "start": False})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _gesture(client: AsyncClient, item: str, gesture: str, body: dict[str, Any] | None = None) -> Any:
    return await client.post(f"/api/v1/work-items/{item}{gesture}", json=body)


async def _team(client: AsyncClient) -> None:
    for email in (ADA, GRACE, LINUS):
        await add_member(client, email, "contributor")
    await add_member(client, VIEW, "viewer")


async def _user_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == email))).scalar_one())


async def _token_client(app: Any, client: AsyncClient) -> AsyncClient:
    token = (await client.post("/api/v1/me/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


async def _history(client: AsyncClient, item: str) -> list[dict[str, Any]]:
    response = await client.get(f"/api/v1/work-items/{item}/responsibility")
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


async def _holder(client: AsyncClient, item: str) -> dict[str, Any] | None:
    held = (await client.get(f"/api/v1/work-items/{item}")).json()["responsible"]
    return dict(held) if held else None


async def _by_default(client: AsyncClient, item: str) -> bool:
    """The project's rule offered it to the tech lead, here the administrator (ADR 0403)."""
    held = await _holder(client, item) or {}
    return (held.get("email"), held.get("state"), held.get("source")) == (ADMIN, "offered", "default")


async def _close(item: str) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item)
        assert row is not None
        row.closed_at = utcnow()


async def test_a_claim_from_a_person_session_is_accepted_and_leaves_its_trace(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    ada = await _user_id(ADA)
    claimed = await _gesture(client, item, CLAIM)
    assert claimed.status_code == 200, claimed.text
    held = claimed.json()["responsible"]
    assert (held["user_id"], held["state"], held["source"], held["can_hold"]) == (
        ada,
        "accepted",
        "claim",
        True,
    )
    assert claimed.json()["initiated_by"] == "person:admin@northwind.dev", (
        "the initiator stays what the door wrote"
    )

    again = await _gesture(client, item, CLAIM)
    assert again.status_code == 200 and again.json()["responsible"]["since"] == held["since"]
    born, entry = await _history(client, item)
    assert (born["gesture"], born["source"], born["to"]["email"]) == ("birth", "default", ADMIN)
    assert (entry["gesture"], entry["state"], entry["source"], entry["via"]) == (
        "claim",
        "accepted",
        "claim",
        "cookie",
    )
    assert entry["from"]["email"] == ADMIN and entry["to"]["email"] == ADA and entry["by"]["user_id"] == ada

    audit = await _audit(client, "workitem.responsible.claim")
    assert len(audit) == 1, "a repeated claim writes nothing more"
    assert (await _events(item))[1:] == [("claim", ada, "accepted")]


async def _audit(client: AsyncClient, action: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars().all()
        return [dict(row.payload) | {"actor": row.actor_id} for row in rows]


async def _events(item: str) -> list[tuple[Any, ...]]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(select(Event).where(Event.work_item_id == item).order_by(Event.ts))
        ).scalars()
        return [
            (row.payload["gesture"], row.payload["to_user_id"], row.payload["state"])
            for row in rows
            if row.type.endswith("workitem.responsible_changed")
        ]


async def test_an_api_token_claim_is_not_accepted(
    app: Any, client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item = await _born(client, project)
    async with await _token_client(app, client) as machine:
        claimed = await _gesture(machine, item, CLAIM)
        assert claimed.status_code == 200, claimed.text
        assert claimed.json()["responsible"]["state"] == "offered", "a token is only offered the item"
        accepted = await _gesture(machine, item, ACCEPT)
        assert accepted.status_code == 403 and accepted.json()["code"] == "decision_requires_session"
    assert (await _holder(client, item) or {})["state"] == "offered"
    # The same person, from their own session, accepts.
    assert (await _gesture(client, item, ACCEPT)).json()["responsible"]["state"] == "accepted"


async def test_accepting_needs_a_fresh_authentication(
    client: AsyncClient, admin: str, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness

    item = await _born(client, project)
    later = time.time() + 11 * 60
    monkeypatch.setattr(freshness.time, "time", lambda: later)
    old = await _gesture(client, item, CLAIM)
    assert old.status_code == 401 and old.json()["errors"][0]["error"] == "step_up_required"
    assert await _by_default(client, item) and len(await _history(client, item)) == 1, "nothing was written"
    monkeypatch.undo()
    await _gesture(client, item, OFFER, {"to": ADMIN, "reason": "me, then"})
    monkeypatch.setattr(freshness.time, "time", lambda: later)
    stale = await _gesture(client, item, ACCEPT)
    assert stale.status_code == 401 and stale.json()["errors"][0]["error"] == "step_up_required"
    assert (await _holder(client, item) or {})["state"] == "offered"
    monkeypatch.undo()
    assert (await _gesture(client, item, ACCEPT)).status_code == 200


async def test_nobody_accepts_for_someone_else(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    assigned = await _gesture(client, item, OFFER, {"to": ADA, "reason": "yours, you know the lease"})
    assert assigned.status_code == 200, assigned.text
    assert (assigned.json()["responsible"]["state"], assigned.json()["responsible"]["source"]) == (
        "offered",
        "assign",
    )
    # The administrator who assigned it does not accept for Ada, nor does anyone else.
    assert (await _gesture(client, item, ACCEPT)).status_code == 403
    await as_user(client, GRACE)
    assert (await _gesture(client, item, ACCEPT)).status_code == 403
    assert (await _holder(client, item) or {})["state"] == "offered"
    await as_user(client, ADA)
    done = await _gesture(client, item, ACCEPT)
    assert done.status_code == 200 and done.json()["responsible"]["state"] == "accepted"
    assert done.json()["responsible"]["source"] == "assign", "the source that named them stays"
    assert [e["gesture"] for e in await _history(client, item)] == ["birth", "assign", "accept"]


async def test_a_contributor_cannot_take_an_item_someone_holds(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    await as_user(client, GRACE)
    taken = await _gesture(client, item, CLAIM)
    assert taken.status_code == 409 and taken.json()["code"] == "already_held"
    await as_user(client, ADMIN)  # a project owner's claim is no hand-over either
    assert (await _gesture(client, item, CLAIM)).status_code == 409
    # The holder's own release makes it free again; an offer is held as well.
    await as_user(client, ADA)
    assert (await _gesture(client, item, RELEASE)).status_code == 200
    await as_user(client, ADMIN)
    await _gesture(client, item, OFFER, {"to": LINUS, "reason": "linus"})
    await as_user(client, GRACE)
    assert (await _gesture(client, item, CLAIM)).status_code == 409
    assert (await _holder(client, item) or {})["user_id"] == await _user_id(LINUS)


async def test_two_claims_make_one_holder(client: AsyncClient, admin: str, project: dict[str, Any]) -> None:
    """A claim is a compare-and-set on what the caller read: a claim that read the item before another's
    commit writes nothing and is 409, whoever the second one is."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user
    from tranibor_api.services import responsibility

    await _team(client)
    item_id = await _born(client, project)
    grace = await _user_id(GRACE)
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import User

        stale = await session.get(WorkItem, item_id)
        row = await session.get(Project, project["id"])
        user = await session.get(User, await _user_id(ADA))
        assert stale is not None and row is not None and user is not None
        principal = await principal_for_user(session, user, narrow=False)
        principal.credential, principal.authenticated_at = "cookie", int(time.time())
        # Grace's claim commits between Ada's read and Ada's write.
        async with session_scope(orgs="*") as other:
            winner = await other.get(WorkItem, item_id)
            assert winner is not None
            winner.responsible_user_id, winner.responsible_state = grace, "accepted"
            winner.responsible_since, winner.responsible_source = stale.created_at, "claim"
        with pytest.raises(ApiError) as refused:
            await responsibility.claim(session, principal, row, stale)
        assert (refused.value.status_code, refused.value.extra["code"]) == (409, "already_held")
    assert (await _holder(client, item_id) or {})["user_id"] == grace
    assert [e["gesture"] for e in await _history(client, item_id)] == ["birth"], "the loser wrote no history"


async def test_a_hand_over_needs_a_reason_and_a_member_who_may_hold_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    ada, grace = await _user_id(ADA), await _user_id(GRACE)

    assert (await _gesture(client, item, OFFER, {"to": GRACE, "reason": ""})).status_code == 422
    assert (await _gesture(client, item, OFFER, {"to": GRACE, "reason": "   "})).status_code == 422
    for who in ("nobody@elsewhere.test", VIEW, "00000000-0000-0000-0000-000000000000"):
        refused = await _gesture(client, item, OFFER, {"to": who, "reason": "over to you"})
        assert refused.status_code == 422 and refused.json()["code"] == "cannot_hold", who
    assert (await _holder(client, item) or {})["user_id"] == ada, "a refused hand-over changes nothing"

    await as_user(client, LINUS)  # neither the holder nor an administrator
    assert (await _gesture(client, item, OFFER, {"to": LINUS, "reason": "mine now"})).status_code == 403

    await as_user(client, ADA)
    handed = await _gesture(client, item, OFFER, {"to": GRACE.upper(), "reason": "I am away"})
    assert handed.status_code == 200, handed.text
    assert (
        handed.json()["responsible"]["user_id"] == grace
        and handed.json()["responsible"]["state"] == "offered"
    )
    assert handed.json()["responsible"]["source"] == "handover"
    last = (await _history(client, item))[-1]
    assert (last["gesture"], last["reason"], last["from"]["user_id"], last["by"]["user_id"]) == (
        "handover",
        "I am away",
        ada,
        ada,
    )
    # Ada no longer holds it: she cannot hand it over again.
    assert (await _gesture(client, item, OFFER, {"to": ADA, "reason": "back"})).status_code == 403
    # Only an accepted holder hands over: Grace, offered, cannot.
    await as_user(client, GRACE)
    assert (await _gesture(client, item, OFFER, {"to": LINUS, "reason": "not yet"})).status_code == 403
    audited = await _audit(client, "workitem.responsible.handover")
    assert [a["reason"] for a in audited] == ["I am away"]
    assert (await _events(item))[-1] == ("handover", grace, "offered")


async def test_a_project_owner_assigns_a_held_item_and_says_why(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    await as_user(client, ADMIN)
    assert (await _gesture(client, item, OFFER, {"to": ADMIN, "reason": ""})).status_code == 422
    taken = await _gesture(client, item, OFFER, {"to": ADMIN, "reason": "Ada is on leave"})
    assert taken.status_code == 200, taken.text
    assert taken.json()["responsible"]["email"] == ADMIN, "an administrator may assign it to themself"
    assert (
        taken.json()["responsible"]["state"] == "offered"
        and taken.json()["responsible"]["source"] == "assign"
    )
    entry = (await _history(client, item))[-1]
    assert entry["gesture"] == "assign" and entry["from"]["email"] == ADA


async def test_refusing_and_releasing(client: AsyncClient, admin: str, project: dict[str, Any]) -> None:
    await _team(client)
    item = await _born(client, project)
    await _gesture(client, item, OFFER, {"to": ADA, "reason": "yours"})
    await as_user(client, GRACE)
    assert (await _gesture(client, item, REFUSE)).status_code == 403, "only the person offered refuses"
    await as_user(client, ADA)
    refused = await _gesture(client, item, REFUSE, {"reason": "no time"})
    assert refused.status_code == 200 and await _by_default(client, item), "it goes to the tech lead"
    assert (await _gesture(client, item, REFUSE)).status_code == 403, "it is not offered to them any more"
    entry = (await _history(client, item))[-1]
    assert (entry["gesture"], entry["to"]["email"], entry["state"], entry["source"], entry["reason"]) == (
        "refuse",
        ADMIN,
        "offered",
        "default",
        "no time",
    )

    await _gesture(client, item, CLAIM)
    assert (await _gesture(client, item, REFUSE)).status_code == 409, "an accepted item is released"
    await as_user(client, GRACE)
    assert (await _gesture(client, item, RELEASE, {"reason": "mine"})).status_code == 403
    await as_user(client, ADMIN)
    assert (await _gesture(client, item, RELEASE)).status_code == 422, "an administrator gives a reason"
    freed = await _gesture(client, item, RELEASE, {"reason": "Ada is on leave"})
    assert freed.status_code == 200 and await _by_default(client, item)
    # The administrator is the tech lead here: what nobody else holds is theirs to hand over.
    for gesture in (REFUSE, RELEASE):
        kept = await _gesture(client, item, gesture, {"reason": "again"})
        assert kept.status_code == 409 and kept.json()["code"] == "tech_lead_answers", kept.text
    gestures = [e["gesture"] for e in await _history(client, item)]
    assert gestures == ["birth", "assign", "refuse", "claim", "release"], "a refused gesture writes nothing"
    assert (await _audit(client, "workitem.responsible.release"))[0]["reason"] == "Ada is on leave"
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    assert (await _gesture(client, item, RELEASE)).status_code == 200, "a holder needs no reason"


async def test_a_closed_item_refuses_every_gesture_and_keeps_its_holder(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    await _close(item)
    for gesture, body in (
        (CLAIM, None),
        (ACCEPT, None),
        (REFUSE, None),
        (RELEASE, None),
        (OFFER, {"to": GRACE, "reason": "late"}),
    ):
        closed = await _gesture(client, item, gesture, body)
        assert closed.status_code == 409 and closed.json()["code"] == "work_item_closed", gesture
    await as_user(client, ADMIN)
    assert (await _gesture(client, item, RELEASE, {"reason": "x"})).status_code == 409
    assert (await _holder(client, item) or {})["email"] == ADA, "the record of who carried it"


async def test_a_gesture_is_the_callers_to_make(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """A viewer cannot take charge (422, naming the condition); a work item that does not exist is 404."""
    await _team(client)
    item = await _born(client, project)
    await as_user(client, VIEW)
    refused = await _gesture(client, item, CLAIM)
    assert refused.status_code == 422 and refused.json()["errors"][0]["condition"] == "no_item_control"
    assert (await _gesture(client, "no-such-item", CLAIM)).status_code == 404
    assert [e["gesture"] for e in await _history(client, item)] == ["birth"]


# ───────────────────────────── a member who leaves releases what they held (§6) ─────────────────────────────


async def test_removing_a_member_releases_what_they_held(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    held = await _born(client, project, "held")
    offered = await _born(client, project, "offered")
    kept = await _born(client, project, "kept")
    done = await _born(client, project, "closed")
    await as_user(client, ADA)
    await _gesture(client, held, CLAIM)
    await _gesture(client, done, CLAIM)
    await as_user(client, ADMIN)
    await _gesture(client, offered, OFFER, {"to": ADA, "reason": "yours"})
    await as_user(client, GRACE)
    await _gesture(client, kept, CLAIM)
    await _close(done)
    ada = await _user_id(ADA)
    await _a_run_of_the_item(held, project, "run-of-a-leaver", owner=ada, on_behalf_of=f"responsible:{ada}")

    await as_user(client, ADMIN)
    removed = await client.delete(f"{ORG}/members/{await _user_id(ADA)}")
    assert removed.status_code == 204, removed.text
    status, result = await _run_row("run-of-a-leaver")
    assert status == "cancelled" and result["summary"].endswith("released"), (
        "a leaver's run is stopped (ADR 0248 §8)"
    )
    assert await _by_default(client, held) and await _by_default(client, offered)
    assert (await _holder(client, kept) or {})["email"] == GRACE, "someone else's item stays theirs"
    assert (await _holder(client, done) or {})["user_id"] == await _user_id(ADA), (
        "a closed item keeps its holder"
    )
    last = (await _history(client, held))[-1]
    assert (last["gesture"], last["reason"], last["via"], last["by"], last["state"]) == (
        "release",
        "membership_removed",
        "system",
        None,
        "offered",
    )
    audited = await _audit(client, "workitem.responsible.release")
    assert {a["reason"] for a in audited} == {"membership_removed"}
    assert {a["actor"] for a in audited} == {await _user_id(ADMIN)}, "the audit names who removed the member"
    assert ("release", await _user_id(ADMIN), "offered") in await _events(held)


async def test_a_role_lowered_or_a_project_membership_removed_releases_only_where_they_may_not_hold(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    first, second = await _born(client, project, "first"), await _born(client, project, "second")
    await as_user(client, ADA)
    await _gesture(client, first, CLAIM)
    # A project role that adds nothing to the organisation's: removing it releases nothing.
    await add_member(client, ADA, "contributor", project["slug"])
    await as_user(client, ADMIN)
    gone = await client.delete(f"{ORG}/members/{await _user_id(ADA)}", params={"project": project["slug"]})
    assert gone.status_code == 204
    assert (await _holder(client, first) or {})["email"] == ADA
    # The organisation role lowered to viewer: `item:control` goes, the item is released.
    await add_member(client, ADA, "viewer")
    assert await _by_default(client, first)
    entry = (await _history(client, first))[-1]
    assert (entry["reason"], entry["via"]) == ("role_lowered", "system")
    # Raising it again releases nothing, and a project role gives it back where the organisation's does not.
    await add_member(client, ADA, "contributor", project["slug"])
    await as_user(client, ADA)
    assert (await _gesture(client, second, CLAIM)).status_code == 200
    await add_member(client, ADA, "approver", project["slug"])
    assert (await _holder(client, second) or {})["email"] == ADA


async def test_a_sign_in_that_drops_the_role_releases_what_they_held(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers.auth import _revoke_unmapped_memberships

    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == ADA))).scalar_one()
        for row in (await session.execute(select(Membership).where(Membership.user_id == user.id))).scalars():
            row.source = "idp"
        await session.flush()
        await _revoke_unmapped_memberships(session, user, set(), only_org=org)
    await as_user(client, ADMIN)
    assert await _by_default(client, item)
    entry = (await _history(client, item))[-1]
    assert (entry["reason"], entry["via"], entry["by"]) == ("membership_removed", "system", None)


async def test_a_sign_in_that_lowers_the_role_releases_what_they_held(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The provider lowers contributor to viewer: `item:control` goes and the item is released (§6)."""
    from tranibor_api.config import Settings
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers.auth import _map_groups_to_roles

    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == ADA))).scalar_one()
        await _map_groups_to_roles(session, user, ["tranibor:northwind:viewers"], Settings())
    await as_user(client, ADMIN)
    assert await _by_default(client, item)
    entry = (await _history(client, item))[-1]
    assert (entry["gesture"], entry["reason"], entry["via"]) == ("release", "role_lowered", "system")


async def _set_role(email: str, role: str) -> None:
    """A role lowered behind the API's back (no release): what a stale holder looks like."""
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    user = await _user_id(email)
    async with session_scope(orgs="*") as session:
        for row in (await session.execute(select(Membership).where(Membership.user_id == user))).scalars():
            row.role = role


async def test_a_holder_who_lost_item_control_cannot_hand_the_item_over(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    await _set_role(ADA, "viewer")  # still `accepted`: nothing released it
    handed = await _gesture(client, item, OFFER, {"to": GRACE, "reason": "over to you"})
    assert handed.status_code == 403, handed.text
    assert (await _holder(client, item) or {})["email"] == ADA
    assert await _audit(client, "workitem.responsible.handover") == []
    assert (await _gesture(client, item, RELEASE)).status_code == 200, "letting go stays allowed"


async def test_a_tracker_key_shared_by_two_projects_is_ambiguous(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from .agent_scopes_kit import make_project

    await _team(client)
    first = await _born(client, project)
    other = await make_project(client, "second")
    second = await _born(client, other, "Same key elsewhere")
    key = (await client.get(f"/api/v1/work-items/{first}")).json()["tracker_key"]
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:  # keys are unique per project: two projects may repeat one
        row = await session.get(WorkItem, second)
        assert row is not None
        row.tracker_key = key
    await as_user(client, ADA)
    answer = await _gesture(client, key, CLAIM)
    assert answer.status_code == 409 and answer.json()["code"] == "ambiguous_key", answer.text
    assert set(answer.json()["projects"]) == {project["slug"], "second"}
    assert await _by_default(client, first)
    assert (await _gesture(client, first, CLAIM)).status_code == 200, "the id still names one item"


async def _why_not(email: str, project: dict[str, Any], item: str) -> str | None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.responsibility import why_not_hold

    async with session_scope(orgs="*") as session:
        row, space = await session.get(WorkItem, item), await session.get(Project, project["id"])
        assert row is not None and space is not None
        return await why_not_hold(session, space, row, await _user_id(email) if "@" in email else email)


async def test_cannot_hold_names_each_condition(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    await _team(client)
    item = await _born(client, project)
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        machine = User(email="bot@northwind.dev", display_name="bot", is_service=True)
        outsider = User(email="out@elsewhere.test", display_name="out")
        session.add_all([machine, outsider])
        await session.flush()
        session.add(Membership(org_id=org.id, user_id=machine.id, role="contributor"))
        machine_id, outsider_id = machine.id, outsider.id
    assert await _why_not(machine_id, project, item) == "not_a_person"
    assert await _why_not("00000000-0000-0000-0000-000000000000", project, item) == "not_a_person"
    assert await _why_not(outsider_id, project, item) == "not_a_member"
    assert await _why_not(VIEW, project, item) == "no_item_control"
    assert await _why_not(ADA, project, item) is None

    # A personal space: its owner and nobody else.
    await become_space(project["id"], await _user_id(ADA))
    assert await _why_not(GRACE, project, item) == "not_the_owner"
    assert await _why_not(ADA, project, item) is None
    await as_user(client, GRACE)
    refused = await _gesture(client, item, CLAIM)
    if SUITE_ON_POSTGRES:
        # Row-level security hides a personal space from everyone but its owner: the door answers "not found".
        assert refused.status_code == 404, "a personal space does not exist for another member"
        await as_user(client, ADMIN)
        assert (await _gesture(client, item, OFFER, {"to": GRACE, "reason": "yours"})).status_code == 404
        # Its owner, who holds the space's own role and no organisation role there (ADR 0348 §4), may not hand
        # it to someone else either, even holding it.
        await as_user(client, ADA)
        assert (await _gesture(client, item, CLAIM)).status_code < 300
    else:
        assert refused.status_code == 422 and refused.json()["errors"][0]["condition"] == "not_the_owner"
        await as_user(client, ADMIN)
    handed = await _gesture(client, item, OFFER, {"to": GRACE, "reason": "yours"})
    assert handed.status_code == 422 and handed.json()["errors"][0]["condition"] == "personal_space"


# ───────────── the race, on a REAL PostgreSQL: no holder who is not a member ─────────────


async def _world() -> dict[str, str]:
    from tranibor_api.db.models import Membership, Organization, Project, User, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        owner, member = User(email="owner@a.test", display_name="O"), User(email="m@a.test", display_name="M")
        session.add_all([org, owner, member])
        await session.flush()
        session.add_all(
            [
                Membership(org_id=org.id, user_id=owner.id, role="org_admin"),
                Membership(org_id=org.id, user_id=member.id, role="contributor"),
            ]
        )
        project = Project(org_id=org.id, slug="p", name="P", status="active", config={"slug": "p"})
        session.add(project)
        await session.flush()
        item = WorkItem(project_id=project.id, tracker_key="a-1", title="T", state="ready")
        session.add(item)
        await session.flush()
        return {"org": org.id, "owner": owner.id, "member": member.id, "project": project.id, "item": item.id}


async def _holder_of(item: str) -> str | None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item)
        assert row is not None
        return row.responsible_user_id


async def _as(session: Any, user_id: str) -> Any:
    from tranibor_api.db.models import User
    from tranibor_api.deps import principal_for_user

    user = await session.get(User, user_id)
    principal = await principal_for_user(session, user, narrow=False)
    principal.credential, principal.authenticated_at = "cookie", int(time.time())
    return principal


@without_postgres
async def test_a_hand_over_racing_a_membership_removal_leaves_no_holder_who_is_not_a_member(
    pg_app: Any,
) -> None:
    """A removal that commits while a hand-over to the same person is in flight: whichever the order, the
    person is no longer a member and the item is not held by them. The gesture locks the person's
    memberships before it reads whether they may hold; the removal's `DELETE` waits for it, then reads what
    is held (`release_after_membership`). Without the lock the gesture reads a membership about to go,
    the removal reads no holder yet, and both commit: a holder who is not a member."""
    import asyncio

    from sqlalchemy import delete
    from tranibor_api.db.models import Membership, Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import responsibility

    ids = await _world()

    async def hand_over(proceed: asyncio.Event, reached: asyncio.Event) -> str:
        async with session_scope(orgs=["a"]) as session:
            item, project = (
                await session.get(WorkItem, ids["item"]),
                await session.get(Project, ids["project"]),
            )
            assert item is not None and project is not None
            owner = await _as(session, ids["owner"])
            # The gesture's own check, then a pause before it commits.
            await responsibility.require_may_hold(session, project, item, ids["member"])
            reached.set()
            await proceed.wait()
            await responsibility.offer(session, owner, project, "a", item, to=ids["member"], reason="race")
        return "handed over"

    async def remove(reached: asyncio.Event) -> list[str]:
        await reached.wait()
        async with session_scope(orgs=["a"]) as session:
            owner = await _as(session, ids["owner"])
            await session.execute(
                delete(Membership).where(Membership.user_id == ids["member"], Membership.org_id == ids["org"])
            )
            return await responsibility.release_after_membership(
                session, owner, ids["org"], ids["member"], reason="membership_removed"
            )

    # Order 1: the gesture holds the lock; the removal waits for it, so the hand-over commits first and the
    # removal then finds the holder and releases.
    proceed, reached = asyncio.Event(), asyncio.Event()
    gesture = asyncio.create_task(hand_over(proceed, reached))
    removal = asyncio.create_task(remove(reached))
    await reached.wait()
    await asyncio.sleep(0.5)
    assert not removal.done(), "the removal waits for the gesture that read the membership"
    proceed.set()
    await gesture
    assert await removal == [ids["item"]], "the removal released the holder the gesture had just named"
    assert await _holder_of(ids["item"]) == ids["owner"], "the tech lead, never someone who is gone"

    # Order 2: the removal commits first; a later gesture finds no membership and names nobody.
    async with session_scope(orgs=["a"]) as session:
        item, project = await session.get(WorkItem, ids["item"]), await session.get(Project, ids["project"])
        assert item is not None and project is not None
        owner = await _as(session, ids["owner"])
        with pytest.raises(ApiError) as refused:
            await responsibility.offer(session, owner, project, "a", item, to=ids["member"], reason="late")
        assert (refused.value.status_code, refused.value.extra["code"]) == (422, "cannot_hold")
    assert await _holder_of(ids["item"]) == ids["owner"]


async def test_removing_a_project_membership_releases_only_that_projects_items(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """A project role is Ada's only source of `item:control` (organisation role: viewer): removing it
    releases what she holds there. The release is scoped to that project: an item she holds in another
    one where she may not hold it (a stale holder, set behind the API's back) is not this removal's."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    from .agent_scopes_kit import make_project

    other = await make_project(client, "second")
    await add_member(client, ADA, "viewer")
    await add_member(client, ADA, "contributor", project["slug"])
    here, there = await _born(client, project, "here"), await _born(client, other, "there")
    await as_user(client, ADA)
    assert (await _gesture(client, here, CLAIM)).status_code == 200
    ada = await _user_id(ADA)
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, there)
        assert row is not None
        row.responsible_user_id, row.responsible_state = ada, "accepted"
        row.responsible_source, row.responsible_since = "claim", utcnow()
    await as_user(client, ADMIN)
    gone = await client.delete(f"{ORG}/members/{ada}", params={"project": project["slug"]})
    assert gone.status_code == 204, gone.text
    assert await _by_default(client, here)
    assert (await _holder(client, there) or {})["email"] == ADA, "another project's item is not released"


async def _a_run_of_the_item(
    item: str,
    project: dict[str, Any],
    run_id: str,
    *,
    owner: str | None,
    on_behalf_of: str | None = None,
    executed_at: str | None = None,
) -> Any:
    """A run in flight for the work item, as placement left it (ADR 0248 §1): its work owner and subject."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    from .kits.outpost_runs import PersonalRun

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item)
        assert row is not None
        session.add(
            Run(
                id=run_id,
                work_item_id=item,
                project_id=project["id"],
                stage_role="implement",
                transition_id="t-implement",
                attempt=1,
                status="running",
                stage_input={},
                allowed_paths=[],
                work_owner_user_id=owner,
                on_behalf_of=on_behalf_of,
                executed_at=executed_at,
                credential="subscription" if executed_at else None,
            )
        )
        await session.flush()
        return PersonalRun(
            id=run_id,
            project_id=str(project["id"]),
            project_slug=str(project["slug"]),
            work_item_key=str(row.tracker_key),
            owner_id=owner or "",
        )


async def _run_row(run_id: str) -> tuple[str, Any]:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return run.status, run.result


@pytest.fixture
def door(monkeypatch: pytest.MonkeyPatch) -> None:
    """Outposts and personal runners on, before the app is built (ask for it before `client`)."""
    from .kits import outpost_daemon as daemon_kit
    from .kits import outposts as kit

    daemon_kit.key_wrapper(monkeypatch)
    kit.switch_on(monkeypatch)
    kit.configure(monkeypatch, personal_runners="on")


async def test_a_hand_over_cancels_the_previous_holders_runs_claimed_ones_included(
    door: None, client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """Ada holds the item; one of her runs is claimed by her machine and another runs on the platform for her.
    Handing the item over stops both through the one stop path, her machine is told at its next poll, and the
    late result of the claimed one changes nothing. A run of someone else, and one that ended, are left alone
    (ADR 0248 §8)."""
    from tranibor_api.temporal import FakeTemporal, get_temporal

    from .kits import outpost_runs as runs_kit

    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    assert (await _gesture(client, item, CLAIM)).status_code == 200
    ada, grace = await _user_id(ADA), await _user_id(GRACE)
    daemon = await runs_kit.runner_daemon(client)

    runner = await runs_kit.runner_of(ada)
    claimed = await _a_run_of_the_item(
        item,
        project,
        "run-claimed",
        owner=ada,
        on_behalf_of=f"responsible:{ada}",
        executed_at=f"outpost:{runner.id}",
    )
    await _a_run_of_the_item(item, project, "run-platform", owner=None, on_behalf_of=f"responsible:{ada}")
    await _a_run_of_the_item(item, project, "run-graces", owner=grace, on_behalf_of=f"responsible:{grace}")
    await _a_run_of_the_item(item, project, "run-nobodys", owner=None)
    await runs_kit.offer(claimed)
    (element,) = (await runs_kit.handed(daemon, client))["runs"]
    token = runs_kit.opened(daemon, element)["run_token"]

    handed = await _gesture(client, item, OFFER, {"to": GRACE, "reason": "I am away"})
    assert handed.status_code == 200, handed.text

    for stopped in ("run-claimed", "run-platform"):
        status, result = await _run_row(stopped)
        assert status == "cancelled", stopped
        assert result["reason"] == "stopped_by_person" and "handed_over" in result["summary"], stopped
    assert [(await _run_row(kept))[0] for kept in ("run-graces", "run-nobodys")] == ["running", "running"]
    audited = await _audit(client, "run.cancel")
    assert sorted((a["reason"], a["channel"]) for a in audited) == [("handed_over", "responsibility")] * 2
    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    assert {"run-cancel-run-claimed", "run-cancel-run-platform"} <= set(fake.started)

    answer = await runs_kit.handed(daemon, client, runs_running=["run-claimed"])
    assert answer["cancel_runs"] == ["run-claimed"], "the machine is told to stop the claimed run"
    late = await client.post(
        "/api/v1/internal/runs/run-claimed/result",
        json={"schema": "tranibor/StageResult/v1", "status": "done", "summary": "finished anyway"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert late.status_code == 200 and late.json()["status"] == "already_recorded", late.text
    assert (await _run_row("run-claimed"))[0] == "cancelled"


async def test_a_release_cancels_the_releasers_runs_with_its_own_reason(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    ada = await _user_id(ADA)
    await _a_run_of_the_item(item, project, "run-released", owner=None, on_behalf_of=f"responsible:{ada}")
    released = await _gesture(client, item, RELEASE, {"reason": "not mine"})
    assert released.status_code == 200, released.text
    assert (await _run_row("run-released"))[0] == "cancelled"
    assert [a["reason"] for a in await _audit(client, "run.cancel")] == ["released"]


async def test_an_assignment_cancels_the_previous_holders_runs(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The `assign` gesture (a project owner or administrator takes the item from Ada) stops her runs like a
    hand-over does, with the reason `handed_over` (ADR 0248 §8)."""
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    ada = await _user_id(ADA)
    await _a_run_of_the_item(item, project, "run-assigned-away", owner=ada, on_behalf_of=f"responsible:{ada}")
    await as_user(client, ADMIN)
    assigned = await _gesture(client, item, OFFER, {"to": GRACE, "reason": "Ada is on leave"})
    assert assigned.status_code == 200, assigned.text
    assert (await _history(client, item))[-1]["gesture"] == "assign"
    assert (await _run_row("run-assigned-away"))[0] == "cancelled"
    assert [a["reason"] for a in await _audit(client, "run.cancel")] == ["handed_over"]


async def test_the_cancel_matches_the_previous_holder_by_owner_or_by_either_subject(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """A run is the previous holder's by its work owner alone, by a `responsible:` subject alone or by an
    `initiator:` subject alone; a run of nobody's, or of the new holder, is left running."""
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    ada, grace = await _user_id(ADA), await _user_id(GRACE)
    await _a_run_of_the_item(item, project, "run-owner-only", owner=ada)
    await _a_run_of_the_item(
        item, project, "run-responsible-only", owner=None, on_behalf_of=f"responsible:{ada}"
    )
    await _a_run_of_the_item(item, project, "run-initiator-only", owner=None, on_behalf_of=f"initiator:{ada}")
    await _a_run_of_the_item(item, project, "run-of-the-next", owner=grace, on_behalf_of=f"initiator:{grace}")
    await _a_run_of_the_item(item, project, "run-of-nobody", owner=None, on_behalf_of=None)
    handed = await _gesture(client, item, OFFER, {"to": GRACE, "reason": "I am away"})
    assert handed.status_code == 200, handed.text
    stopped = ("run-owner-only", "run-responsible-only", "run-initiator-only")
    assert [(await _run_row(run))[0] for run in stopped] == ["cancelled"] * 3
    assert [(await _run_row(run))[0] for run in ("run-of-the-next", "run-of-nobody")] == ["running"] * 2


async def test_an_assignment_to_the_same_holder_cancels_nothing(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _team(client)
    item = await _born(client, project)
    await as_user(client, ADA)
    await _gesture(client, item, CLAIM)
    ada = await _user_id(ADA)
    await _a_run_of_the_item(item, project, "run-stays", owner=ada, on_behalf_of=f"responsible:{ada}")
    await as_user(client, ADMIN)
    again = await _gesture(client, item, OFFER, {"to": ADA, "reason": "again"})
    assert again.status_code in (200, 409), again.text  # idempotent or refused; the run is never stopped
    assert (await _run_row("run-stays"))[0] == "running"
    assert await _audit(client, "run.cancel") == []


async def test_a_refusal_cancels_nothing(client: AsyncClient, admin: str, project: dict[str, Any]) -> None:
    """The person offered the item holds nothing yet that runs: refusing stops no run (ADR 0248 §8)."""
    await _team(client)
    item = await _born(client, project)
    ada = await _user_id(ADA)
    await _gesture(client, item, OFFER, {"to": ADA, "reason": "yours"})
    await _a_run_of_the_item(
        item, project, "run-of-the-offered", owner=ada, on_behalf_of=f"responsible:{ada}"
    )
    await as_user(client, ADA)
    refused = await _gesture(client, item, REFUSE, {"reason": "no time"})
    assert refused.status_code == 200, refused.text
    assert (await _run_row("run-of-the-offered"))[0] == "running"
    assert await _audit(client, "run.cancel") == []
