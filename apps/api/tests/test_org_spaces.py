"""What an administrator sees of the members' spaces (S105-06, ADR 0348 §7): amounts and counts, never
content.

- `GET /orgs/{org}/spaces`: one row per member's space, ordered by e-mail then id, filtered by `q` and
  `state`, paged; the organisation administrator's only (403 otherwise);
- the organisation's cost report and its CSV hold every space's spend as one *Spaces* line, and per person
  under the space's owner, never under a space's name or what is in it;
- the cost, daily cost and denial gauges sum the spaces under `personal` (a comprehension kept the last one).

PostgreSQL's row-level security, which hides a space from everyone but its owner, is in
`test_org_spaces_postgres.py`: the administrator who owns neither space still reads the amounts.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user

ADA, BOB = "ada@northwind.dev", "bob@northwind.dev"


async def _space(email: str) -> tuple[str, str]:
    """The person's space (created on first use) and the person's id."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        space = await space_of(session, organisation, user)
        return space.id, user.id


async def _spend(space_id: str, usd: float, *, user_id: str | None = None, **line: Any) -> None:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        session.add(
            CostLedger(project_id=space_id, user_id=user_id, kind="model", cost_usd=usd, ts=utcnow(), **line)
        )


@pytest.fixture
async def two_spaces(client: AsyncClient, admin: str) -> dict[str, tuple[str, str]]:
    """Ada spent 1.5 in her space (a turn and an automation's run), Bob 2.0 (a discussion's turn); neither
    is the administrator."""
    await add_member(client, ADA, "viewer")
    await add_member(client, BOB, "viewer")
    spaces = {ADA: await _space(ADA), BOB: await _space(BOB)}
    (ada, ada_id), (bob, bob_id) = spaces[ADA], spaces[BOB]
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(project_id=ada, tracker_key="secret-item", title="Ada's secret", state="ready")
        session.add(item)
        await session.flush()
        item_id = item.id
    await _spend(ada, 1.0, user_id=ada_id, model="m-big", work_item_id=item_id)
    await _spend(ada, 0.5, model="m-small")  # an automation's run: no person on the line
    await _spend(bob, 2.0, user_id=bob_id, model="m-big")
    await as_user(client, ADMIN)
    return spaces


# ───────────────────────────── the list of spaces ─────────────────────────────


async def test_an_administrator_lists_every_space_as_amounts_and_counts(
    client: AsyncClient, two_spaces: dict[str, tuple[str, str]]
) -> None:
    from tranibor_api.db.models import EventRule, Membership, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        for name, enabled in (("one", True), ("two", True), ("off", False)):
            session.add(
                EventRule(
                    org_id=org_id, user_id=two_spaces[ADA][1], name=name, action="draft", enabled=enabled
                )
            )
    assert (await client.put(f"{ORG}/space-policy", json={"month_cap_usd": 20})).status_code == 200

    listed = await client.get(f"{ORG}/spaces")
    assert listed.status_code == 200, listed.text
    page = listed.json()
    # Every member has a space since S105-03, the administrator too (who spent nothing in it).
    assert [row["user"]["email"] for row in page["items"]] == [ADA, ADMIN, BOB], "ordered by e-mail"
    ada, admin, bob = page["items"]
    assert (admin["month_spent_usd"], admin["automations_active"]) == (0.0, 0)
    assert ada == {
        "user": {"id": two_spaces[ADA][1], "display_name": ada["user"]["display_name"], "email": ADA},
        "state": "active",
        "month_spent_usd": 1.5,
        "month_cap_usd": 20.0,
        "automations_active": 2,
        "last_activity_at": ada["last_activity_at"],
    }
    assert ada["last_activity_at"] is not None
    assert (bob["month_spent_usd"], bob["automations_active"]) == (2.0, 0)
    assert "secret" not in listed.text, "amounts and counts only"

    assert [
        r["user"]["email"] for r in (await client.get(f"{ORG}/spaces", params={"q": "BOB"})).json()["items"]
    ] == [BOB]
    first = (await client.get(f"{ORG}/spaces", params={"limit": 1})).json()
    assert [r["user"]["email"] for r in first["items"]] == [ADA] and first["meta"]["has_more"] is True
    rest = (await client.get(f"{ORG}/spaces", params={"cursor": first["meta"]["next_cursor"]})).json()
    assert [r["user"]["email"] for r in rest["items"]] == [ADMIN, BOB]

    # Bob leaves the organisation: his space is frozen.
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Membership).where(Membership.user_id == two_spaces[BOB][1]))
    frozen = (await client.get(f"{ORG}/spaces", params={"state": "frozen"})).json()["items"]
    assert [(r["user"]["email"], r["state"]) for r in frozen] == [(BOB, "frozen")]
    active = (await client.get(f"{ORG}/spaces", params={"state": "active"})).json()["items"]
    assert [r["user"]["email"] for r in active] == [ADA, ADMIN]


