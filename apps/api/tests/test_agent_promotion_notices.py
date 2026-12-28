"""A personal agent's promotion tells, in person, whoever decides it and its owner the decision (S105-20,
ADR 0348 §13, ADR 0246).

Asked: to the organisation, its administrators are told; to a project, its project_owners, and its
administrators only when it has none; never the asker. Accepted or refused: its owner is told. Withdrawn, by
the owner or with the owner's departure: nobody. A decider's notice still queued when the request stops
waiting is closed `moot`, never sent. No payload carries the agent's description, the owner's message or the
refusal's reason. Every test here fails when its guard is loosened.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user, create_agent, make_project
from .kits.personal_notices import Recorder

ASKED = "agent_promotion_asked"
ACCEPTED = "agent_promotion_accepted"
REFUSED = "agent_promotion_refused"

DEV = "dev@northwind.dev"
ADMIN2 = "admin2@northwind.dev"
LEAD = "lead@northwind.dev"
WIDE = "wide@northwind.dev"
OPS_LEAD = "ops-lead@northwind.dev"
MATE = "mate@northwind.dev"

DESCRIPTION = "What I keep to myself"
MESSAGE = "Useful to the whole team"
REASON = "It reads too widely"


@pytest.fixture(autouse=True)
def _reset() -> Any:
    from tranibor_api.services import personal_notices

    yield
    personal_notices.set_channels(None)


async def _project(client: AsyncClient, slug: str) -> None:
    """A project with no project_owner: its creator's own role on it is taken back, so that only the roles a
    test gives decide."""
    from tranibor_api.db.models import Membership, Project, User
    from tranibor_api.db.session import session_scope

    await make_project(client, slug)
    async with session_scope(orgs="*") as session:
        project = (await session.execute(select(Project).where(Project.slug == slug))).scalar_one()
        creator = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        row = (
            await session.execute(
                select(Membership).where(
                    Membership.project_id == project.id, Membership.user_id == creator.id
                )
            )
        ).scalar_one()
        await session.delete(row)


async def _personal(client: AsyncClient, owner: str = DEV, slug: str = "helper") -> None:
    if owner != ADMIN:
        await add_member(client, owner, "contributor")
    await as_user(client, owner)
    created = await create_agent(client, slug, scope="personal", description=DESCRIPTION)
    assert created.status_code == 201, created.text


async def _ask(client: AsyncClient, owner: str = DEV, slug: str = "helper", **body: Any) -> str:
    await as_user(client, owner)
    asked = await client.post(
        f"{ORG}/agents/{slug}/promotion-requests", json={"scope": "org", "message": MESSAGE, **body}
    )
    assert asked.status_code == 201, asked.text
    return str(asked.json()["id"])


async def _decide(client: AsyncClient, who: str, request_id: str, verb: str, **body: Any) -> None:
    await as_user(client, who)
    done = await client.post(f"{ORG}/agent-promotion-requests/{request_id}/{verb}", json=body or None)
    assert done.status_code == 200, done.text


async def _notices(kind: str | None = None) -> list[tuple[str, str, str, dict[str, Any]]]:
    """(person's email, kind, status, payload) of every promotion notice, by email."""
    from tranibor_api.db.models import PersonalNotice, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(User.email, PersonalNotice)
                .join(User, User.id == PersonalNotice.user_id)
                .where(PersonalNotice.kind.in_([kind] if kind else [ASKED, ACCEPTED, REFUSED]))
                .order_by(User.email)
            )
        ).all()
    return [(email, n.kind, n.status, dict(n.payload)) for email, n in rows]


async def _told(kind: str) -> set[str]:
    return {email for email, *_ in await _notices(kind)}


