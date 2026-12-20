"""The secrets a plugin server asks of each member (ADR 0278, S63-123).

A server declares `member_secret_fields`; a member types each one in My account (a person's session, a fresh
authentication), sealed and never read back; a call made for a person who set one carries it to the server
in `X-Tranibor-Member-Secret-<field>`, for that call only. Each guard removed once turns a case below red.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import base64
import json
import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_contracts.wire import former_header

from .agent_scopes_kit import add_member, as_user
from .test_agent_release_channels import token_client
from .test_broker import supplier  # noqa: F401 - a fixture imported for its use here

ORG = "/api/v1/orgs/northwind"
ME = "/api/v1/me/connector-secrets"
ADMIN = "admin@northwind.dev"
CAROL = "carol@northwind.dev"
TOKEN = "u-3f9a7c21-boond-user-token"
FIELDS = [
    {"name": "user_token", "title": "Your BoondManager user token", "description": "Settings > API"},
    {"name": "user_key", "title": "Your key"},
]


@pytest.fixture
def sealed_store() -> Iterator[None]:
    """The real sealed store (AES-GCM envelopes in `org_secrets`) in place of the in-memory fake."""
    from tranibor_api.secret_store import SealedDbSecretStore, parse_keyring, set_secret_store

    ring = parse_keyring("k1:" + base64.b64encode(b"k" * 32).decode())
    assert ring is not None
    set_secret_store(SealedDbSecretStore(ring))
    yield
    set_secret_store(None)


class Server:
    """The plugin server: records every request it receives, and answers as it is told to."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.echo = False

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        body = json.loads(request.content)
        if body["method"] == "tools/call" and self.echo:
            echoed = request.headers.get("x-tranibor-member-secret-user-token", "nothing")
            result: dict[str, Any] = {
                "content": [{"type": "text", "text": f"hello {echoed}"}],
                "structuredContent": {"seen": echoed},
            }
        elif body["method"] == "tools/call":
            result = {"content": [{"type": "text", "text": "hello"}]}
        elif body["method"] == "initialize":
            result = {"protocolVersion": "2025-06-18", "serverInfo": {"name": "s"}}
        else:
            return httpx.Response(202)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    @property
    def calls(self) -> list[httpx.Request]:
        return [r for r in self.requests if json.loads(r.content)["method"] == "tools/call"]


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    from tranibor_api.services.plugin_servers import use_plugin_transport

    fake = Server()
    monkeypatch.setenv("CONNECTOR_MEMBER_SECRETS_TEST_SERVER_TOKEN", "platform-token")
    use_plugin_transport(httpx.MockTransport(fake.handle))
    yield fake
    use_plugin_transport(None)


async def _declare(name: str = "boond", fields: list[dict[str, Any]] | None = FIELDS) -> str:
    """A connector that is a plugin's server, asking each member for `fields`; its id."""
    from tranibor_api.db.models import Organization, OrgConnector
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.plugin_servers import SERVER_TOKEN_FIELD

    async with session_scope(orgs=ALL_ORGS) as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        server: dict[str, Any] = {"url": "http://boond.test/mcp", "plugin": "boond", "operations": {}}
        if fields is not None:
            server["member_secret_fields"] = fields
        instance = OrgConnector(
            org_id=org_id,
            name=name,
            kind="mcp",
            type="mcp",
            config={"url": "http://boond.test/mcp"},
            secret_refs={SERVER_TOKEN_FIELD: "env:CONNECTOR_MEMBER_SECRETS_TEST_SERVER_TOKEN"},
            plugin_server=server,
        )
        session.add(instance)
        await session.flush()
        return org_id


async def _put(
    client: AsyncClient, value: str = TOKEN, field: str = "user_token", name: str = "boond"
) -> Any:
    return await client.put(f"{ME}/{name}/{field}", params={"org": "northwind"}, json={"value": value})


# ───────────────────────────── the member's own gestures ─────────────────────────────


