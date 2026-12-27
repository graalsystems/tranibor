# SPDX-License-Identifier: Apache-2.0
"""A project kept to its own members, on every method (ADR 0372 §4): a search is a POST, a write answers with
what it read, and what maintains the organisation still reaches every project.

`test_confidential_projects.py` walks the `GET` routes; this one walks the others.
"""

from __future__ import annotations

import re
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_contracts import Role
from tranibor_core import utcnow

from .test_confidential_projects import (
    ADMIN,
    CONTRIBUTOR,
    KEEPER,
    KEY,
    MARK,
    ORG,
    OWNER,
    SLUG,
    _addresses,
    clients,
    payroll,
)

__all__ = ["clients", "payroll"]  # fixtures, used by name


def _asked(schema: dict[str, Any], schemas: dict[str, Any], name: str = "") -> Any:
    """The smallest value a body's schema takes, its words the project's: what a caller who guesses sends."""
    if "$ref" in schema:
        return _asked(schemas[schema["$ref"].rsplit("/", 1)[1]], schemas, name)
    for union in ("anyOf", "oneOf", "allOf"):
        if union in schema:
            return _asked(schema[union][0], schemas, name)
    if "enum" in schema or "const" in schema:
        return schema.get("const", (schema.get("enum") or [None])[0])
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        wanted = set(schema.get("required", ())) | ({"q", "project"} & set(schema.get("properties", ())))
        return {key: _asked(schema["properties"][key], schemas, key) for key in sorted(wanted)}
    if kind == "array":
        return [_asked(schema["items"], schemas, name)] if schema.get("minItems") else []
    if kind in ("integer", "number"):
        return schema.get("minimum", 1)
    if kind == "boolean":
        return False
    return {"q": MARK, "email": KEEPER}.get(name, SLUG)


#: Not asked by the walk of the writes: they end or replace the walker's own session or role, and then every
#: later answer would be empty for the wrong reason.
ENDS_THE_WALK = re.compile(
    r"^/api/v1/(auth/|me/sessions|orgs/\{org\}/members|platform/users|orgs/\{org\}/security)"
)


async def _walk_the_writes(app: Any, client: AsyncClient, ids: dict[str, str]) -> dict[str, str]:
    """`method route → answer` of every other route whose answer carries the mark or an id of the project."""
    said: dict[str, str] = {}
    document = app.openapi()
    held = [value for name, value in ids.items() if name != "person"]
    for path, operations in sorted(document["paths"].items()):
        if ENDS_THE_WALK.match(path) or "/internal/" in path or "/webhooks/" in path:
            continue
        for method in sorted({"post", "put", "patch", "delete"} & set(operations)):
            content = operations[method].get("requestBody", {}).get("content", {})
            schema = content.get("application/json", {}).get("schema")
            body = _asked(schema, document["components"]["schemas"]) if schema else None
            for address in _addresses(path, ids):
                answer = await client.request(method, address, json=body)
                heard = answer.text.lower().replace(f'"q":"{MARK}"', "")
                named = [value for value in held if value.lower() in heard and value not in address]
                if MARK in heard or named:
                    said[f"{method.upper()} {path}"] = f"{address} {answer.status_code} {answer.text[:300]}"
    return said


@pytest.mark.parametrize("email", [KEEPER, CONTRIBUTOR, OWNER, ADMIN])
async def test_no_other_route_says_anything_of_it_either(
    app: Any, clients: dict[str, AsyncClient], payroll: dict[str, str], email: str
) -> None:
    """A search is a POST, and a write answers with what it read: every method is walked, not `GET` alone."""
    said = await _walk_the_writes(app, clients[email], payroll)
    if email == KEEPER:
        # The walk finds what it looks for when the reader may: otherwise it would prove nothing.
        assert {"POST /api/v1/orgs/{org}/search", "POST /api/v1/orgs/{org}/mentionables"} <= set(said)
        return
    assert said == {}
    still = await clients[email].get(f"/api/v1/orgs/{ORG}/projects")
    assert still.status_code == 200, "a route of the walk ended the walker's session: `ENDS_THE_WALK`"


