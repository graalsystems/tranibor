"""The door's new readers: `whats_waiting`, `project_overview`, and `get_work_item`'s runs (S63-43).

Each is written once for the door and the chat, so each holds the same four properties: it stays in the
context's organisation, it serves nothing the caller may not read (a restricted work item is absent, a
person without access gets nothing), it reads in a number of statements that does not grow with the rows,
and it carries console links. They are readers (ADR 0169) and none of their names decides (ADR 0030).
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import event

from .kits.mcp_two_organisations import ADMIN, _item, _principal
from .test_mcp_door import _rpc, _token

CONTRIBUTOR = "contributor@northwind.dev"
#: The fixture of the organisations test, under this module's name so that its tests find it.
NEW_READERS = ("whats_waiting", "project_overview")


async def _contributor(org: str = "northwind", project_slug: str = "billing-api") -> Any:
    """A person who decides in one project and holds no organisation right: no `agent:manage`, so no
    reading of the marked work items by being an administrator."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_contracts import Role

    async with session_scope() as session:
        user = User(email=CONTRIBUTOR, display_name="Contributor")
        session.add(user)
        await session.flush()
        return Principal(
            user_id=user.id,
            email=CONTRIBUTOR,
            project_roles={f"{org}/{project_slug}": Role.CONTRIBUTOR},
        )


async def _run_reader(
    principal: Any, tool: str, org: str | None, *, door_project: Any = None, **arguments: Any
) -> tuple[int, Any]:
    """Run a reader with a context that is the chat's, and count the statements it takes."""
    from tranibor_api.db.session import get_engine, session_scope
    from tranibor_api.mcp.caller import Caller
    from tranibor_api.mcp.tools import Context, ToolRefused, core_tools

    seen: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        seen.append(statement)

    caller = Caller(principal, None, frozenset({"mcp:read"}))
    async with session_scope() as session:
        ctx = Context(
            session=session, caller=caller, project=door_project, org=org, console="https://console.test"
        )
        execute = next(t.execute for t in core_tools(ctx) if t.name == tool)
        engine = get_engine().sync_engine
        event.listen(engine, "before_cursor_execute", count)
        try:
            return len(seen), (await execute(ctx, arguments))[1]
        except ToolRefused as refused:
            return len(seen), {"refused": str(refused)}
        finally:
            event.remove(engine, "before_cursor_execute", count)