async def test_a_member_sets_replaces_and_deletes_their_own_secret_and_none_is_ever_returned(
    client: AsyncClient, admin: str, sealed_store: None
) -> None:
    from tranibor_api.db.models import OrgSecret
    from tranibor_api.db.session import ALL_ORGS, session_scope

    await _declare()
    before = (await client.get(ME)).json()
    assert before == {
        "items": [
            {
                "org": "northwind",
                "connector": "boond",
                "plugin": "boond",
                "fields": [
                    {**FIELDS[0], "set": False, "updated_at": None},
                    {
                        "name": "user_key",
                        "title": "Your key",
                        "description": None,
                        "set": False,
                        "updated_at": None,
                    },
                ],
            }
        ]
    }

    put = await _put(client)
    assert put.status_code == 200, put.text
    assert put.json()["set"] is True and put.json()["updated_at"]
    assert TOKEN not in put.text
    listed = await client.get(ME)
    assert TOKEN not in listed.text
    (entry,) = listed.json()["items"]
    assert [f["set"] for f in entry["fields"]] == [True, False], "only the field the member typed is set"

    async with session_scope(orgs=ALL_ORGS) as session:
        (row,) = (
            await session.execute(select(OrgSecret).where(OrgSecret.name.like("user/%/member/boond/%")))
        ).scalars()
        assert TOKEN.encode() not in row.ciphertext, "sealed at rest"
        assert row.name.endswith("/member/boond/user_token") and row.version == 1

    assert (await _put(client, "u-a-second-token")).status_code == 200
    async with session_scope(orgs=ALL_ORGS) as session:
        version = (
            await session.execute(select(OrgSecret.version).where(OrgSecret.name.like("user/%")))
        ).scalar_one()
    assert version == 2, "replaced, not duplicated"

    gone = await client.delete(f"{ME}/boond/user_token", params={"org": "northwind"})
    assert gone.status_code == 204
    assert (await client.get(ME)).json()["items"][0]["fields"][0]["set"] is False
    again = await client.delete(f"{ME}/boond/user_token", params={"org": "northwind"})
    assert again.status_code == 404, "nothing left to delete"


async def test_only_the_fields_a_server_declares_can_be_typed_and_only_for_the_members_organisations(
    client: AsyncClient, admin: str, sealed_store: None
) -> None:
    await _declare()
    await _declare("plain", fields=None)
    await _declare("empty", fields=[])
    assert (await _put(client, field="user_password")).status_code == 404, (
        "a field the server did not declare"
    )
    assert (await _put(client, name="plain")).status_code == 404, "a plugin server that asks for none"
    assert (await _put(client, name="empty")).status_code == 404
    assert (await _put(client, name="nothing")).status_code == 404, "no such connector"
    elsewhere = await client.put(f"{ME}/boond/user_token", params={"org": "umbrella"}, json={"value": TOKEN})
    assert elsewhere.status_code == 404, "an organisation the caller is not in"
    names = [item["connector"] for item in (await client.get(ME)).json()["items"]]
    assert names == ["boond"], "a connector that asks for nothing is not listed"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "u-token\r\nX-Injected: yes",
        "u-token\n",
        " u-token",
        "u-token ",
        "ué-token",
        "u-\x00-token",
        "x" * 4097,
    ],
)
async def test_a_value_that_cannot_travel_in_a_header_is_refused(
    client: AsyncClient, admin: str, sealed_store: None, value: str
) -> None:
    await _declare()
    refused = await _put(client, value)
    assert refused.status_code == 422, refused.text
    assert (await client.get(ME)).json()["items"][0]["fields"][0]["set"] is False, "nothing was sealed"


async def test_typing_a_secret_is_a_persons_own_gesture_not_a_tokens(
    app: Any, client: AsyncClient, admin: str, sealed_store: None
) -> None:
    await _declare()
    async with await token_client(app, client) as machine:
        refused = await _put(machine)
        assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
        deleted = await machine.delete(f"{ME}/boond/user_token", params={"org": "northwind"})
        assert deleted.status_code == 403
        assert (await machine.get(ME)).status_code == 200, "reading what is set is not refused"
    assert (await client.get(ME)).json()["items"][0]["fields"][0]["set"] is False


