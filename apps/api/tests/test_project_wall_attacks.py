# SPDX-License-Identifier: Apache-2.0
"""Attacks on the wall by project (S112-11, ADR 0393): one organisation, two customers, a session limited to
`mine`. PostgreSQL only."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import and_, delete, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError

from .conftest import without_postgres
from .kits.every_table import fresh, seed

pytestmark = without_postgres


@pytest.fixture
async def world(pg_app: Any) -> Any:
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return await seed(session, set(WALLS))


def _table(name: str) -> Any:
    from tranibor_api.db.base import Base

    return Base.metadata.tables[name]


async def _limit(session: Any, world: Any) -> None:
    from tranibor_api.db.session import limit_to_project, name_the_user

    await name_the_user(session, world.user["mine"])
    await limit_to_project(session, world.project["mine"])


async def _slugs(session: Any) -> list[str]:
    from tranibor_api.db.models import Project

    return sorted((await session.execute(select(Project.slug))).scalars())


async def _sqlstate(session: Any, statement: Any) -> str:
    """`ok:<rows>` or the SQLSTATE; the statement is undone either way."""
    savepoint = await session.begin_nested()
    try:
        return f"ok:{(await session.execute(statement)).rowcount}"
    except DBAPIError as error:
        return str(getattr(error.orig, "sqlstate", ""))
    finally:
        await savepoint.rollback()


# ─────────────────────────────── what holds ───────────────────────────────


async def test_the_product_s_role_is_under_every_wall(world: Any) -> None:
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        role = (
            await session.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        ).one()
        assert tuple(role) == (False, False)
        found = await session.execute(
            text(
                "SELECT relname FROM pg_class WHERE relkind = 'r' AND relrowsecurity AND relforcerowsecurity"
                " AND relnamespace = 'public'::regnamespace"
            )
        )
        forced = set(found.scalars())
        assert sorted(n for n, w in WALLS.items() if w.verdict != "none" and n not in forced) == []
        definers = await session.execute(
            text(
                "SELECT proname FROM pg_proc WHERE prosecdef AND pronamespace = 'public'::regnamespace "
                "UNION ALL SELECT viewname FROM pg_views WHERE schemaname = 'public'"
            )
        )
        assert definers.scalars().all() == []


async def test_statements_with_no_filter_never_reach_the_other_project(world: Any) -> None:
    """Every table with a `project_id`: count, update all, delete all."""
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import session_scope

    failures: list[str] = []
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        for name, wall in sorted(WALLS.items()):
            if wall.verdict not in {"own", "rows", "shared"} or name == "org_connectors":
                continue
            table = _table(name)
            theirs = table.c.project_id == world.project["theirs"]
            counted = select(func.count()).select_from(table).where(theirs)
            lift = text("SELECT set_config('app.current_project', '', true)")
            await session.execute(lift)
            before = await session.scalar(counted)  # a person's own policy may hide some already
            await _limit(session, world)
            if await session.scalar(select(func.count()).select_from(table).where(theirs)):
                failures.append(f"{name}: counted")
            savepoint = await session.begin_nested()
            try:
                await session.execute(update(table).values(project_id=table.c.project_id))
                await session.execute(delete(table))
                await session.execute(lift)
                if await session.scalar(counted) != before:
                    failures.append(f"{name}: the other project's rows went")
            except DBAPIError as error:
                if str(getattr(error.orig, "sqlstate", "")) not in {"42501", "23503", "23001", "P0001"}:
                    raise
            finally:
                await savepoint.rollback()
    assert failures == []


async def test_a_hidden_parent_and_an_absent_one_are_refused_alike(world: Any) -> None:
    """No oracle through foreign keys: the policy answers before the key."""
    from tranibor_api.db.session import session_scope

    table = _table("runs")
    row = fresh(world, "runs", world.rows["runs", "mine"][0])
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        hidden = {**row, "work_item_id": world.rows["work_items", "theirs"][0]["id"]}
        absent = {**row, "work_item_id": "00000000-0000-0000-0000-000000000000"}
        assert await _sqlstate(session, insert(table).values(**hidden)) == "42501"
        assert await _sqlstate(session, insert(table).values(**absent)) == "42501"


async def test_an_upsert_on_a_hidden_row_changes_nothing(world: Any) -> None:
    from tranibor_api.db.session import session_scope

    table = _table("work_items")
    theirs = world.rows["work_items", "theirs"][0]
    row = {**theirs, "project_id": world.project["mine"], "title": "taken"}
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        upsert = pg_insert(table).values(**row)
        assert (
            await _sqlstate(session, upsert.on_conflict_do_update(index_elements=["id"], set_={"title": "x"}))
            == "42501"
        )


async def test_the_next_request_on_the_same_connection_is_not_limited(world: Any) -> None:
    from tranibor_api.db.session import session_scope

    seen = []
    for _ in range(3):
        async with session_scope(orgs=["a"]) as session:
            seen.append(await session.scalar(text("SELECT pg_backend_pid()")))
            assert await _slugs(session) == ["customer-mine", "customer-theirs"]
            await _limit(session, world)
            assert await _slugs(session) == ["customer-mine"]
    assert len(set(seen)) < 3, "no connection was reused: nothing proven"


async def test_a_value_that_names_no_project_shows_nothing(world: Any) -> None:
    from tranibor_api.db.session import limit_to_project, session_scope

    for value in (" ", "*", "x' OR '1'='1", "00000000-0000-0000-0000-000000000000"):
        async with session_scope(orgs="*") as session:
            await limit_to_project(session, value)
            assert await _slugs(session) == []


async def test_the_platform_scope_does_not_lift_the_wall(world: Any) -> None:
    from tranibor_api.db.session import in_platform_scope, session_scope

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        async with in_platform_scope(session):
            assert await _slugs(session) == ["customer-mine"]


async def test_the_wall_comes_back_after_a_statement_fails_in_a_lifted_savepoint(world: Any) -> None:
    from tranibor_api.db.session import session_scope, without_the_project_wall

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        with pytest.raises(DBAPIError):
            async with (
                session.begin_nested(),
                without_the_project_wall(session, "the_organisations_models"),
            ):
                await session.execute(text("SELECT 1/0"))
        assert await _slugs(session) == ["customer-mine"]


async def test_a_file_of_the_other_customer_cannot_be_queued_for_deletion(world: Any) -> None:
    """The wall lets any insert into `object_deletions`; the organisation's policy is what refuses."""
    from tranibor_api.db.session import session_scope

    table = _table("object_deletions")
    key = f"orgs/{world.org}/work-items/{world.rows['work_items', 'theirs'][0]['id']}/artifacts/x/y"
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        row = fresh(world, "object_deletions", world.rows["object_deletions", "mine"][0]) | {"key": key}
        assert await _sqlstate(session, insert(table).values(**row)) == "42501"