async def test_the_search_and_the_mentions_find_it_for_its_people_only(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    async def heard(email: str) -> set[str]:
        found = set()
        for name, body in (
            ("search", {"q": MARK}),
            ("mentionables", {"q": MARK}),
            ("mentionables", {"project": SLUG}),
            ("mentionables", {"within": f"project:{SLUG}", "q": MARK}),
            ("usable-skills", {"q": MARK}),
        ):
            answer = await clients[email].post(f"/api/v1/orgs/{ORG}/{name}", json=body)
            if any(word in answer.text.replace(f'"q":"{MARK}"', "") for word in (MARK, payroll["item"])):
                found.add(f"{name} {body}")
        return found

    skill = f"---\nname: {MARK}-way\ndescription: How the {MARK} is done\n---\nDo it.\n"
    made = await clients[KEEPER].post(
        f"/api/v1/orgs/{ORG}/scoped-skills",
        json={"scope": "project", "project": SLUG, "files": {"SKILL.md": skill}},
    )
    assert made.status_code == 201, made.text
    # Whoever is on the project finds it, or the others' silence would prove nothing.
    assert {line.split()[0] for line in await heard(KEEPER)} == {"search", "mentionables", "usable-skills"}
    for email in (CONTRIBUTOR, OWNER, ADMIN):
        assert await heard(email) == set(), email


def test_every_request_is_filtered_but_the_writes_that_maintain_every_project(app: Any) -> None:
    from types import SimpleNamespace

    from tranibor_api.rbac import Principal
    from tranibor_api.services import confidential

    outsider = Principal(
        user_id="u", email="u@n.dev", org_roles={ORG: Role.ORG_ADMIN}, confidential={KEY: "the-project"}
    )
    routes = {
        f"{method.upper()} {path.removeprefix('/api/v1')}"
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    assert set(confidential.MAINTAINS) <= routes, "gone or renamed: the write no longer reaches every project"
    assert not [route for route in confidential.MAINTAINS if route.startswith("GET ")]
    filtered = set()
    for route in [*routes, "POST /an/extension/s/own"]:
        method, path = route.split(" ", 1)
        session: Any = SimpleNamespace(info={})
        confidential.read_as(session, outsider, method, f"/api/v1{path}")
        if session.info.get(confidential._HIDDEN):
            filtered.add(route)
        assert confidential.spoken(session, "the-project", SLUG) == confidential.SOME_PROJECT, route
    assert {*routes, "POST /an/extension/s/own"} - filtered == set(confidential.MAINTAINS)


async def test_a_list_of_slugs_leaves_it_out_and_keeps_it_when_it_is_saved(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    """A memory or a knowledge base served to several projects lists them by slug."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeGrant, MemoryStore, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        base = KnowledgeBase(org_id=org_id, slug="shared", name="Shared", scope="projects", projects=[SLUG])
        store = MemoryStore(
            org_id=org_id,
            slug="shared",
            display_name="Shared",
            scope="global",
            owner_key="org",
            reach="projects",
            projects=[SLUG],
        )
        session.add_all([base, store])
        await session.flush()
        given = {"org_id": org_id, "knowledge_base_id": base.id, "role": "viewer", "created_by": KEEPER}
        session.add(KnowledgeGrant(subject_type="project", subject=SLUG, **given))
    boss = clients[ADMIN]
    org = f"/api/v1/orgs/{ORG}"
    for address in ("memories", "memories/shared", "knowledge", "knowledge/shared", "ask/knowledge"):
        page = await boss.get(f"{org}/{address}")
        assert page.status_code == 200 and '"shared"' in page.text, page.text
        assert SLUG not in page.text, address
    # Saved again as it was shown, or renamed: what the administrator was not told of is not removed.
    for address, body in (
        ("memories/shared", {"display_name": "Again", "reach": "projects", "projects": []}),
        ("knowledge/shared", {"name": "Again", "scope": "projects", "projects": []}),
    ):
        saved = await boss.patch(f"{org}/{address}", json=body)
        assert saved.status_code == 200, saved.text
        assert SLUG not in saved.text
    emptied = await boss.put(f"{org}/knowledge/shared/grants", json={"grants": []})
    assert emptied.status_code == 200 and SLUG not in emptied.text, emptied.text
    async with session_scope(orgs="*") as session:
        for row in (KnowledgeBase, MemoryStore):
            kept = (await session.execute(select(row.projects).where(row.slug == "shared"))).scalar_one()
            assert kept == [SLUG], row.__name__
        assert (await session.execute(select(KnowledgeGrant.subject))).scalars().all() == [SLUG]


async def test_the_rights_on_code_and_memories_hold_without_the_filter(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    from types import SimpleNamespace

    from tranibor_api.rbac import Principal
    from tranibor_api.services.conversation_code import may_read_code
    from tranibor_api.services.memory_access import visible_to

    boss = Principal(
        user_id="u", email=ADMIN, org_roles={ORG: Role.ORG_ADMIN}, confidential={KEY: payroll["project"]}
    )
    assert may_read_code(boss, ORG, "another") and not may_read_code(boss, ORG, SLUG)
    theirs = SimpleNamespace(scope="project", projects=[SLUG], reach=None)
    another = SimpleNamespace(scope="project", projects=["another"], reach=None)
    assert visible_to(boss, ORG, another) and not visible_to(boss, ORG, theirs)


async def test_an_agent_it_uses_is_counted_and_the_project_not_named(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    from tranibor_api.db.models import ProjectAgent
    from tranibor_api.db.session import session_scope

    path = f"/api/v1/orgs/{ORG}/agents/clerk"
    made = await clients[ADMIN].post(
        f"/api/v1/orgs/{ORG}/agents", json={"slug": "clerk", "display_name": "C"}
    )
    assert made.status_code == 201, made.text
    pinned = await clients[KEEPER].put(
        f"/api/v1/projects/{payroll['project']}/agents/clerk", json={"version": 1}
    )
    assert pinned.status_code == 200, pinned.text
    refused = await clients[ADMIN].delete(path)
    assert refused.status_code == 409, refused.text
    assert "pinned by a confidential project" in refused.text and SLUG not in refused.text
    retired = await clients[ADMIN].post(f"{path}/lifecycle", json={"to": "retired", "reason": "over"})
    assert retired.status_code == 200, retired.text
    assert retired.json()["unpinned_projects"] == ["a confidential project"] and SLUG not in retired.text
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(ProjectAgent.id))).scalars().all() == []


async def test_whoever_leaves_is_relieved_of_what_they_held_there(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, payroll["item"])
        assert item is not None
        item.responsible_user_id, item.responsible_state = payroll["person"], "accepted"
        item.responsible_since, item.responsible_source = utcnow(), "claim"
    left = await clients[ADMIN].delete(
        f"/api/v1/orgs/{ORG}/members/{payroll['person']}", params={"everywhere": True}
    )
    assert left.status_code == 204, left.text
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, payroll["item"])
        assert item is not None and item.responsible_user_id is None


async def test_a_cap_counts_what_it_spent_whoever_asks(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    from tranibor_api.db.models import CostLedger, Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services import code_sessions, confidential

    outsider = Principal(
        user_id="u",
        email="u@n.dev",
        org_roles={ORG: Role.CONTRIBUTOR},
        confidential={KEY: payroll["project"]},
    )
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        ceiling = {"ceiling": {"budgets": {"monthly_org_usd": 100.0}}}
        organisation.settings = {**(organisation.settings or {}), "policy_ceiling": ceiling}
        session.add(CostLedger(project_id=payroll["project"], cost_usd=99.0, ts=utcnow()))
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalar_one()
        own = Project(org_id=organisation.id, slug="own", name="Own", config={})
        session.add(own)
        await session.flush()
        confidential.arm(session, outsider)
        reserved = await code_sessions._reserve(session, organisation, own)
    assert reserved.left["org_month"] == 1.0


async def test_an_administrator_gives_themselves_a_role_and_the_journal_says_so(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    """The way back into a project whose last member left (ADR 0372 §3); no other role has one."""
    members = f"/api/v1/orgs/{ORG}/members"
    for email, expected in ((OWNER, 403), (CONTRIBUTOR, 403), (ADMIN, 201)):
        role = {"email": email, "role": "viewer", "project_slug": SLUG}
        given = await clients[email].post(members, json=role)
        assert given.status_code == expected, given.text
    journal = await clients[ADMIN].get("/api/v1/audit", params={"org": ORG, "action": "member.add"})
    assert journal.status_code == 200 and ADMIN in journal.text, journal.text[:500]
    opened = await clients[ADMIN].get(f"/api/v1/projects/{payroll['project']}")
    assert opened.status_code == 200, opened.text