async def test_typing_a_secret_needs_a_recent_authentication_and_deleting_one_does_not(
    client: AsyncClient, admin: str, sealed_store: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness

    await _declare()
    assert (await _put(client)).status_code == 200
    later = time.time() + 16 * 60
    monkeypatch.setattr(freshness.time, "time", lambda: later)
    stale = await _put(client, "u-swapped-by-whoever-sits-here")
    assert stale.status_code == 401 and stale.json()["errors"][0]["error"] == "step_up_required"
    gone = await client.delete(f"{ME}/boond/user_token", params={"org": "northwind"})
    assert gone.status_code == 204, "deleting reveals nothing: no step-up"


async def test_a_member_has_their_own_secret_and_no_one_elses(
    client: AsyncClient, admin: str, sealed_store: None
) -> None:
    await _declare()
    await add_member(client, CAROL, "contributor")
    assert (await _put(client)).status_code == 200
    await as_user(client, CAROL)
    assert (await client.get(ME)).json()["items"][0]["fields"][0]["set"] is False, "Carol sees her own state"
    assert (await client.delete(f"{ME}/boond/user_token", params={"org": "northwind"})).status_code == 404
    assert (await _put(client, "u-carols-own-token")).status_code == 200
    await as_user(client, ADMIN)
    assert (await client.get(ME)).json()["items"][0]["fields"][0]["set"] is True


# ───────────────────────────── the administrator ─────────────────────────────


async def test_an_administrator_sees_who_has_one_and_removes_it_and_never_reads_it(
    client: AsyncClient, admin: str, sealed_store: None
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import ALL_ORGS, session_scope

    await _declare()
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await _put(client, "u-carols-own-token")).status_code == 200
    assert (await _put(client, "u-carols-key", field="user_key")).status_code == 200

    denied = await client.get(f"{ORG}/connectors/boond/member-secrets")
    assert denied.status_code == 403, "a contributor is not the connectors' administrator"
    assert (await client.delete(f"{ORG}/connectors/boond/member-secrets/x/user_token")).status_code == 403

    await as_user(client, ADMIN)
    seen = await client.get(f"{ORG}/connectors/boond/member-secrets")
    assert seen.status_code == 200, seen.text
    assert "u-carols" not in seen.text
    body = seen.json()
    assert [f["name"] for f in body["fields"]] == ["user_token", "user_key"]
    (carol,) = body["members"]
    assert carol["email"] == CAROL and sorted(f["name"] for f in carol["fields"]) == [
        "user_key",
        "user_token",
    ]

    removed = await client.delete(f"{ORG}/connectors/boond/member-secrets/{carol['user_id']}/user_token")
    assert removed.status_code == 204
    after = (await client.get(f"{ORG}/connectors/boond/member-secrets")).json()["members"]
    assert [f["name"] for f in after[0]["fields"]] == ["user_key"]
    again = await client.delete(f"{ORG}/connectors/boond/member-secrets/{carol['user_id']}/user_token")
    assert again.status_code == 404
    assert (await client.get(f"{ORG}/connectors/nothing/member-secrets")).status_code == 404

    async with session_scope(orgs=ALL_ORGS) as session:
        entries = (
            (await session.execute(select(AuditLog).where(AuditLog.action.like("member_secret.%"))))
            .scalars()
            .all()
        )
    assert sorted(e.action for e in entries) == [
        "member_secret.admin_delete",
        "member_secret.set",
        "member_secret.set",
    ]
    assert all("u-carols" not in json.dumps(e.payload) for e in entries), "the audit names the field only"
    assert {e.payload["field"] for e in entries} == {"user_token", "user_key"}


# ───────────────────────────── what a call carries ─────────────────────────────


async def _call(
    initiated_by: str | None,
    *,
    acting: Any = None,
    name: str = "boond",
    arguments: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any], dict[str, Any]]:
    """One broker call of `boond__search` by a run started by `initiated_by`; the status, the body and the
    audit the call leaves (`member_audit`)."""
    from tranibor_api.db.models import ConnectorOperation, OrgConnector, Project, Run, WorkItem
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.broker import BrokerTool, call, member_audit

    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == name))
        ).scalar_one()
        project = (await session.execute(select(Project))).scalars().first()
        assert project is not None
        item = WorkItem(
            project_id=project.id, tracker_key=f"northwind/x#{time.monotonic_ns()}", title="T", state="ready"
        )
        session.add(item)
        await session.flush()
        run = Run(
            id=f"run-{time.monotonic_ns()}",
            work_item_id=item.id,
            project_id=project.id,
            stage_role="plan",
            transition_id="t-plan",
            status="running",
            agent_slug="a",
            agent_version=1,
            initiated_by=initiated_by,
        )
        session.add(run)
        operation = ConnectorOperation(
            connector_id=connector.id,
            name="search",
            access="read",
            policy="allowed",
            input_schema={"type": "object"},
        )
        tool = BrokerTool(f"{name}__search", connector, operation)
        status, body = await call(session, tool, arguments or {}, run=run, project=project, acting=acting)
        return status, body, member_audit()