# ──────────────── what holds, and no test of the commit would see removed ────────────────


async def test_no_table_that_names_a_project_is_left_without_a_wall(world: Any) -> None:
    from tranibor_api.db.base import Base
    from tranibor_api.db.project_wall import WALLS

    telling = {"projects", "work_items", "runs"}
    assert [
        name
        for name, table in Base.metadata.tables.items()
        if WALLS[name].verdict == "read"
        and ("project_id" in table.c or telling & {key.column.table.name for key in table.foreign_keys})
    ] == []


async def _hidden(world: Any, name: str, changes: dict[str, Any]) -> None:
    """A row of `mine`'s, written by the platform with `changes`, is not read under the wall."""
    from tranibor_api.db.session import session_scope

    table = _table(name)
    row = fresh(world, name, world.rows[name, "mine"][0]) | changes
    key = and_(*(table.c[c.name] == row[c.name] for c in table.primary_key))
    async with session_scope(orgs="*") as session:
        await session.execute(insert(table).values(**row))
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert (await session.execute(select(table).where(key))).first() is None


async def test_a_remote_agent_s_credential_is_not_read(world: Any) -> None:
    await _hidden(world, "org_secrets", {"name": "remote/theirs-agent/token"})


async def test_spend_made_about_the_other_project_is_not_read(world: Any) -> None:
    await _hidden(world, "cost_ledger", {"subject_project_id": world.project["theirs"]})


