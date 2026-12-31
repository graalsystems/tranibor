"""Whether a member's space is served by a search engine that may reuse queries is the organisation's space
policy's to say (#4028, ADR 0386).

A space runs the default policy, which refuses query reuse and which nobody edits. Each guard has its test:
- under a ceiling that accepts reuse, with the setting on, a space is offered the engine that does not say
  whether it reuses queries, in the organisation's order; with the setting off it is not (as before);
- a ceiling that does not accept reuse keeps the engine out whatever the setting says;
- a team project is not read through the setting: its own policy decides, on or off.

- the member reads it in their own space's summary (`MySpace.policy.search_may_reuse_queries`) when the
  setting is on and the ceiling accepts reuse too, and only then; another organisation's setting says nothing
  of theirs.

That only an administrator sets it and that it is audited is in `test_space_policy`; what the readiness
tells the administrator is in `test_discussion_tools`.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import add_member, as_user
from .kits.spaces import POLICY, space_of_member
from .test_network_policy_api import CEILING_URL

ORG = "/api/v1/orgs/northwind"
ZERO = {"query_retention_days": 0, "query_reuse": False, "terms_ref": "contract 2026-07"}
REUSE_UNKNOWN = "does not say whether it reuses queries, and reuse is not allowed"


async def _declare(client: AsyncClient, type_name: str, **config: Any) -> None:
    body = {
        "name": f"search-{type_name}",
        "kind": "web_search",
        "type": type_name,
        "config": config,
        "secret_refs": {"api_key": "env:CONNECTOR_TEST_SEARCH_KEY"},
    }
    made = await client.post(f"{ORG}/connectors", json=body)
    assert made.status_code == 201, made.text


async def _two_engines(client: AsyncClient, *, ceiling_accepts_reuse: bool, setting: bool) -> None:
    """Staan, which does not say whether it reuses queries, asked first; an engine under a contract that
    reuses none after it."""
    await _declare(client, "staan", market="en-us", priority=1)
    await _declare(client, "brave", data_handling=ZERO)
    bound = {"mode": "allow", "allow_query_reuse": ceiling_accepts_reuse}
    stored = await client.put(CEILING_URL, json={"ceiling": {"web_search": bound}})
    assert stored.status_code == 200, stored.text
    put = await client.put(POLICY, json={"search_query_reuse_allowed": setting})
    assert put.status_code == 200, put.text


async def _served(project: Any) -> tuple[list[str], list[str]]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import web_search

    async with session_scope(orgs="*") as session:
        found, reasons = await web_search.backends_for(session, project)
        return [backend.name for backend in found], reasons


async def _team_project(project: dict[str, Any]) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None and row.kind != "personal"
        session.expunge(row)
        return row


async def test_a_space_is_offered_the_engine_once_the_ceiling_and_the_space_policy_accept_reuse(
    client: AsyncClient, admin: str
) -> None:
    await _two_engines(client, ceiling_accepts_reuse=True, setting=True)
    names, reasons = await _served(await space_of_member(admin))
    assert (names, reasons) == (["staan", "brave"], []), "the engine ranked first is asked first"


async def test_a_space_is_not_offered_the_engine_while_the_space_policy_does_not_accept_reuse(
    client: AsyncClient, admin: str
) -> None:
    await _two_engines(client, ceiling_accepts_reuse=True, setting=False)
    names, _ = await _served(await space_of_member(admin))
    assert names == ["brave"], "off by default: a ceiling that accepts reuse opens nothing in a space"
    # An organisation that never set its space policy reads the same.
    from sqlalchemy import delete
    from tranibor_api.db.models import OrgSpacePolicy
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        await session.execute(delete(OrgSpacePolicy))
    assert (await _served(await space_of_member(admin)))[0] == ["brave"]


async def test_the_space_policy_never_goes_beyond_the_ceiling(client: AsyncClient, admin: str) -> None:
    await _two_engines(client, ceiling_accepts_reuse=False, setting=True)
    space = await space_of_member(admin)
    assert (await _served(space))[0] == ["brave"]
    # With that engine alone, the space is offered no search, and the reason is the reuse.
    gone = await client.delete(f"{ORG}/connectors/search-brave")
    assert gone.status_code in (200, 204), gone.text
    names, reasons = await _served(space)
    assert names == [] and any(REUSE_UNKNOWN in reason for reason in reasons), reasons


async def test_a_team_project_is_not_read_through_the_space_policy(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _two_engines(client, ceiling_accepts_reuse=True, setting=True)
    team = await _team_project(project)
    assert (await _served(team))[0] == ["brave"], "the setting opened reuse in a team project"

    # Its own policy decides, and the setting switched off takes nothing from it.
    from .test_network_policy_api import _policy

    text = _policy(["docs.example.org"]) + "web_search: { allow_query_reuse: true }\n"
    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": text})
    assert saved.status_code == 200, saved.text
    assert (await client.put(POLICY, json={"search_query_reuse_allowed": False})).status_code == 200
    assert (await _served(team))[0] == ["staan", "brave"]
    assert (await _served(await space_of_member(admin)))[0] == ["brave"]


MEMBER = "member@northwind.dev"
SPACE = f"{ORG}/me/space"


async def _told(client: AsyncClient, email: str) -> Any:
    """What the member reads in their own space's summary, read as them."""
    from jsonschema import Draft202012Validator
    from tranibor_contracts import load_openapi

    await as_user(client, email)
    summary = await client.get(SPACE)
    assert summary.status_code == 200, summary.text
    schema = {"$ref": "#/components/schemas/MySpace", "components": load_openapi()["components"]}
    assert list(Draft202012Validator(schema).iter_errors(summary.json())) == [], summary.json()
    return summary.json()["policy"]["search_may_reuse_queries"]