async def _deliver() -> tuple[Recorder, dict[str, int]]:
    """One delivery pass, every person's first channel (`web_push`, by default) recording what it sends."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    recorder = Recorder()
    personal_notices.set_channels({personal_notices.WEB_PUSH: recorder})
    async with session_scope(orgs="*") as session:
        counts = await personal_notices.deliver_due(session)
    return recorder, counts


def _carries_nothing_of_the_agent(payload: dict[str, Any]) -> None:
    said = str(payload)
    for secret in (DESCRIPTION, MESSAGE, REASON):
        assert secret not in said, f"{secret!r} travels in {payload}"
    assert payload["url"].endswith("/agents/helper#agent-promotion")
    assert set(payload["refs"]) == {"promotion_id"}


async def test_a_promotion_to_the_organisation_tells_its_administrators(
    client: AsyncClient, org: str
) -> None:
    await _project(client, "dev")
    await _personal(client)
    await add_member(client, ADMIN2, "org_admin")
    await add_member(client, LEAD, "project_owner", project="dev")
    await add_member(client, WIDE, "project_owner")
    await add_member(client, MATE, "contributor")
    request_id = await _ask(client)
    assert await _told(ASKED) == {ADMIN, ADMIN2}, "a promotion to the organisation is an administrator's"
    for _, kind, status, payload in await _notices(ASKED):
        assert (kind, status, payload["refs"]["promotion_id"]) == (ASKED, "queued", request_id)
        assert payload["title"] == "An agent's promotion waits for your decision"
        _carries_nothing_of_the_agent(payload)


async def test_a_promotion_to_a_project_tells_its_owners_and_not_the_administrators(
    client: AsyncClient, org: str
) -> None:
    await _project(client, "dev")
    await _project(client, "ops")
    await _personal(client)
    await add_member(client, ADMIN2, "org_admin")
    await add_member(client, LEAD, "project_owner", project="dev")
    await add_member(client, OPS_LEAD, "project_owner", project="ops")
    await add_member(client, WIDE, "project_owner")
    await add_member(client, MATE, "contributor", project="dev")
    await _ask(client, scope="project", project="dev")
    # An organisation-wide project_owner decides it too (`agent_governance`): told with the project's.
    assert await _told(ASKED) == {LEAD, WIDE}


async def test_a_promotion_to_a_project_without_an_owner_tells_the_administrators(
    client: AsyncClient, org: str
) -> None:
    await _project(client, "dev")
    await _project(client, "ops")
    await _personal(client)
    await add_member(client, ADMIN2, "org_admin")
    await add_member(client, OPS_LEAD, "project_owner", project="ops")
    await add_member(client, MATE, "contributor", project="dev")
    await _ask(client, scope="project", project="dev")
    assert await _told(ASKED) == {ADMIN, ADMIN2}


async def test_the_asker_is_never_told_of_their_own_request(client: AsyncClient, org: str) -> None:
    await _project(client, "dev")
    await add_member(client, ADMIN2, "org_admin")
    await _personal(client, owner=ADMIN, slug="mine")
    await _ask(client, owner=ADMIN, slug="mine")
    assert await _told(ASKED) == {ADMIN2}

    # The project's only owner asks for their project: they decide it themself, and no administrator is told.
    await add_member(client, LEAD, "project_owner", project="dev")
    await _personal(client, owner=LEAD, slug="theirs")
    await _ask(client, owner=LEAD, slug="theirs", scope="project", project="dev")
    assert await _told(ASKED) == {ADMIN2}


async def test_an_acceptance_tells_the_owner_and_nobody_else(client: AsyncClient, org: str) -> None:
    await _personal(client)
    await add_member(client, ADMIN2, "org_admin")
    request_id = await _ask(client)
    await _decide(client, ADMIN, request_id, "accept")
    told = await _notices(ACCEPTED)
    assert [(email, status) for email, _, status, _ in told] == [(DEV, "queued")]
    payload = told[0][3]
    assert payload["title"] == "Your agent's promotion was accepted"
    assert payload["refs"]["promotion_id"] == request_id
    _carries_nothing_of_the_agent(payload)
    assert await _told(REFUSED) == set()


async def test_a_refusal_tells_the_owner_and_never_its_reason(client: AsyncClient, org: str) -> None:
    await _project(client, "dev")
    await _personal(client)
    await add_member(client, LEAD, "project_owner", project="dev")
    request_id = await _ask(client, scope="project", project="dev")
    await _decide(client, LEAD, request_id, "refuse", reason=REASON)
    told = await _notices(REFUSED)
    assert [email for email, *_ in told] == [DEV]
    assert told[0][3]["title"] == "Your agent's promotion was refused"
    assert told[0][3]["line"] == "Open it in the console to read why."
    for *_, payload in await _notices():
        _carries_nothing_of_the_agent(payload)
    assert await _told(ACCEPTED) == set()


async def test_an_owner_who_decides_their_own_request_is_not_told_of_it(
    client: AsyncClient, org: str
) -> None:
    await _personal(client, owner=ADMIN, slug="mine")
    request_id = await _ask(client, owner=ADMIN, slug="mine")
    await _decide(client, ADMIN, request_id, "refuse", reason=REASON)
    assert await _told(REFUSED) == set()


async def test_a_withdrawal_tells_nobody(client: AsyncClient, org: str) -> None:
    await _personal(client)
    await add_member(client, ADMIN2, "org_admin")
    request_id = await _ask(client)
    before = await _notices()
    await as_user(client, DEV)
    withdrawn = await client.post(f"{ORG}/agent-promotion-requests/{request_id}/withdraw")
    assert withdrawn.status_code == 200, withdrawn.text
    assert await _notices() == before

    # Asked again, then its owner leaves: the hand-over withdraws it, and tells nobody either.
    second = await _ask(client)
    before = await _notices()
    await as_user(client, ADMIN)
    members = (await client.get(f"{ORG}/members", params={"limit": 200})).json()["items"]
    dev_id = next(m["user_id"] for m in members if m["email"] == DEV)
    assert (await client.delete(f"{ORG}/members/{dev_id}")).status_code == 204
    assert [n for n in await _notices() if n not in before] == []
    assert await _told(ACCEPTED) | await _told(REFUSED) == set()
    assert second != request_id


async def test_a_pending_request_reaches_its_deciders_with_fixed_words(client: AsyncClient, org: str) -> None:
    await _personal(client)
    await add_member(client, ADMIN2, "org_admin")
    await _ask(client)
    recorder, counts = await _deliver()
    assert counts["sent"] == 2 and counts["moot"] == 0
    assert sorted(m["to"] for m in recorder.sent) == [ADMIN2, ADMIN]
    for message in recorder.sent:
        assert message["line"] == "Open it in the console to read the agent, then accept or refuse it."
        _carries_nothing_of_the_agent(message)


async def test_a_request_decided_before_delivery_is_not_told_to_its_deciders(
    client: AsyncClient, org: str
) -> None:
    await _personal(client)
    await add_member(client, ADMIN2, "org_admin")
    request_id = await _ask(client)
    await _decide(client, ADMIN, request_id, "accept")
    recorder, counts = await _deliver()
    assert [(m["to"], m["kind"]) for m in recorder.sent] == [(DEV, ACCEPTED)]
    assert counts["moot"] == 2
    assert {(email, status) for email, _, status, _ in await _notices(ASKED)} == {
        (ADMIN, "moot"),
        (ADMIN2, "moot"),
    }


async def test_a_request_withdrawn_before_delivery_is_not_told(client: AsyncClient, org: str) -> None:
    await _project(client, "dev")
    await _personal(client)
    await add_member(client, LEAD, "project_owner", project="dev")
    request_id = await _ask(client, scope="project", project="dev")
    await as_user(client, DEV)
    assert (await client.post(f"{ORG}/agent-promotion-requests/{request_id}/withdraw")).status_code == 200
    # Asked again, to the organisation: the first request's decider is not told of it, the second's are.
    await _ask(client)
    recorder, counts = await _deliver()
    assert sorted((m["to"], m["refs"]["promotion_id"] == request_id) for m in recorder.sent) == [
        (ADMIN, False)
    ]
    assert [(email, status) for email, _, status, p in await _notices(ASKED) if email == LEAD] == [
        (LEAD, "moot")
    ]
    assert counts["moot"] == 1


async def test_a_decider_who_lost_the_right_is_not_told(client: AsyncClient, org: str) -> None:
    await _project(client, "dev")
    await _personal(client)
    await add_member(client, LEAD, "project_owner", project="dev")
    await _ask(client, scope="project", project="dev")
    await add_member(client, LEAD, "viewer", project="dev")
    recorder, counts = await _deliver()
    assert recorder.sent == [] and counts["moot"] == 1


async def test_a_notice_that_cannot_be_queued_never_fails_the_act(
    client: AsyncClient, org: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import agent_promotions

    async def broken(*_: Any, **__: Any) -> list[str]:
        raise RuntimeError("the directory is down")

    monkeypatch.setattr(agent_promotions, "deciders", broken)
    await _personal(client)
    request_id = await _ask(client)
    assert await _notices() == []
    await as_user(client, ADMIN)
    waiting = (await client.get(f"{ORG}/agent-promotion-requests", params={"status": "pending"})).json()
    assert [r["id"] for r in waiting["items"]] == [request_id]