async def test_a_host_nobody_allowed_yet_is_not_read(world: Any) -> None:
    await _hidden(world, "org_egress_rules", {"host": "theirs.example", "status": "pending"})


async def test_an_alert_of_the_organisation_named_like_the_project_is_not_read(world: Any) -> None:
    await _hidden(world, "budget_alerts", {"scope": "org", "threshold": 99, "period_key": "other"})


async def test_a_file_is_not_handed_to_the_other_project_s_discussion(world: Any) -> None:
    from tranibor_api.db.session import session_scope

    table = _table("artifact_heads")
    head = world.rows["artifact_heads", "mine"][0]
    theirs = world.rows["agent_sessions", "theirs"][0]["id"]
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        moved = update(table).where(table.c.id == head["id"]).values(origin=theirs)
        assert await _sqlstate(session, moved) == "42501"


# ─────────────────────────── what the review found, held shut ───────────────────────────


async def test_the_tool_call_cap_commits_and_keeps_the_wall(world: Any) -> None:
    """`take_tool_call_slot` commits and sets again the organisations only (`services/tool_call_cap.py`)."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.tool_call_cap import take_tool_call_slot

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        run = await session.get(Run, world.rows["runs", "mine"][0]["id"])
        await take_tool_call_slot(session, run, "tool", 5)
        assert await _slugs(session) == ["customer-mine"]


async def test_a_wall_stated_in_a_savepoint_holds_after_it_rolls_back(world: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=["a"]) as session:
        savepoint = await session.begin_nested()
        await _limit(session, world)
        await savepoint.rollback()
        assert await _slugs(session) == ["customer-mine"]


@pytest.mark.parametrize("name", ["app_devices", "push_subscriptions"])
async def test_a_row_is_not_hung_on_the_other_customer_s_person_session(world: Any, name: str) -> None:
    """Taking the other customer's session would take their one device per session, and the row would go when
    that person's session goes."""
    from tranibor_api.db.session import session_scope

    table = _table(name)
    theirs = world.rows["user_sessions", "theirs"][0]["id"]
    async with session_scope(orgs="*") as session:
        await session.execute(delete(_table("app_devices")))  # free the seeded unique session
    row = fresh(world, name, world.rows[name, "mine"][0]) | {"session_id": theirs}
    if "endpoint_hash" in row:
        row["endpoint_hash"] = "another"
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert await _sqlstate(session, insert(table).values(**row)) == "42501"


async def test_no_unique_key_says_what_the_other_customer_has(world: Any) -> None:
    """Keys unique in the organisation answer 23505 for a value only the other project holds."""
    from tranibor_api.db.session import session_scope

    attempts = {
        "app_installations.slug": ("app_installations", "slug"),
        "org_connectors.name": ("org_connectors", "name"),
        "knowledge_bases.slug": ("knowledge_bases", "slug"),
    }
    found = []
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        for label, (name, column) in attempts.items():
            row = fresh(world, name, world.rows[name, "mine"][0])
            row[column] = world.rows[name, "theirs"][0][column]
            if await _sqlstate(session, insert(_table(name)).values(**row)) == "23505":
                found.append(label)
        projects = _table("projects")
        rename = update(projects).where(projects.c.id == world.project["mine"]).values(slug="customer-theirs")
        if await _sqlstate(session, rename) == "23505":
            found.append("projects.slug")
    assert found == []


