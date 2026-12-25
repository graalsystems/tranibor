"""A member's own token is the person's identity (ADR 0334 §10, S102-09).

A plugin's server that marks a member secret `required` answers no call without it, and no organisation-level
token answers instead: the connector is called in the person's mode `member_secret`. Ask may open it, a
member sees it as a source to give their token to, a recipe's run calls it as its owner with their token, a
call for a member who has not given it is refused `member_secret_missing` before it leaves, and a scheduled
run reaches it only under a delegation (`identity_unavailable` otherwise, the schedule stopped). Each guard
removed once turns a case below red. The connectors and the data are invented.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.services.plugin_servers import use_plugin_transport

from .kits.recipe_identity import CALL, _recipe, _schedule, seeded  # noqa: F401
from .kits.spaces import make_space
from .test_broker import supplier  # noqa: F401 - a fixture imported for its use here
from .test_member_secrets import (  # noqa: F401 - fixtures imported for their use here
    ADMIN,
    FIELDS,
    TOKEN,
    Server,
    _put,
    sealed_store,
    server,
)

ORG = "/api/v1/orgs/northwind"
#: The server answers no call without the member's user token; their key stays optional.
REQUIRED = [{**FIELDS[0], "required": True}, FIELDS[1]]


async def _requires_the_member_token(owner: str) -> None:
    """`fournisseur`'s server requires the member's own token; the recipe runs in its owner's space."""
    from tranibor_api.db.models import OrgConnector, Project, Run
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (await session.execute(select(OrgConnector))).scalar_one()
        # As the platform declares it: the server's address is there, and nowhere in the configuration.
        connector.plugin_server = {
            **(connector.plugin_server or {}),
            "url": "http://fournisseur.test/mcp",
            "member_secret_fields": REQUIRED,
        }
        connector.config = {k: v for k, v in (connector.config or {}).items() if k != "url"}
        (run,) = (await session.execute(select(Run))).scalars().all()
        project = await session.get(Project, run.project_id)
        assert project is not None
        await make_space(session, project, owner)


class _Guarded:
    """A plugin's server as the platform runs it: it answers whoever holds `token`, anyone when it is None."""

    def __init__(self, token: str | None = "platform-token") -> None:
        self.token = token
        self.sent: list[tuple[str, str]] = []
        self.bearers: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bearer = request.headers.get("authorization", "")
        self.sent.append((str(request.url), body["method"]))
        self.bearers.append(bearer)
        if self.token is not None and bearer != f"Bearer {self.token}":
            return httpx.Response(401, json={"error": "unauthorized"})
        if body["method"] == "notifications/initialized":
            return httpx.Response(202)
        result: dict[str, Any] = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "s"}}
        if body["method"] == "tools/list":
            result = {"tools": [{"name": "read_it", "inputSchema": {"type": "object"}}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})


def test_a_required_member_secret_is_a_person_s_mode_and_an_optional_one_is_not() -> None:
    from tranibor_api.services.ask_sources import not_offerable, reach_identity

    def connector(fields: list[dict[str, Any]] | None) -> Any:
        server = {"member_secret_fields": fields} if fields is not None else None
        return SimpleNamespace(name="ledger", kind="mcp", type="mcp", config={}, plugin_server=server)

    assert reach_identity(connector(REQUIRED)) == "member_secret"
    assert not_offerable(connector(REQUIRED)) is None, "Ask may open it"
    for fields in (FIELDS, [], None):
        # An optional member secret leaves the organisation's token answering: its own identity only.
        assert reach_identity(connector(fields)) is None
        assert not_offerable(connector(fields)) == "own_identity_only"


async def test_the_administrators_page_shows_it_offerable_and_a_member_is_told_where_to_give_their_token(
    client: AsyncClient,
    seeded: tuple[str, dict[str, str]],
    server: Server,
) -> None:
    guarded_by = _Guarded()
    use_plugin_transport(httpx.MockTransport(guarded_by.handle))
    found = await _recipe(client, initiated_by=f"person:{ADMIN}", member_secrets=False)
    await _requires_the_member_token(found["owner"])

    listed = await client.get(f"{ORG}/ask/connectors")
    assert listed.status_code == 200, listed.text
    (row,) = [c for c in listed.json()["items"] if c["name"] == "fournisseur"]
    assert (row["identity"], row["not_offerable"]) == ("member_secret", None), row
    opened = await client.put(f"{ORG}/ask/connectors/fournisseur")
    assert opened.status_code == 200 and opened.json()["offered"] is True, opened.text
    assert guarded_by.sent and set(guarded_by.sent) == {("http://fournisseur.test/mcp", "initialize")}
    assert "platform-token" not in " ".join(guarded_by.bearers), "the server's own token is no probe"

    sources = await client.get("/api/v1/me/conversations/sources", params={"org": "northwind"})
    (source,) = sources.json()["items"]
    assert (source["identity"], source["state"]) == ("member_secret", "connect"), source
    assert "/account?org=northwind#connector-secrets" in source["connect_url"]
    assert (await _put(client, name="fournisseur")).status_code == 200
    sources = await client.get("/api/v1/me/conversations/sources", params={"org": "northwind"})
    (source,) = sources.json()["items"]
    assert (source["state"], source["connect_url"]) == ("ready", None), "the token given, the source is ready"


