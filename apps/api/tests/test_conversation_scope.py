# SPDX-License-Identifier: Apache-2.0
"""A discussion is about something: everything, a project or a work item (S63-32, ADR 0230 §1-2).

The scope is chosen when the conversation opens and checked as the console checks a page: a project or a
work item the person cannot see, or that belongs to another organisation, does not exist (404). It is stored
on the conversation, so `GET /me/conversations` filters on it, names it and counts the proposals waiting.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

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
    assert about_project.json()["scope_ref"] == "billing-api"
    # A work item is kept by its id: the key may be renamed, the id does not move.
    assert about_item.json()["scope_ref"] == item["id"]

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