async def test_deleting_oneself_takes_nothing_of_the_other_project(world: Any) -> None:
    """A person with a grant in both: `users` is writable by its owner, and the cascade ignores policies."""
    from tranibor_api.db.session import session_scope

    grants, users = _table("app_grants"), _table("users")
    person = "00000000-0000-7000-8000-000000000001"
    async with session_scope(orgs="*") as session:
        await session.execute(insert(users).values(id=person, email="both@x.test", display_name="both"))
        for side in ("mine", "theirs"):
            row = fresh(world, "app_grants", world.rows["app_grants", side][0]) | {"user_id": person}
            await session.execute(insert(grants).values(**row))
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        await session.execute(text("SELECT set_config('app.current_user', :u, true)"), {"u": person})
        await session.execute(delete(users).where(users.c.id == person))
    async with session_scope(orgs="*") as session:
        left = await session.scalar(
            select(func.count()).select_from(grants).where(grants.c.user_id == person)
        )
        assert left == 2, "the person still exists, with both grants"


async def test_a_limited_session_writes_nothing_of_the_organisation_s_own_tables(world: Any) -> None:
    """The organisation's tables are read, not written: identity providers, keys, groups, the settings."""
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        orgs = _table("organizations")
        groups = _table("org_groups")
        done = {
            "organizations": await _sqlstate(session, update(orgs).values(settings={"taken": True})),
            "org_groups": await _sqlstate(
                session,
                insert(groups).values(
                    id="g1", org_id=world.org, slug="g", name="g", source="manual", description=""
                ),
            ),
        }
    assert [table for table, state in done.items() if state == "ok:1"] == []


async def test_an_organisation_store_names_no_other_customer(world: Any) -> None:
    """`memory_stores.projects` of a store of the organisation lists project slugs, and is read."""
    from tranibor_api.db.session import session_scope

    stores = _table("memory_stores")
    key = stores.c.id == world.rows["memory_stores", "org"][0]["id"]
    async with session_scope(orgs="*") as session:
        await session.execute(update(stores).where(key).values(projects=["customer-theirs"]))
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        seen = (await session.execute(select(stores.c.projects).where(key))).scalar_one_or_none()
        assert seen in (None, [])


@pytest.mark.parametrize(
    ("name", "column", "parent"),
    [("artifacts", "run_id", "runs"), ("gateway_keys", "run_id", "runs")],
)
async def test_a_text_id_never_points_at_the_other_project(
    world: Any, name: str, column: str, parent: str
) -> None:
    """A column that names another table's row with no foreign key is judged by no wall."""
    from tranibor_api.db.session import session_scope

    row = fresh(world, name, world.rows[name, "mine"][0]) | {column: world.rows[parent, "theirs"][0]["id"]}
    if name == "artifacts":
        row["name"] = "planted"
    if name == "gateway_keys":
        row["key_id"] = "planted"
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert await _sqlstate(session, insert(_table(name)).values(**row)) == "42501"


# ───────────────────────────── the wall holds for the session ─────────────────────────────


async def test_the_wall_holds_after_a_commit_and_a_rollback(world: Any) -> None:
    from tranibor_api.db.session import limit_to_organisations, session_scope

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        for end in (session.commit, session.rollback):
            await end()
            assert await _slugs(session) == ["customer-mine"]
            assert (
                await session.scalar(text("SELECT current_setting('app.current_user', true)"))
                == (world.user["mine"])
            )
        # A scope named again after a commit narrows or widens the organisations, never the project.
        await session.commit()
        await limit_to_organisations(session, "*")
        assert await _slugs(session) == ["customer-mine"]


async def test_the_wall_stays_lifted_to_the_end_of_the_block_and_comes_back(world: Any) -> None:
    from tranibor_api.db.session import session_scope, without_the_project_wall

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        async with without_the_project_wall(session, "the_organisations_models"):
            await session.commit()
            assert await _slugs(session) == ["customer-mine", "customer-theirs"]
            savepoint = await session.begin_nested()
            await savepoint.rollback()
            assert await _slugs(session) == ["customer-mine", "customer-theirs"]
        assert await _slugs(session) == ["customer-mine"]
        await session.commit()
        assert await _slugs(session) == ["customer-mine"]