async def test_only_the_administrator_lists_the_spaces(
    client: AsyncClient, two_spaces: dict[str, tuple[str, str]]
) -> None:
    await add_member(client, "owner@northwind.dev", "project_owner")
    await as_user(client, "owner@northwind.dev")
    refused = await client.get(f"{ORG}/spaces")
    assert refused.status_code == 403, refused.text
    await as_user(client, ADA)
    assert (await client.get(f"{ORG}/spaces")).status_code == 403


# ───────────────────────────── the organisation's cost report ─────────────────────────────


def _by_key(report: dict[str, Any]) -> dict[str, float]:
    return {row["key"]: row["cost_usd"] for row in report["rows"]}


async def test_the_organisation_report_holds_every_space_as_one_line_and_per_person(
    client: AsyncClient, project: dict[str, Any], two_spaces: dict[str, tuple[str, str]]
) -> None:
    from tranibor_api.db.models import CostLedger, Project
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        session.add(
            CostLedger(project_id=project["id"], kind="model", cost_usd=4.0, ts=utcnow(), model="m-big")
        )
        slugs = {
            p.slug
            for p in (await session.execute(select(Project).where(Project.kind == "personal"))).scalars()
        }

    by_project = (await client.get(f"{ORG}/costs", params={"group_by": "project"})).json()
    assert _by_key(by_project) == {"billing-api": 4.0, "Spaces": 3.5}
    assert by_project["total"]["cost_usd"] == 7.5
    assert not slugs & set(_by_key(by_project)), "no space is named: its slug names its owner"

    by_person = (await client.get(f"{ORG}/costs", params={"group_by": "person"})).json()
    names = _by_key(by_person)
    # Ada's automation line is hers: it is in her space.
    assert sorted(v for k, v in names.items() if k != "—") == [1.5, 2.0], names
    assert names.get("—") == 4.0, "the team project's line has no person"

    by_item = _by_key((await client.get(f"{ORG}/costs", params={"group_by": "work_item"})).json())
    assert by_item == {"—": 4.0, "Spaces": 3.5}, "what is in a space is never named"
    by_model = _by_key((await client.get(f"{ORG}/costs", params={"group_by": "model"})).json())
    assert by_model == {"m-big": 7.0, "m-small": 0.5}, "elsewhere the spaces' lines join the report's lines"

    csv = await client.get(f"{ORG}/costs.csv", params={"group_by": "project"})
    assert csv.status_code == 200
    rows = [line.split(";") for line in csv.text.lstrip("\ufeff").splitlines()]
    assert ["Spaces", "3.500000"] in [row[:2] for row in rows]
    assert ["total", "7.500000"] in [row[:2] for row in rows]


# ───────────────────────────── the gauges ─────────────────────────────


async def test_the_gauges_of_two_spaces_are_their_sum(
    client: AsyncClient, two_spaces: dict[str, tuple[str, str]]
) -> None:
    from tranibor_api import metrics
    from tranibor_api.db.models import Run, RunEvent, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        for space_id, _ in two_spaces.values():
            item = WorkItem(project_id=space_id, tracker_key=f"{space_id}#1", title="t", state="ready")
            session.add(item)
            await session.flush()
            run = Run(project_id=space_id, work_item_id=item.id, stage_role="implement", status="succeeded")
            session.add(run)
            await session.flush()
            denied = {"allowed": False}
            session.add(
                RunEvent(run_id=run.id, seq=1, type="session/request_permission", payload=denied, ts=utcnow())
            )

    snapshot = await metrics.refresh()
    assert snapshot.daily_cost["personal"] == pytest.approx(3.5)
    assert sum(v for (label, _, _), v in snapshot.cost.items() if label == "personal") == pytest.approx(3.5)
    assert snapshot.cost[("personal", "", "m-big")] == pytest.approx(3.0), "Ada's 1.0 and Bob's 2.0"
    assert snapshot.denials["personal"] == 2.0
