# SPDX-License-Identifier: Apache-2.0
"""A discussion is about something: everything, a project or a work item (S63-32, ADR 0230 §1-2).

The scope is chosen when the conversation opens and checked as the console checks a page: a project or a
work item the person cannot see, or that belongs to another organisation, does not exist (404). It is stored
on the conversation, so `GET /me/conversations` filters on it, names it and counts the proposals waiting.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import as_user, make_project
from .kits.artifacts import _work_item
from .kits.assistant_install import (
    MARKET,
    NEWS,
    _bind,
    _connector,
    _install,
    _member,
    _plugin,
    offline,  # noqa: F401
)
from .kits.assistant_rights import ME, OPEN, _as
from .test_agent_sessions import Upstream, upstream  # noqa: F401

AUDIENCE = "investors"
PERSON = "probe@northwind.dev"


async def _ready(client: AsyncClient) -> None:
    await _plugin(client)
    await _connector("news-feed", NEWS)
    await _connector("markets", MARKET)
    installed = await _install(client, audience_groups=[AUDIENCE])
    assert installed.status_code == 201, installed.text
    await _bind(client, "news", "news-feed")
    ready = await _bind(client, "market_data", "markets")
    assert ready.json()["status"] == "ready", ready.text
    await as_user(client, "admin@northwind.dev")


async def _person(client: AsyncClient, app: Any) -> AsyncClient:
    await _member(client, PERSON, [AUDIENCE])
    return await _as(app, PERSON)


async def _open_about(person: AsyncClient, scope: dict[str, Any] | None) -> Any:
    return await person.post(OPEN, json={} if scope is None else {"scope": scope})


async def test_the_scope_is_stored_named_and_filterable(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    person = await _person(client, app)
    await _ready(client)
    project = await make_project(client, "billing-api")
    item = await _work_item(client, project)

    everything = await _open_about(person, None)
    about_project = await _open_about(person, {"kind": "project", "ref": "billing-api"})
    about_item = await _open_about(person, {"kind": "work_item", "ref": item["tracker_key"]})
    assert [r.status_code for r in (everything, about_project, about_item)] == [201, 201, 201]
    assert everything.json()["scope_kind"] == "organisation"
    assert everything.json()["scope_ref"] is None
    assert about_project.json()["scope_kind"] == "project"
    # Ids, never display names: a slug or a key may be renamed, the id does not move.
    assert about_project.json()["scope_ref"] == project["id"] != "billing-api"
    assert about_item.json()["scope_ref"] == item["id"] != item["tracker_key"]

    listed = (await person.get(f"{ME}/conversations")).json()["items"]
    by_id = {c["id"]: c for c in listed}
    assert by_id[about_project.json()["id"]]["scope_name"] == "billing-api"
    assert by_id[about_item.json()["id"]]["scope_name"] == f"{item['tracker_key']} Credit notes"
    assert by_id[everything.json()["id"]]["scope_name"] is None

    only_projects = (await person.get(f"{ME}/conversations", params={"scope_kind": "project"})).json()
    assert [c["id"] for c in only_projects["items"]] == [about_project.json()["id"]]
    this_item = await person.get(
        f"{ME}/conversations", params={"scope_kind": "work_item", "scope_ref": item["tracker_key"]}
    )
    assert [c["id"] for c in this_item.json()["items"]] == [about_item.json()["id"]]
    this_project = await person.get(
        f"{ME}/conversations", params={"scope_kind": "project", "scope_ref": "billing-api"}
    )
    assert [c["id"] for c in this_project.json()["items"]] == [about_project.json()["id"]]
    other = await person.get(
        f"{ME}/conversations", params={"scope_kind": "project", "scope_ref": "elsewhere"}
    )
    assert other.json()["items"] == []


async def test_a_subject_the_person_cannot_read_does_not_exist(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    person = await _person(client, app)
    await _ready(client)
    for scope in (
        {"kind": "project", "ref": "no-such-project"},
        {"kind": "project", "ref": "othercorp:billing-api"},
        {"kind": "work_item", "ref": "NOPE-1"},
    ):
        refused = await _open_about(person, scope)
        assert refused.status_code == 404, (scope, refused.text)
    # Nothing was opened by the refusals.
    assert (await person.get(f"{ME}/conversations")).json()["items"] == []


async def test_a_scope_must_name_its_subject_exactly_when_it_has_one(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    person = await _person(client, app)
    await _ready(client)
    for scope in ({"kind": "project"}, {"kind": "organisation", "ref": "x"}, {"kind": "team", "ref": "x"}):
        assert (await _open_about(person, scope)).status_code == 422, scope


async def test_the_list_counts_the_proposals_waiting(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, ConversationAction
    from tranibor_api.db.session import session_scope

    person = await _person(client, app)
    await _ready(client)
    opened = (await _open_about(person, None)).json()
    async with session_scope(orgs="*") as session:
        record = (
            await session.execute(select(AgentSessionRecord).where(AgentSessionRecord.id == opened["id"]))
        ).scalar_one()
        for status in ("proposed", "proposed", "executed"):
            session.add(
                ConversationAction(
                    org_id=record.org_id,
                    conversation_id=record.id,
                    user_id=record.user_id,
                    need="news",
                    operation="post",
                    summary="Post it",
                    status=status,
                )
            )
    listed = (await person.get(f"{ME}/conversations")).json()["items"]
    assert [c["pending_proposals"] for c in listed] == [2]


async def _second_organisation(person_email: str, key: str, *, member: bool) -> dict[str, str]:
    """An organisation `contoso` with a project `billing-api` and a work item `key`, the same names as
    northwind's; `person_email` is a member of it when `member`."""
    from tranibor_api.db.models import Membership, Organization, Project, User, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = Organization(slug="contoso", name="Contoso")
        session.add(organisation)
        await session.flush()
        project = Project(org_id=organisation.id, slug="billing-api", name="Contoso billing")
        session.add(project)
        await session.flush()
        item = WorkItem(project_id=project.id, tracker_key=key, title="Contoso secret title")
        session.add(item)
        await session.flush()
        if member:
            user = (await session.execute(select(User).where(User.email == person_email))).scalar_one()
            session.add(Membership(user_id=user.id, org_id=organisation.id, role="contributor"))
        return {"project": project.id, "item": item.id}