async def test_what_the_lift_read_does_not_stay_in_the_session(world: Any) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope, without_the_project_wall

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        async with without_the_project_wall(session, "the_organisations_models"):
            held = await session.get(Project, world.project["theirs"])
            assert held is not None
        assert held not in session
        assert await session.get(Project, world.project["theirs"]) is None


async def test_a_write_waiting_at_the_lift_is_judged_by_the_wall(world: Any) -> None:
    from tranibor_api.db.base import Base
    from tranibor_api.db.models.projects import PolicyDef
    from tranibor_api.db.session import session_scope, without_the_project_wall

    assert PolicyDef.__table__ is Base.metadata.tables["policies"]
    row = fresh(world, "policies", world.rows["policies", "theirs"][0]) | {"name": "planted"}
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        session.add(PolicyDef(**{("json_doc" if k == "json" else k): v for k, v in row.items()}))
        with pytest.raises(DBAPIError, match="row-level security"):
            async with without_the_project_wall(session, "the_organisations_models"):
                pass
        await session.rollback()


async def test_the_wall_is_not_lifted_for_a_reason_nobody_wrote_down(world: Any) -> None:
    from tranibor_api.db.session import session_scope, without_the_project_wall

    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        with pytest.raises(ValueError, match="not lifted"):
            async with without_the_project_wall(session, "because"):  # type: ignore[arg-type]
                pass
        assert await _slugs(session) == ["customer-mine"]


# ───────────────────────────────────── sessions of persons ─────────────────────────────────────


@pytest.mark.parametrize("name", ["app_devices", "push_subscriptions"])
async def test_a_row_is_hung_on_one_s_own_session_of_this_app_only(world: Any, name: str) -> None:
    from tranibor_api.db.session import session_scope

    table = _table(name)
    mine = world.rows["user_sessions", "mine"][0]
    stranger = "00000000-0000-7000-8000-00000000000a"
    async with session_scope(orgs="*") as session:
        await session.execute(delete(_table("app_devices")))
        users = _table("users")
        await session.execute(insert(users).values(id=stranger, email="s@x.test", display_name="s"))
    row = fresh(world, name, world.rows[name, "mine"][0]) | {"session_id": mine["id"]}
    if "endpoint_hash" in row:
        row["endpoint_hash"] = "another"
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert await _sqlstate(session, insert(table).values(**row)) == "ok:1"
        of_another = row | {"user_id": stranger}
        assert await _sqlstate(session, insert(table).values(**of_another)) == "42501"


# ───────────────────────────────── references written as text ─────────────────────────────────

#: (table, column, the table the value names, how the value is written).
TEXT_REFERENCES = [
    ("artifacts", "run_id", "runs", "{}"),
    ("artifacts", "run_id", "work_items", "a2a:{}"),
    ("artifacts", "run_id", "work_items", "work-item:{}"),
    ("artifacts", "run_id", "agent_sessions", "assistant:{}"),
    ("gateway_keys", "run_id", "runs", "{}"),
    ("gateway_keys", "run_id", "agent_sessions", "turn:{}:3"),
    ("gateway_keys", "run_id", "agent_sessions", "session:{}"),
    ("gateway_keys", "run_id", "code_sessions", "code:{}"),
    ("hand_off_receipts", "run_id", "runs", "{}"),
    ("write_batches", "run_id", "runs", "{}"),
    ("write_batch_lines", "action_id", "actions", "{}"),
    ("actions", "run_id", "runs", "{}"),
    ("outpost_calls", "run_id", "runs", "{}"),
    ("outpost_calls", "action_id", "actions", "{}"),
    ("outpost_runs", "conversation_id", "agent_sessions", "{}"),
    ("outpost_runs", "project_slug", "projects", "{}"),
    ("human_requests", "spent_by", "actions", "{}"),
    ("run_capability_grants", "request_id", "human_requests", "{}"),
    ("event_proposals", "work_item_id", "work_items", "{}"),
    ("artifact_schedules", "last_work_item_id", "work_items", "{}"),
    ("agent_sessions", "scope_ref", "work_items", "{}"),
    ("agent_sessions", "scope_ref", "projects", "{}"),
    ("decision_records", "project_slug", "projects", "{}"),
]


