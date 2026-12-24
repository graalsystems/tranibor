"""Personal use in the organisation's cost report: a total for everyone, named to its person alone (ADR 0344
§9, ADR 0348 §7).

One seeded ledger: a team project's lines (a code session of Ada's among them), the spaces of Ada, Bob and the
administrator, and what an erased space leaves. Every grouping adds up to the same total; no grouping and no
filter attaches another person's use to anything that could point to them unless five people are behind it.
`test_org_spaces_postgres.py` covers row-level security."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user
from .kits.org_spaces import ADA, BOB, space_of_member, spend

#: Ada 1.0 + 0.5 (an automation's run) + 0.25 (a turn about the team project), Bob 2.0, what an erased space
#: left 0.3, the administrator 0.1; the team project 4.0 (no person) + 0.6 (Ada's code session).
TOTAL = 8.75
PERSONAL = 4.15
TEAM = 4.6
GROUPS = [
    "day", "stage", "model", "backend", "size", "kind", "agent", "workflow", "work_item", "project", "origin",
    "run", "assistant", "person", "code_session",
]  # fmt: skip


async def _org_id() -> str:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (await session.execute(select(Organization.id))).scalar_one()


@pytest.fixture
async def ledger(client: AsyncClient, project: dict[str, Any], admin: str) -> dict[str, Any]:
    from tranibor_api.db.models import AssistantInstallation, CostLedger, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await add_member(client, ADA, "viewer")
    await add_member(client, BOB, "viewer")
    spaces = {email: await space_of_member(email) for email in (ADA, BOB, ADMIN)}
    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        helper = AssistantInstallation(
            org_id=org_id, slug="helper", plugin="p", plugin_version="1", manifest_digest="d",
            assistant_name="helper",
        )  # fmt: skip
        item = WorkItem(project_id=spaces[ADA][0], tracker_key="mine-1", title="Ada's", state="ready")
        session.add_all([helper, item])
        await session.flush()
        helper_id, item_id = helper.id, item.id
    (ada, ada_id), (bob, bob_id), (own, admin_id) = spaces[ADA], spaces[BOB], spaces[ADMIN]
    mine = {"installation_id": helper_id, "agent_slug": "ada-helper", "workflow_name": "ada-weekly"}
    await spend(ada, 1.0, user_id=ada_id, work_item_id=item_id, **mine)
    await spend(ada, 0.5, work_item_id=item_id, **mine)
    await spend(ada, 0.25, user_id=ada_id, subject_project_id=project["id"], installation_id=helper_id)
    await spend(bob, 2.0, user_id=bob_id, installation_id=helper_id)
    await spend(own, 0.1, user_id=admin_id, installation_id=helper_id)
    async with session_scope(orgs="*") as session:
        session.add(CostLedger(org_id=org_id, user_id=bob_id, kind="model", cost_usd=0.3, ts=utcnow()))
    await spend(project["id"], 4.0, agent_slug="builder")
    await spend(project["id"], 0.6, user_id=ada_id)
    await as_user(client, ADMIN)
    return {
        "project": project,
        "spaces": spaces,
        "helper": helper_id,
        "item": item_id,
        "org": org_id,
    }


async def _report(client: AsyncClient, path: str = f"{ORG}/costs", **params: str) -> dict[str, float]:
    response = await client.get(path, params=params)
    assert response.status_code == 200, response.text
    report = response.json()
    rows = {row["key"]: row["cost_usd"] for row in report["rows"]}
    assert sum(rows.values()) == pytest.approx(report["total"]["cost_usd"])
    return rows


async def _names(*emails: str) -> list[str]:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = {
            user.email: user.display_name or user.email
            for user in (await session.execute(select(User))).scalars()
        }
    return [found[email] for email in emails]


@pytest.mark.parametrize("group", GROUPS)
async def test_every_grouping_keeps_the_total(
    client: AsyncClient, ledger: dict[str, Any], group: str
) -> None:
    rows = await _report(client, group_by=group)
    assert sum(rows.values()) == pytest.approx(TOTAL), rows


async def test_by_person_another_reader_gets_team_spend_by_name_and_personal_use_as_one_row(
    client: AsyncClient, ledger: dict[str, Any]
) -> None:
    ada, admin_name = await _names(ADA, ADMIN)
    rows = await _report(client, group_by="person")
    # Ada is named for her code session on the team project alone; Bob has no team spend.
    assert rows == {
        "—": pytest.approx(4.0),
        ada: pytest.approx(0.6),
        admin_name: pytest.approx(0.1),
        "Personal use": pytest.approx(PERSONAL - 0.1),
    }
    text = (await client.get(f"{ORG}/costs.csv", params={"group_by": "person"})).text
    lines = {line.split(";")[0]: line.split(";")[1] for line in text.lstrip("\ufeff").splitlines() if line}
    assert lines["Personal use"] == "4.050000" and lines[ada] == "0.600000" and lines["total"] == "8.750000"


async def test_by_person_a_person_is_named_to_themselves(client: AsyncClient, ledger: dict[str, Any]) -> None:
    ada, admin_name = await _names(ADA, ADMIN)
    await as_user(client, ADA)
    rows = await _report(client, group_by="person")
    assert rows[ada] == pytest.approx(0.6 + 1.75), rows
    assert rows["Personal use"] == pytest.approx(2.0 + 0.3 + 0.1)
    assert admin_name not in rows


@pytest.mark.parametrize("group", ["agent", "workflow", "assistant"])
async def test_a_value_few_people_are_behind_takes_no_personal_use(
    client: AsyncClient, ledger: dict[str, Any], group: str
) -> None:
    rows = await _report(client, group_by=group)
    assert "ada-helper" not in rows and "ada-weekly" not in rows, rows
    # The administrator's own use is theirs to see under its name; the others' is in the one row.
    assert rows.get("helper", 0.0) == pytest.approx(0.1 if group == "assistant" else 0.0)
    assert rows["Personal use"] == pytest.approx(PERSONAL - 0.1)


@pytest.mark.parametrize("group", ["project", "work_item", "run", "code_session"])
async def test_what_is_in_a_space_is_one_row(client: AsyncClient, ledger: dict[str, Any], group: str) -> None:
    rows = await _report(client, group_by=group)
    assert rows["Spaces"] == pytest.approx(PERSONAL), rows
    assert "mine-1" not in rows


async def test_a_filter_does_not_single_a_person_out(client: AsyncClient, ledger: dict[str, Any]) -> None:
    for params in (
        {"agent": "ada-helper"},
        {"workflow": "ada-weekly"},
        {"work_item": ledger["item"]},
        {"agent": "ada-helper", "kind": "model"},
    ):
        for group in ("person", "day", "model", "work_item", "agent"):
            assert await _report(client, group_by=group, **params) == {}, (params, group)
    # The reader's own lines stay counted.
    assert sum((await _report(client, group_by="day", assistant=ledger["helper"])).values()) == pytest.approx(
        0.1
    )
    await as_user(client, ADA)
    assert sum((await _report(client, group_by="day", agent="ada-helper")).values()) == pytest.approx(1.5)


async def test_five_people_behind_a_value_name_it(client: AsyncClient, ledger: dict[str, Any]) -> None:
    helper = ledger["helper"]
    # Two more: with Ada and Bob that is four people other than the reader.
    for index in range(3):
        email = f"p{index}@northwind.dev"
        await add_member(client, email, "viewer")
        space, user_id = await space_of_member(email)
        await spend(space, 1.0, user_id=user_id, installation_id=helper)
        await as_user(client, ADMIN)
        if index == 1:
            assert (await _report(client, group_by="assistant")).get("helper") == pytest.approx(0.1)
            narrowed = await _report(client, group_by="day", assistant=helper)
            assert sum(narrowed.values()) == pytest.approx(0.1)
    everything = 1.75 + 2.0 + 0.1 + 3.0
    assert (await _report(client, group_by="assistant"))["helper"] == pytest.approx(everything)
    narrowed = await _report(client, group_by="day", assistant=helper)
    assert sum(narrowed.values()) == pytest.approx(everything)


async def test_a_team_projects_report_names_its_own_spend_only(
    client: AsyncClient, ledger: dict[str, Any]
) -> None:
    ada = (await _names(ADA))[0]
    path = f"/api/v1/projects/{ledger['project']['id']}/costs"
    assert await _report(client, path, group_by="person") == {
        "—": pytest.approx(4.0),
        ada: pytest.approx(0.6),
    }
    about = (await client.get(path)).json()["discussions_about"]
    assert about["spent_usd"] == pytest.approx(0.25), "an amount, never who"


async def test_the_member_page_and_the_spaces_list_name_no_one_else_s_personal_use(
    client: AsyncClient, ledger: dict[str, Any]
) -> None:
    ada_id = ledger["spaces"][ADA][1]
    seen = (await client.get(f"{ORG}/members/{ada_id}/profile")).json()
    assert seen["work"]["spend_month_usd"] == pytest.approx(0.6), "the team project's only"
    listed = (await client.get(f"{ORG}/spaces")).json()["items"]
    assert {row["user"]["email"]: row["month_spent_usd"] for row in listed} == {
        ADA: None,
        BOB: None,
        ADMIN: 0.1,
    }
    await as_user(client, ADA)
    own = (await client.get(f"{ORG}/members/{ada_id}/profile")).json()
    assert own["work"]["spend_month_usd"] == pytest.approx(1.0 + 0.25 + 0.6)