async def test_the_list_filter_ignores_organisations_the_caller_is_not_in(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    person = await _person(client, app)
    await _ready(client)
    project = await make_project(client, "billing-api")
    item = await _work_item(client, project)
    opened = (await _open_about(person, {"kind": "work_item", "ref": item["tracker_key"]})).json()
    # Another organisation, which the person is not in, has the same project slug and work item key.
    await _second_organisation(PERSON, item["tracker_key"], member=False)

    by_key = await person.get(
        f"{ME}/conversations", params={"scope_kind": "work_item", "scope_ref": item["tracker_key"]}
    )
    assert by_key.status_code == 200, by_key.text
    assert [c["id"] for c in by_key.json()["items"]] == [opened["id"]]
    by_slug = await person.get(
        f"{ME}/conversations", params={"scope_kind": "project", "scope_ref": "billing-api"}
    )
    assert by_slug.status_code == 200, by_slug.text


async def test_the_list_filter_refuses_a_key_found_in_two_of_the_callers_organisations(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    person = await _person(client, app)
    await _ready(client)
    project = await make_project(client, "billing-api")
    item = await _work_item(client, project)
    opened = (await _open_about(person, {"kind": "work_item", "ref": item["tracker_key"]})).json()
    other = await _second_organisation(PERSON, item["tracker_key"], member=True)

    # Ambiguous: refused as the opening refuses it, never silently the first match.
    for params in (
        {"scope_kind": "work_item", "scope_ref": item["tracker_key"]},
        {"scope_kind": "project", "scope_ref": "billing-api"},
    ):
        refused = await person.get(f"{ME}/conversations", params=params)
        assert refused.status_code == 404, (params, refused.text)
    # The id and the qualified form say which one is meant.
    by_id = await person.get(
        f"{ME}/conversations", params={"scope_kind": "work_item", "scope_ref": item["id"]}
    )
    assert [c["id"] for c in by_id.json()["items"]] == [opened["id"]]
    qualified = await person.get(
        f"{ME}/conversations", params={"scope_kind": "project", "scope_ref": "contoso:billing-api"}
    )
    assert qualified.status_code == 200 and qualified.json()["items"] == [], qualified.text
    assert other["project"] != project["id"]


async def test_a_work_item_key_qualified_by_its_organisation_is_never_ambiguous(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    """S63-95: S63-56 sends a ticket's bare key; the same key in two of the person's organisations made the
    list 404. `org:KEY` names the organisation, in the list filter and when opening."""
    person = await _person(client, app)
    await _ready(client)
    project = await make_project(client, "billing-api")
    item = await _work_item(client, project)
    key = item["tracker_key"]
    await _second_organisation(PERSON, key, member=True)
    bare = await person.get(f"{ME}/conversations", params={"scope_kind": "work_item", "scope_ref": key})
    assert bare.status_code == 404, "the bare key is still ambiguous"

    opened = await _open_about(person, {"kind": "work_item", "ref": f"northwind:{key}"})
    assert opened.status_code == 201, opened.text
    assert opened.json()["scope_ref"] == item["id"]
    mine = await person.get(
        f"{ME}/conversations", params={"scope_kind": "work_item", "scope_ref": f"northwind:{key}"}
    )
    assert [c["id"] for c in mine.json()["items"]] == [opened.json()["id"]]
    theirs = await person.get(
        f"{ME}/conversations", params={"scope_kind": "work_item", "scope_ref": f"contoso:{key}"}
    )
    assert theirs.status_code == 200 and theirs.json()["items"] == [], theirs.text
    # Another organisation's qualifier does not open a discussion in this organisation's door.
    wrong = await _open_about(person, {"kind": "work_item", "ref": f"contoso:{key}"})
    assert wrong.status_code == 404, wrong.text
    # A qualifier that is not one of the person's organisations is part of the key: found in none.
    unknown = await person.get(
        f"{ME}/conversations", params={"scope_kind": "work_item", "scope_ref": f"nowhere:{key}"}
    )
    assert unknown.status_code == 200 and unknown.json()["items"] == [], unknown.text


async def test_a_scope_ref_without_its_kind_is_refused(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    person = await _person(client, app)
    await _ready(client)
    refused = await person.get(f"{ME}/conversations", params={"scope_ref": "billing-api"})
    assert refused.status_code == 422, refused.text


async def test_a_work_item_title_is_not_shown_to_someone_who_lost_access(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    person = await _person(client, app)
    await _ready(client)
    project = await make_project(client, "billing-api")
    item = await _work_item(client, project)
    opened = (await _open_about(person, {"kind": "work_item", "ref": item["tracker_key"]})).json()
    shown = (await person.get(f"{ME}/conversations")).json()["items"]
    assert shown[0]["scope_name"] == f"{item['tracker_key']} Credit notes"

    # The item is now marked with a knowledge base the person does not read.
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.restricted_knowledge = ["hr"]
    hidden = (await person.get(f"{ME}/conversations")).json()["items"]
    assert [c["id"] for c in hidden] == [opened["id"]]
    assert hidden[0]["scope_name"] is None
    assert hidden[0]["scope_ref"] == item["id"]
    one = (await person.get(f"{ME}/conversations/{opened['id']}")).json()
    assert one["scope_name"] is None


async def test_a_project_name_is_not_shown_to_someone_who_cannot_read_it_now(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal, Role
    from tranibor_api.services.conversation_scope import with_scope_names

    person = await _person(client, app)
    await _ready(client)
    project = await make_project(client, "billing-api")
    opened = (await _open_about(person, {"kind": "project", "ref": project["id"]})).json()
    async with session_scope(orgs="*") as session:
        record = (
            await session.execute(select(AgentSessionRecord).where(AgentSessionRecord.id == opened["id"]))
        ).scalar_one()
        member = Principal(user_id="u", email=PERSON, org_roles={"northwind": Role.CONTRIBUTOR})
        gone = Principal(user_id="u", email=PERSON, org_roles={"contoso": Role.CONTRIBUTOR})
        assert await with_scope_names(session, member, [record]) == {record.id: "billing-api"}
        assert await with_scope_names(session, gone, [record]) == {}


def test_the_scope_index_is_in_the_migration_and_the_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pathlib

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AgentSessionRecord

    columns = ["user_id", "scope_kind", "scope_ref", "last_activity_at"]
    api = pathlib.Path(__file__).resolve().parents[1]
    database = tmp_path / "scope.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    config = Config(str(api / "alembic.ini"))
    config.set_main_option("script_location", str(api / "src" / "tranibor_api" / "migrations"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{database}")
    command.upgrade(config, "7d2b5e9a1c34")
    indexes = inspect(create_engine(f"sqlite:///{database}")).get_indexes("agent_sessions")
    assert [i["column_names"] for i in indexes if i["name"] == "ix_agent_sessions_user_scope"] == [columns]
    command.downgrade(config, "4c8e1a7d2f90")
    indexes = inspect(create_engine(f"sqlite:///{database}")).get_indexes("agent_sessions")
    assert "ix_agent_sessions_user_scope" not in {i["name"] for i in indexes}
    model = {i.name: [c.name for c in i.columns] for i in AgentSessionRecord.__table__.indexes}
    assert model["ix_agent_sessions_user_scope"] == columns
    get_settings.cache_clear()