def test_every_judged_text_reference_is_attacked() -> None:
    from tranibor_api.db.project_wall import JUDGED

    attacked = {(table, column) for table, column, _, _ in TEXT_REFERENCES}
    assert set(JUDGED) - attacked == {("app_devices", "session_id"), ("push_subscriptions", "session_id")}


@pytest.mark.parametrize(("name", "column", "parent", "written"), TEXT_REFERENCES)
async def test_a_text_reference_names_a_row_of_this_project(
    world: Any, name: str, column: str, parent: str, written: str
) -> None:
    from tranibor_api.db.session import name_the_outpost, session_scope

    table = _table(name)
    row = world.rows[name, "mine"][0]
    key = and_(*(table.c[c] == v for c, v in world.key(name, row).items()))
    named = "slug" if column.endswith("_slug") else "id"
    # A runner's offer is written on the platform's scope only: tried there, where the wall is what is left.
    async with session_scope(orgs="*" if name == "outpost_runs" else ["a"]) as session:
        await _limit(session, world)
        await name_the_outpost(session, row.get("outpost_id"))
        for side, expected in (("mine", "ok:1"), ("theirs", "42501")):
            value = written.format(world.rows[parent, side][0][named])
            moved: Any = update(table).where(key).values({column: value})
            if name == "outpost_runs":  # what an offer names is frozen once placed: tried on a new one
                moved = insert(table).values(**fresh(world, name, row) | {column: value})
            state = await _sqlstate(session, moved)
            # A unique key may stop the honest write: the policy let it through, which is what is asked.
            assert state == expected or (side == "mine" and state == "23505"), (side, value, state)


async def test_a_dictated_note_s_key_is_written(world: Any) -> None:
    """`note:<uuid>` names no row (`services.apps.speech`): the key of a note is booked behind the wall."""
    from tranibor_api.db.session import session_scope

    row = fresh(world, "gateway_keys", world.rows["gateway_keys", "mine"][0]) | {
        "run_id": "note:1",
        "key_id": "note-key",
    }
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert await _sqlstate(session, insert(_table("gateway_keys")).values(**row)) == "ok:1"


async def test_a_turn_s_key_cannot_be_planted_for_the_other_project_s_discussion(world: Any) -> None:
    """`activity_turns._key_of` reads one key by `run_id`: a second one would make it fail."""
    from tranibor_api.db.session import session_scope

    table = _table("gateway_keys")
    theirs = world.rows["agent_sessions", "theirs"][0]["id"]
    row = fresh(world, "gateway_keys", world.rows["gateway_keys", "mine"][0])
    row |= {"key_id": "planted", "run_id": f"turn:{theirs}:1"}
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert await _sqlstate(session, insert(table).values(**row)) == "42501"


# ───────────────────────────────── the organisation's tables ─────────────────────────────────


async def test_the_organisation_s_tables_are_read_and_never_written(world: Any) -> None:
    """Every `read` table, seeded or not: what the wall lets through is the same read, and no write."""
    from tranibor_api.db.project_wall import WALLS
    from tranibor_api.db.session import session_scope

    failures: list[str] = []
    async with session_scope(orgs="*") as session:
        await _limit(session, world)
        for name, wall in sorted(WALLS.items()):
            if wall.verdict != "read":
                continue
            table = _table(name)
            column = next(iter(table.primary_key)).name
            counted = select(func.count()).select_from(table)
            await session.execute(text("SELECT set_config('app.current_project', '', true)"))
            there = await session.scalar(counted)
            await _limit(session, world)
            if await session.scalar(counted) != there:
                failures.append(f"{name}: not read as before")
            if not there:
                continue
            for act, statement in {
                "update": update(table).values({column: table.c[column]}),
                "delete": delete(table),
            }.items():
                # 42501 where the table's own rules already refuse the act.
                if (state := await _sqlstate(session, statement)) not in {"ok:0", "42501"}:
                    failures.append(f"{name}: {act} {state}")
            row = world.rows.get((name, "mine"))
            if row:
                state = await _sqlstate(session, insert(table).values(**fresh(world, name, row[0])))
                if state != "42501":
                    failures.append(f"{name}: insert {state}")
    assert failures == []