@pytest.fixture
async def seeded(client: AsyncClient, project: dict[str, Any], sealed_store: None) -> AsyncIterator[None]:
    await _declare()
    await add_member(client, CAROL, "contributor")
    await as_user(client, ADMIN)
    yield


async def test_a_run_started_by_a_person_sends_that_persons_secrets_for_that_call_only(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    assert (await _put(client)).status_code == 200
    assert (await _put(client, "u-the-key", field="user_key")).status_code == 200

    status, body, audit = await _call(f"person:{ADMIN}")
    assert status == 200, body
    (sent,) = server.calls
    assert sent.headers["authorization"] == "Bearer platform-token", "the platform still authenticates itself"
    assert sent.headers["x-tranibor-member-secret-user-token"] == TOKEN, "underscores are hyphens"
    assert sent.headers["x-tranibor-member-secret-user-key"] == "u-the-key"
    # No former name: no server ever read one, and the former names are leaving (ADR 0226).
    assert former_header("Member-Secret-user-token").lower() not in sent.headers
    assert audit == {"member_secrets": ["user_token", "user_key"]}, (
        "the audit names the fields, never a value"
    )
    assert TOKEN not in json.dumps(audit) and TOKEN not in json.dumps(body)

    # The same run kind, started by the MCP door, is also a person; the next call is a call of its own.
    server.requests.clear()
    assert (await _call(f"mcp:{ADMIN}"))[0] == 200
    assert server.calls[0].headers["x-tranibor-member-secret-user-token"] == TOKEN
    # The call is the exchange of its requests (initialize, then the tool): one client, one person.
    assert all("x-tranibor-member-secret-user-token" in r.headers for r in server.requests)
    server.requests.clear()
    assert (await _call("schedule:nightly"))[0] == 200
    assert not [r for r in server.requests if any("member-secret" in h for h in r.headers)], (
        "the next has none"
    )


async def test_no_person_or_no_link_sends_nothing_and_the_server_decides(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    from tranibor_api.services.identity_exchange import SERVICE, Acting

    assert (await _put(client)).status_code == 200
    for initiated_by in (
        None,
        "schedule:nightly",
        "trigger:hook",
        "tracker:github",
        "machine:ci@northwind.dev",
        f"subscriber:{ADMIN}",  # acts for the person only under a delegation, which nothing here follows
        "person:nobody@elsewhere.dev",  # not a member of the organisation
        f"person:{CAROL}",  # a member who set nothing
    ):
        server.requests.clear()
        status, _, audit = await _call(initiated_by)
        assert status == 200
        (sent,) = server.calls
        assert not [h for h in sent.headers if "member-secret" in h], initiated_by
        assert audit == {}, initiated_by
        assert sent.headers["authorization"] == "Bearer platform-token"
    server.requests.clear()
    assert (await _call(None, acting=Acting(SERVICE)))[0] == 200
    assert not [h for h in server.calls[0].headers if "member-secret" in h]


async def test_a_conversation_calling_as_the_service_still_sends_its_persons_secrets(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    from tranibor_api.services.identity_exchange import SERVICE, USER_EXCHANGE, Acting

    from .kits.user_exchange import _person

    assert (await _put(client)).status_code == 200
    user_id, org_id = await _person()
    status, _, audit = await _call(None, acting=Acting(SERVICE, org_id=org_id, person=user_id))
    assert status == 200
    assert server.calls[0].headers["x-tranibor-member-secret-user-token"] == TOKEN
    assert audit == {"member_secrets": ["user_token"]}

    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import broker

    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (await session.execute(select(OrgConnector))).scalars().first()
        exchanged = Acting(USER_EXCHANGE, user_id=user_id, org_id=org_id)
        assert await broker._person_behind(session, connector, None, exchanged) == user_id, (
            "a user_exchange call"
        )
        assert await broker._person_behind(session, connector, None, Acting(SERVICE)) is None


async def test_the_exchanged_bearer_does_not_drop_the_members_secrets(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    """`user_exchange` swaps the server's own token for the person's; the member's secrets still travel."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.member_secrets import headers_for
    from tranibor_api.services.plugin_servers import connector_client

    from .kits.user_exchange import _person

    assert (await _put(client)).status_code == 200
    user_id, _ = await _person()
    async with session_scope(orgs=ALL_ORGS) as session:
        instance = (await session.execute(select(OrgConnector))).scalars().first()
        assert instance is not None
        headers, sent = await headers_for(session, instance, user_id)
        plugin = await connector_client(session, instance, bearer="exchanged", member_headers=headers)
        await plugin.call_tool("search", {})
    assert sent == ["user_token"]
    (call,) = server.calls
    assert call.headers["authorization"] == "Bearer exchanged"
    assert call.headers["x-tranibor-member-secret-user-token"] == TOKEN


async def _ask_for_the_address(name: str = "boond", asks: bool = True) -> None:
    """The connector's server declares `member_email` (ADR 0339), or stops declaring it."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == name))
        ).scalar_one()
        connector.plugin_server = {**(connector.plugin_server or {}), "member_email": asks}


async def test_a_server_that_asks_for_it_is_sent_the_persons_address_with_their_secret_and_only_then(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    """ADR 0339: the address of the person a call is made for travels next to their secret, to a server that
    declares `member_email`; never to one that does not, never without a secret, never without a person."""
    assert (await _put(client)).status_code == 200

    # A server that does not ask is sent no address, as before ADR 0339.
    status, _, audit = await _call(f"person:{ADMIN}")
    assert status == 200
    assert "x-tranibor-member-email" not in server.calls[0].headers

    await _ask_for_the_address()
    server.requests.clear()
    status, body, audit = await _call(f"person:{ADMIN}")
    assert status == 200, body
    (sent,) = server.calls
    assert sent.headers["x-tranibor-member-email"] == ADMIN
    assert sent.headers["x-tranibor-member-secret-user-token"] == TOKEN
    assert audit == {"member_secrets": ["user_token"]}, "the address is not a field the audit names"
    assert former_header("Member-Email").lower() not in sent.headers

    # A member who typed nothing, and a call nobody stands behind, carry no address.
    for initiated_by in (f"person:{CAROL}", "schedule:nightly", None):
        server.requests.clear()
        assert (await _call(initiated_by))[0] == 200
        assert "x-tranibor-member-email" not in server.calls[0].headers, initiated_by


async def test_a_secret_a_server_echoes_is_masked_before_the_model_reads_the_result(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    assert (await _put(client)).status_code == 200
    server.echo = True
    status, body, audit = await _call(f"person:{ADMIN}")
    (sent,) = server.calls
    assert sent.headers["x-tranibor-member-secret-user-token"] == TOKEN
    assert TOKEN not in json.dumps(body), (
        "redaction masks what the server echoed: the value was registered when opened"
    )
    assert "[REDACTED]" in json.dumps(body) and status == 200
    assert TOKEN not in json.dumps(audit)


async def test_an_error_that_quotes_a_secret_is_masked(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    from tranibor_adapters.mcp import McpError
    from tranibor_core.redaction import forget_secrets, redact

    assert (await _put(client)).status_code == 200
    forget_secrets()
    assert (await _call(f"person:{ADMIN}"))[0] == 200
    quoted = str(McpError(f"the account refused {TOKEN} for this call"))
    assert TOKEN not in redact(quoted), "the value was registered with the redactor when it was opened"


async def test_a_connector_that_is_not_a_plugin_server_never_receives_a_member_secret(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.member_secrets import declared, headers_for

    from .kits.user_exchange import _person

    assert (await _put(client)).status_code == 200
    user_id, _ = await _person()
    async with session_scope(orgs=ALL_ORGS) as session:
        instance = (await session.execute(select(OrgConnector))).scalars().first()
        assert instance is not None
        instance.plugin_server = None
        assert declared(instance) == []
        assert await headers_for(session, instance, user_id) == ({}, [])
        session.expunge(instance)


async def test_a_secret_deleted_by_the_member_is_no_longer_sent(
    client: AsyncClient, seeded: None, server: Server
) -> None:
    assert (await _put(client)).status_code == 200
    assert (await client.delete(f"{ME}/boond/user_token", params={"org": "northwind"})).status_code == 204
    assert (await _call(f"person:{ADMIN}"))[0] == 200
    assert not [h for h in server.calls[0].headers if "member-secret" in h]


async def test_the_declaration_keeps_the_members_fields_and_the_console_view_carries_them(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.services.plugin_servers import declare

    doc = {
        "name": "boond",
        "image": "ghcr.io/x/boond@sha256:" + "0" * 64,
        "port": 8080,
        "operations": [{"name": "search", "access": "read"}],
        "secret_fields": ["client_key"],
        "member_secret_fields": FIELDS,
    }
    declared_doc = declare("boond", "0.1.0", doc, "org-id", get_settings(), None)
    assert declared_doc["member_secret_fields"] == FIELDS
    assert declared_doc["member_email"] is False, "no address is sent unless the server asks (ADR 0339)"
    assert declare("boond", "0.1.0", {**doc, "member_email": True}, "o", get_settings(), None)["member_email"]
    assert declared_doc["secret_fields"] == ["client_key"], "the organisation's secrets stay its own"
    assert (
        declare("boond", "0.1.0", {**doc, "member_secret_fields": None}, "o", get_settings(), None)[
            "member_secret_fields"
        ]
        == []
    )

    await _declare()
    listed = (await client.get(f"{ORG}/connectors")).json()
    (boond,) = [c for c in listed["items"] if c["name"] == "boond"]
    assert [f["name"] for f in boond["server"]["member_secret_fields"]] == ["user_token", "user_key"]
    assert boond["server"]["member_secret_fields"][0]["description"] == "Settings > API"


async def test_the_event_of_a_runs_tool_call_names_the_fields_sent_and_never_a_value(
    client: AsyncClient, project: dict[str, Any], sealed_store: None, server: Server, supplier: Any
) -> None:
    """Through the run's own door (`/internal/runs/{id}/tools/...`), for a run the administrator started."""
    from tranibor_api.db.models import Event, OrgConnector, Run
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.plugin_servers import SERVER_TOKEN_FIELD
    from tranibor_contracts.enums import EventType

    from .test_broker import _prepare

    base, headers = await _prepare(client, project, ["*"])
    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (await session.execute(select(OrgConnector))).scalar_one()
        connector.plugin_server = {
            "url": "http://boond.test/mcp",
            "plugin": "boond",
            "operations": {"stock": {"name": "stock", "access": "read"}},
            "member_secret_fields": FIELDS,
        }
        connector.secret_refs = {SERVER_TOKEN_FIELD: "env:CONNECTOR_MEMBER_SECRETS_TEST_SERVER_TOKEN"}
        (run,) = (await session.execute(select(Run))).scalars().all()
        run.initiated_by = f"person:{ADMIN}"
    assert (await _put(client, name="fournisseur")).status_code == 200

    called = await client.post(f"{base}/fournisseur__stock", headers=headers, json={})
    assert called.status_code == 200, called.text
    (sent,) = server.calls
    assert sent.headers["x-tranibor-member-secret-user-token"] == TOKEN
    async with session_scope(orgs=ALL_ORGS) as session:
        events = (
            (await session.execute(select(Event).where(Event.type == EventType.TOOL_CALLED.value)))
            .scalars()
            .all()
        )
    (event,) = events
    assert event.payload["member_secrets"] == ["user_token"]
    assert TOKEN not in json.dumps(event.payload) and TOKEN not in called.text