async def _decide(client: AsyncClient, admin: str, *, ceiling_accepts_reuse: bool, setting: bool) -> None:
    await as_user(client, admin)
    bound = {"mode": "allow", "allow_query_reuse": ceiling_accepts_reuse}
    stored = await client.put(CEILING_URL, json={"ceiling": {"web_search": bound}})
    assert stored.status_code == 200, stored.text
    put = await client.put(POLICY, json={"search_query_reuse_allowed": setting})
    assert put.status_code == 200, put.text


async def test_the_member_reads_in_their_space_that_a_search_may_be_reused_only_when_it_may(
    client: AsyncClient, admin: str
) -> None:
    await add_member(client, MEMBER, "viewer")
    assert await _told(client, MEMBER) is False, "nothing is said under a policy nobody set"

    await _decide(client, admin, ceiling_accepts_reuse=True, setting=True)
    assert await _told(client, MEMBER) is True

    await _decide(client, admin, ceiling_accepts_reuse=True, setting=False)
    assert await _told(client, MEMBER) is False, "the setting is off"

    # On, under a ceiling that does not accept reuse: it has no effect, so nothing is said.
    await _decide(client, admin, ceiling_accepts_reuse=False, setting=True)
    assert await _told(client, MEMBER) is False

    # On, and the ceiling never opened web search: no search leaves a space at all.
    await as_user(client, admin)
    assert (await client.put(CEILING_URL, json={"ceiling": {}})).status_code == 200
    assert await _told(client, MEMBER) is False


async def test_another_organisation_s_setting_says_nothing_of_my_space(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.models import Organization, OrgSpacePolicy
    from tranibor_api.db.session import session_scope

    await add_member(client, MEMBER, "viewer")
    # This organisation's ceiling accepts reuse; its space policy does not.
    await _decide(client, admin, ceiling_accepts_reuse=True, setting=False)
    accepting = {"ceiling": {"web_search": {"mode": "allow", "allow_query_reuse": True}}}
    async with session_scope(orgs="*") as session:
        other = Organization(slug="elsewhere", name="Elsewhere", settings={"policy_ceiling": accepting})
        session.add(other)
        await session.flush()
        session.add(OrgSpacePolicy(org_id=other.id, search_query_reuse_allowed=True))
    assert await _told(client, MEMBER) is False, "another organisation's setting was read"