async def test_the_journal_s_head_is_written_by_the_journal_only(world: Any) -> None:
    from tranibor_api.audit import record
    from tranibor_api.db.session import session_scope

    heads = _table("audit_chain_heads")
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        await record(session, None, "app.proof", org_id=world.org)
        await session.flush()
        await record(session, None, "app.proof", org_id=world.org)
        await session.flush()
        seq = await session.scalar(select(heads.c.seq).where(heads.c.chain == world.org))
        assert seq is not None and seq >= 2
        assert await _sqlstate(session, update(heads).values(seq=0)) == "ok:0"
        assert await _sqlstate(session, delete(heads)) == "ok:0"
        forged = insert(heads).values(chain="forged", org_id=world.org, seq=1, hash="0" * 64)
        assert await _sqlstate(session, forged) == "42501"


async def test_a_person_s_session_is_ended_and_never_deleted(world: Any) -> None:
    from tranibor_api.db.session import session_scope

    sessions = _table("user_sessions")
    mine = sessions.c.id == world.rows["user_sessions", "mine"][0]["id"]
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert await _sqlstate(session, delete(sessions).where(mine)) == "ok:0"
        ended = update(sessions).where(mine).values(revoked_at=func.now())
        assert await _sqlstate(session, ended) == "ok:1"


@pytest.mark.parametrize(
    ("name", "column"),
    [
        ("projects", "slug"),
        ("agents", "slug"),
        ("memory_stores", "slug"),
        ("memory_stores", "owner_key"),
        ("org_connectors", "name"),
        ("knowledge_bases", "slug"),
        ("app_installations", "slug"),
        ("app_installations", "request_key"),
        ("erased_projects", "slug"),
    ],
)
async def test_a_name_unique_in_the_organisation_is_not_chosen_under_the_wall(
    world: Any, name: str, column: str
) -> None:
    from tranibor_api.db.session import session_scope

    table = _table(name)
    row = world.rows[name, "mine"][0]
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        renamed = update(table).where(table.c.id == row["id"]).values({column: "chosen"})
        assert await _sqlstate(session, renamed) == "42501"
        same = update(table).where(table.c.id == row["id"]).values({column: row[column]})
        assert await _sqlstate(session, same) == "ok:1"


@pytest.mark.parametrize(
    "name",
    ["agents", "memory_stores", "org_connectors", "knowledge_bases", "app_installations", "erased_projects"],
)
async def test_what_holds_such_a_name_is_not_made_under_the_wall(world: Any, name: str) -> None:
    from tranibor_api.db.session import session_scope

    table = _table(name)
    row = fresh(world, name, world.rows[name, "mine"][0])
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert await _sqlstate(session, insert(table).values(**row)) == "42501"


@pytest.mark.parametrize(
    ("projects", "read"),
    [([], True), (["customer-mine"], True), (["customer-mine", "customer-theirs"], False)],
)
async def test_an_organisation_store_is_read_when_it_names_nobody_else(
    world: Any, projects: list[str], read: bool
) -> None:
    from tranibor_api.db.session import session_scope

    stores = _table("memory_stores")
    key = stores.c.id == world.rows["memory_stores", "org"][0]["id"]
    async with session_scope(orgs="*") as session:
        await session.execute(update(stores).where(key).values(projects=projects))
    async with session_scope(orgs=["a"]) as session:
        await _limit(session, world)
        assert ((await session.execute(select(stores.c.id).where(key))).first() is not None) is read