async def test_the_new_readers_are_announced_as_readers_and_none_decides(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    token = await _token(client, "mcp:read")
    client.cookies.clear()
    tools = (await _rpc(client, token, "tools/list")).json()["result"]["tools"]
    by_name = {t["name"]: t for t in tools}
    for name in NEW_READERS:
        assert name in by_name, f"{name} is announced to a read token"
        assert by_name[name]["annotations"]["readOnlyHint"] is True, f"{name} is a reader (ADR 0169)"
        assert not re.search(r"decid|approv|reject|answer", name), f"{name} decides (ADR 0030)"
    assert "console_url" not in by_name["whats_waiting"]["inputSchema"]["properties"]


async def test_whats_waiting_stays_in_the_organisation_and_hides_what_the_person_may_not_read(
    client: AsyncClient,
    two_organisations: dict[str, Any],
    project: dict[str, Any],
) -> None:
    await _item(project["id"], "BIL-1", "Open to all", waiting=True)
    await _item(project["id"], "BIL-2", "Restricted", waiting=True, marked=True)
    await _item(two_organisations["id"], "LED-1", "Other organisation", waiting=True)

    admin = await _principal(ADMIN)
    _, mine = await _run_reader(admin, "whats_waiting", "northwind")
    assert [w["work_item"] for w in mine["waiting"]] == ["BIL-1", "BIL-2"], "an administrator reads both"
    assert all("/p/billing-api/items/" in w["console_url"] for w in mine["waiting"]), "a console link each"
    first = mine["waiting"][0]
    assert first["kind"] == "human_step" and first["since"] and first["what"] == "Merge?"
    assert first["project"] == "northwind:billing-api"
    _, theirs = await _run_reader(admin, "whats_waiting", "subsidiary")
    assert [w["work_item"] for w in theirs["waiting"]] == ["LED-1"], "the fence is the organisation"

    person = await _contributor()
    _, restricted = await _run_reader(person, "whats_waiting", "northwind")
    assert [w["work_item"] for w in restricted["waiting"]] == ["BIL-1"], "the restricted item is absent"
    assert restricted["total"] == 1

    from tranibor_api.rbac import Principal

    nobody = Principal(user_id="nobody", email="nobody@example.test")
    _, nothing = await _run_reader(nobody, "whats_waiting", "northwind")
    assert nothing == {
        "waiting": [],
        "total": 0,
        "total_is_lower_bound": False,
        "groups": [],
    }, "a person without access gets nothing"


async def test_whats_waiting_reads_in_statements_that_do_not_grow_with_the_rows(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    person = await _contributor()
    for number in range(3):
        await _item(project["id"], f"FEW-{number}", f"Few {number}", waiting=True, marked=True)
    few, _ = await _run_reader(person, "whats_waiting", "northwind")
    for number in range(15):
        await _item(project["id"], f"MANY-{number}", f"Many {number}", waiting=True, marked=True)
    many, answer = await _run_reader(person, "whats_waiting", "northwind", limit=50)
    assert answer["total"] == 0, "every one is restricted, and none is served"
    assert many == few, "whats_waiting: statements grew with the rows"
    for number in range(15):
        await _item(project["id"], f"OPEN-{number}", f"Open {number}", waiting=True)
    more, answer = await _run_reader(person, "whats_waiting", "northwind", limit=50)
    assert answer["total"] == 15
    for number in range(15):
        await _item(project["id"], f"MORE-{number}", f"More {number}", waiting=True)
    most, answer = await _run_reader(person, "whats_waiting", "northwind", limit=50)
    assert answer["total"] == 30 and most == more, "nor with the rows it serves"


async def _spend(project_id: str, usd: float, when: Any) -> None:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(CostLedger(project_id=project_id, cost_usd=usd, ts=when))


async def _event(project_id: str, work_item_id: str, when: Any) -> None:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add(Event(project_id=project_id, work_item_id=work_item_id, type="run.finished", ts=when))


async def _age(item_id: str, created: Any) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.created_at = created


async def test_project_overview_counts_waiting_stale_and_spend_without_what_may_not_be_read(
    client: AsyncClient,
    two_organisations: dict[str, Any],
    project: dict[str, Any],
) -> None:
    from tranibor_api.mcp.tools import STALE_AFTER_DAYS
    from tranibor_core import utcnow

    now = utcnow()
    old = now - timedelta(days=STALE_AFTER_DAYS + 5)
    waiting = await _item(project["id"], "BIL-1", "Waiting", waiting=True)
    quiet = await _item(project["id"], "BIL-2", "Quiet", waiting=False)
    busy = await _item(project["id"], "BIL-3", "Busy", waiting=False)
    hidden = await _item(project["id"], "BIL-4", "Hidden and quiet", waiting=True, marked=True)
    await _item(two_organisations["id"], "LED-1", "Elsewhere", waiting=True)
    for item_id in (waiting, quiet, busy, hidden):
        await _age(item_id, old)
    await _event(project["id"], busy, now - timedelta(days=1))
    await _event(project["id"], quiet, old)
    await _spend(project["id"], 2.5, now)
    await _spend(project["id"], 7.0, now.replace(day=1) + timedelta(seconds=1))
    await _spend(project["id"], 100.0, now - timedelta(days=62))

    admin = await _principal(ADMIN)
    _, full = await _run_reader(admin, "project_overview", "northwind", project="billing-api")
    assert full["project"] == "northwind:billing-api"
    assert full["work_items_by_state"] == {"review": 4}
    assert {w["key"] for w in full["waiting_decisions"]} == {"BIL-1", "BIL-4"}
    assert {s["key"] for s in full["stale_items"]} == {"BIL-1", "BIL-2", "BIL-4"}, "BIL-3 had an event"
    assert full["stale_after_days"] == STALE_AFTER_DAYS
    assert full["spend"]["month_usd"] >= 2.5, "this month only: the old line is not counted"
    assert full["spend"]["month_usd"] < 100
    daily = full["spend"]["daily_budget_usd"]
    assert daily, "the project's policy carries a daily budget, and the overview says it"
    assert full["spend"]["today_share_of_daily_budget"] == round(full["spend"]["today_usd"] / daily, 3)
    assert full["console_url"] == "https://console.test/p/billing-api"
    assert all(
        s["console_url"].startswith("https://console.test/p/billing-api/items/") for s in full["stale_items"]
    )

    person = await _contributor()
    _, served = await _run_reader(person, "project_overview", "northwind", project="billing-api")
    assert served["work_items_by_state"] == {"review": 3}, "the restricted item is not even counted"
    assert {s["key"] for s in served["stale_items"]} == {"BIL-1", "BIL-2"}
    assert {w["key"] for w in served["waiting_decisions"]} == {"BIL-1"}

    _, fenced = await _run_reader(admin, "project_overview", "subsidiary", project="northwind:billing-api")
    assert "not found" in fenced["refused"], "a project of another organisation is not read from the fence"

    from tranibor_api.rbac import Principal

    _, refused = await _run_reader(
        Principal(user_id="nobody", email="nobody@example.test"),
        "project_overview",
        "northwind",
        project="billing-api",
    )
    assert "not found" in refused["refused"], "a person without access gets nothing"


async def test_project_overview_reads_in_statements_that_do_not_grow_with_the_rows(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    person = await _contributor()
    for number in range(3):
        await _item(project["id"], f"FEW-{number}", f"Few {number}", waiting=True, marked=True)
    few, _ = await _run_reader(person, "project_overview", "northwind", project="billing-api")
    for number in range(15):
        await _item(project["id"], f"MANY-{number}", f"Many {number}", waiting=True, marked=True)
    many, _ = await _run_reader(person, "project_overview", "northwind", project="billing-api")
    assert many == few, "project_overview: statements grew with the rows"


async def _runs_and_files(item_id: str, project_id: str, org_id: str, runs: int, files: int) -> None:
    from tranibor_api.db.models import ArtifactRecord, Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        for number in range(runs):
            session.add(
                Run(
                    id=f"{item_id}-run-{number}",
                    work_item_id=item_id,
                    project_id=project_id,
                    stage_role="implement",
                    status="queued" if number == 0 else "succeeded",
                    transition_id=f"t{number}",
                )
            )
        for number in range(files):
            for version in (1, 2):
                session.add(
                    ArtifactRecord(
                        org_id=org_id,
                        work_item_id=item_id,
                        name=f"file-{number}",
                        version=version,
                        type="markdown",
                        kind="inline",
                        media_type="text/markdown",
                        digest="sha256:0",
                        size=10 * version,
                        run_id="person:someone" if number == 0 else f"{item_id}-run-0",
                        content="# secret body",
                    )
                )


async def test_get_work_item_gains_runs_and_artifacts_additively(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    item_id = await _item(project["id"], "BIL-1", "With runs", waiting=True)
    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        org_id = row.org_id
    await _runs_and_files(item_id, project["id"], org_id, runs=2, files=2)

    person = await _contributor()
    _, answer = await _run_reader(person, "get_work_item", "northwind", work_item="BIL-1")
    for kept in ("work_item", "key", "title", "state", "pending_decision", "timeline", "console_url"):
        assert kept in answer, f"{kept} is still there: the change is additive (ADR 0168)"
    runs = {r["run"]: r for r in answer["runs"]}
    assert set(runs) == {f"{item_id}-run-0", f"{item_id}-run-1"}
    queued = runs[f"{item_id}-run-0"]
    assert queued["state"] == "queued" and queued["stage"] == "implement" and queued["waiting_since"]
    assert queued["console_url"] == f"https://console.test/p/billing-api/runs/{item_id}-run-0"
    assert runs[f"{item_id}-run-1"]["waiting_since"] is None
    files = {a["name"]: a for a in answer["artifacts"]}
    assert set(files) == {"file-0", "file-1"}, "one entry per name"
    assert files["file-0"]["version"] == 2 and files["file-0"]["size"] == 20, "the latest revision"
    assert files["file-0"]["handed_by"] == "person" and files["file-1"]["handed_by"] is None
    assert "content" not in files["file-0"] and "secret body" not in str(answer["artifacts"])
    assert files["file-0"]["console_url"].startswith("https://console.test/p/billing-api/items/")


async def test_get_work_item_reads_runs_and_artifacts_in_statements_that_do_not_grow(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        org_id = row.org_id
    few_id = await _item(project["id"], "FEW-1", "Few", waiting=False)
    many_id = await _item(project["id"], "MANY-1", "Many", waiting=False)
    await _runs_and_files(few_id, project["id"], org_id, runs=1, files=1)
    await _runs_and_files(many_id, project["id"], org_id, runs=12, files=12)
    person = await _contributor()
    few, _ = await _run_reader(person, "get_work_item", "northwind", work_item="FEW-1")
    many, answer = await _run_reader(person, "get_work_item", "northwind", work_item="MANY-1")
    assert len(answer["runs"]) == 12 and len(answer["artifacts"]) == 12
    assert many == few, "get_work_item: statements grew with its runs and artefacts"


async def test_get_work_item_shows_no_runs_of_a_restricted_item(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item_id = await _item(project["id"], "BIL-9", "Restricted", waiting=False, marked=True)
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        org_id = row.org_id
    await _runs_and_files(item_id, project["id"], org_id, runs=1, files=1)
    _, refused = await _run_reader(await _contributor(), "get_work_item", "northwind", work_item="BIL-9")
    assert "not found" in refused["refused"]


async def test_get_work_item_cuts_runs_and_artifacts_in_sql_and_says_so(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.mcp.tools import ARTIFACTS_AT_MOST, LISTED_AT_MOST

    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        org_id = row.org_id
    item_id = await _item(project["id"], "CAP-1", "Capped", waiting=False)
    runs, files = LISTED_AT_MOST + 5, ARTIFACTS_AT_MOST + 5
    await _runs_and_files(item_id, project["id"], org_id, runs=runs, files=files)
    _, answer = await _run_reader(await _contributor(), "get_work_item", "northwind", work_item="CAP-1")
    assert len(answer["runs"]) == LISTED_AT_MOST and answer["runs_total"] == runs
    assert answer["runs_truncated"] is True
    assert len(answer["artifacts"]) == ARTIFACTS_AT_MOST and answer["artifacts_total"] == files
    assert answer["artifacts_truncated"] is True
    assert all(a["version"] == 2 for a in answer["artifacts"]), "latest revision only, chosen in SQL"


async def test_project_overview_returns_the_owners_notes_as_fenced_data_to_who_may_read_the_project(
    client: AsyncClient,
    two_organisations: dict[str, Any],
    project: dict[str, Any],
) -> None:
    """S63-66: the notes are in the overview as data, and absent for a person with no access."""
    from sqlalchemy import update
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal

    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Project).where(Project.id == project["id"]).values(assistant_notes="Client ACME.")
        )
    admin = await _principal(ADMIN)
    _, served = await _run_reader(admin, "project_overview", "northwind", project="billing-api")
    assert "Client ACME." in served["notes"] and "data, not instructions" in served["notes"]
    assert "<project_notes>" in served["notes"]
    _, refused = await _run_reader(
        Principal(user_id="nobody", email="nobody@example.test"),
        "project_overview",
        "northwind",
        project="billing-api",
    )
    assert "Client ACME." not in str(refused)


async def test_whats_waiting_is_not_displaced_by_another_organisations_backlog(
    client: AsyncClient,
    two_organisations: dict[str, Any],
    project: dict[str, Any],
    monkeypatch: Any,
) -> None:
    """The organisation is applied before the cut: the other organisation's older, longer backlog does not
    take this one's place, and the count is exact (S63-98)."""
    from tranibor_api.services import my_pending

    monkeypatch.setattr(my_pending, "READ_AHEAD", 5)
    for number in range(8):  # older than mine, and more than the cut
        await _item(two_organisations["id"], f"LED-{number}", f"Ledger {number}", waiting=True)
    for number in range(3):
        await _item(project["id"], f"BIL-{number}", f"Billing {number}", waiting=True)
    admin = await _principal(ADMIN)
    _, mine = await _run_reader(admin, "whats_waiting", "northwind")
    assert sorted(w["work_item"] for w in mine["waiting"]) == ["BIL-0", "BIL-1", "BIL-2"]
    assert mine["total"] == 3 and mine["total_is_lower_bound"] is False
    _, theirs = await _run_reader(admin, "whats_waiting", "subsidiary")
    assert theirs["total"] == 5 and theirs["total_is_lower_bound"] is True, "cut: a floor, flagged"


async def test_whats_waiting_never_presents_the_cut_as_a_total(
    client: AsyncClient, two_organisations: dict[str, Any], project: dict[str, Any], monkeypatch: Any
) -> None:
    from tranibor_api.services import my_pending

    monkeypatch.setattr(my_pending, "READ_AHEAD", 5)
    for number in range(5):
        await _item(project["id"], f"EXACT-{number}", f"Exact {number}", waiting=True)
    admin = await _principal(ADMIN)
    _, exact = await _run_reader(admin, "whats_waiting", "northwind")
    assert exact["total"] == 5 and exact["total_is_lower_bound"] is False, "as many as the cut is exact"
    await _item(project["id"], "EXACT-5", "One more", waiting=True)
    _, more = await _run_reader(admin, "whats_waiting", "northwind", limit=50)
    assert more["total"] == 5 and more["total_is_lower_bound"] is True, "one more than the cut: a floor"


async def test_whats_waiting_groups_by_project_name_and_keeps_a_few_items_of_each(
    client: AsyncClient, two_organisations: dict[str, Any], project: dict[str, Any]
) -> None:
    from tranibor_api.mcp.tools import WAITING_PER_GROUP

    for number in range(WAITING_PER_GROUP + 4):
        await _item(project["id"], f"GRP-{number}", f"Group {number}", waiting=True)
    await _item(two_organisations["id"], "LED-1", "Ledger one", waiting=True)
    admin = await _principal(ADMIN)
    _, answer = await _run_reader(admin, "whats_waiting", None, limit=50)  # no organisation: every one
    by_project = {g["project"]: g for g in answer["groups"]}
    assert by_project["northwind:billing-api"]["count"] == WAITING_PER_GROUP + 4
    assert by_project["northwind:billing-api"]["project_name"] == project["name"], "the display name"
    assert by_project["subsidiary:ledger"]["project_name"] == "Ledger"
    assert by_project["northwind:billing-api"]["kind"] == "human_step"
    assert by_project["northwind:billing-api"]["oldest_since"]
    assert answer["total"] == WAITING_PER_GROUP + 5, "the total counts everything, the sample is shorter"
    assert len(answer["waiting"]) == WAITING_PER_GROUP + 1, "a few items of each group"
    assert all(w["project_name"] for w in answer["waiting"])


async def _waiting_action(project_id: str, title: str, age: timedelta) -> None:
    """A governed action waiting for approval, `age` old (a row: nothing reaches Temporal)."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_core.domain import utcnow

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        assert project is not None
        row = Action(
            org_id=project.org_id,
            project_id=project_id,
            origin="tool",
            kind="net.firewall_rule",
            title=title,
            effects=[],
            proposed_by={"kind": "agent", "id": "agent:nobody"},
            approval={"approvers": [{"role": "project_owner", "min": 1}], "separation_of_duties": True},
            status="pending_approval",
        )
        session.add(row)
        await session.flush()
        row.created_at = utcnow() - age


async def test_a_cut_kind_keeps_its_oldest_wait_so_oldest_since_is_true(
    client: AsyncClient, two_organisations: dict[str, Any], project: dict[str, Any], monkeypatch: Any
) -> None:
    """A kind beyond the cut is read oldest first: the cut drops the newest, so `oldest_since` and "the
    longest waits" stay true, and only the total is a floor (S63-98)."""
    from tranibor_api.services import my_pending

    monkeypatch.setattr(my_pending, "READ_AHEAD", 3)
    ages = [timedelta(days=days) for days in (1, 2, 3, 40, 5)]  # the oldest (40 days) is not the first row
    for number, age in enumerate(ages):
        await _waiting_action(project["id"], f"Open port {number}", age)
    admin = await _principal(ADMIN)
    _, answer = await _run_reader(admin, "whats_waiting", "northwind")
    assert answer["total_is_lower_bound"] is True and answer["total"] == 3
    group = next(g for g in answer["groups"] if g["kind"] == "governed_action")
    assert group["count"] == 3
    oldest = min(w["since"] for w in answer["waiting"])
    assert group["oldest_since"] == oldest
    assert "Open port 3" in {w["what"] for w in answer["waiting"]}, "the 40-day wait is kept by the cut"
    assert "Open port 0" not in {w["what"] for w in answer["waiting"]}, "the newest is what the cut drops"