async def test_a_plugin_s_server_that_answers_anyone_is_not_opened_and_one_that_is_down_is_a_502(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    found = await _recipe(client, initiated_by=f"person:{ADMIN}", member_secrets=False)
    await _requires_the_member_token(found["owner"])
    use_plugin_transport(httpx.MockTransport(_Guarded(token=None).handle))
    refused = await client.put(f"{ORG}/ask/connectors/fournisseur")
    assert (refused.status_code, refused.json()["code"]) == (422, "identity_not_enforced"), refused.text
    assert refused.json()["reason"] == "unauthenticated_listing"

    use_plugin_transport(httpx.MockTransport(lambda request: httpx.Response(503, text="down")))
    down = await client.put(f"{ORG}/ask/connectors/fournisseur")
    assert (down.status_code, down.json()["code"]) == (502, "probe_failed"), down.text
    listed = await client.get(f"{ORG}/ask/connectors")
    assert [c["offered"] for c in listed.json()["items"] if c["name"] == "fournisseur"] == [False]


async def test_a_call_for_a_member_who_gave_no_token_is_refused_before_it_leaves(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    base, headers = seeded
    found = await _recipe(client, initiated_by=f"person:{ADMIN}", scheduled=False, member_secrets=False)
    await _requires_the_member_token(found["owner"])

    refused = await client.post(f"{base}/{CALL}", headers=headers, json={})
    assert refused.status_code == 200, refused.text
    answer = refused.json()
    assert answer["status_code"] == 422 and answer["result"]["type"] == "member_secret_missing", answer
    assert "My account" in answer["result"]["error"] and "user_token" in answer["result"]["error"]
    assert answer["result"]["connect_url"].endswith("/account?org=northwind#connector-secrets")
    assert server.requests == [], "nothing left, not even under the organisation's own token"

    assert (await _put(client, name="fournisseur")).status_code == 200
    called = await client.post(f"{base}/{CALL}", headers=headers, json={})
    assert called.json()["status_code"] == 200, called.text
    (sent,) = server.calls
    assert sent.headers["x-tranibor-member-secret-user-token"] == TOKEN, "as the person, with their token"


async def test_a_scheduled_run_without_a_delegation_never_reaches_it_and_its_schedule_stops(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    base, headers = seeded
    found = await _recipe(client, initiated_by=f"subscriber:{ADMIN}", member_secrets=False)
    await _requires_the_member_token(found["owner"])
    assert (await _put(client, name="fournisseur")).status_code == 200, "the owner gave their token"

    refused = await client.post(f"{base}/{CALL}", headers=headers, json={})
    answer = refused.json()
    assert answer["status_code"] == 422 and answer["result"]["type"] == "identity_unavailable", answer
    assert server.requests == [], "nobody stands behind a scheduled run: their token is not sent for them"
    stopped = await _schedule(found["artifact"])
    assert stopped.enabled is False
    assert "member_secret" in str(stopped.stopped) and "delegation" in str(stopped.stopped), stopped.stopped


def test_only_a_delegation_with_its_person_lets_a_scheduled_run_reach_it() -> None:
    from tranibor_api.services.identity_exchange import SERVICE, Acting
    from tranibor_api.services.task_reads import _why_a_person

    tool = SimpleNamespace(
        connector=SimpleNamespace(name="ledger", plugin_server={"member_secret_fields": REQUIRED})
    )
    behind = Acting(SERVICE, person="u1")
    assert _why_a_person(tool, behind, delegated=False) is not None  # type: ignore[arg-type]
    assert _why_a_person(tool, behind, delegated=True) is None  # type: ignore[arg-type]
    for nobody in (None, Acting(SERVICE)):
        assert _why_a_person(tool, nobody, delegated=True) is not None  # type: ignore[arg-type]


async def test_a_call_with_nobody_behind_it_is_refused_whatever_the_door(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    # The broker's own guard, under any caller: a run that is no recipe's and names no person.
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import ALL_ORGS, session_scope

    base, headers = seeded
    found = await _recipe(client, initiated_by=f"person:{ADMIN}", member_secrets=False)
    await _requires_the_member_token(found["owner"])
    assert (await _put(client, name="fournisseur")).status_code == 200
    async with session_scope(orgs=ALL_ORGS) as session:
        (run,) = (await session.execute(select(Run))).scalars().all()
        item = await session.get(WorkItem, run.work_item_id)
        assert item is not None
        item.documents, item.initiated_by, run.initiated_by = {}, "trigger:nightly", "trigger:nightly"

    refused = await client.post(f"{base}/{CALL}", headers=headers, json={})
    answer = refused.json()
    assert answer["status_code"] == 422 and answer["result"]["type"] == "identity_unavailable", answer
    assert server.requests == []
