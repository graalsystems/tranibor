# SPDX-License-Identifier: Apache-2.0
"""A connector opens to Ask only once its server refuses a request without a person (S63-131, ADR 0286).

ADR 0282 offers Ask every operation of an opened connector because the service that exposes the server applies
the person's rights. Each test names the link it holds and fails without it:

- the refusal: a server that lists its tools with no credential, or to a forged token, is refused (422, with
  why), audited (committed before the error), and stays closed; a server that cannot be asked is a 502;
- the open door: a strict server opens; a JSON-RPC error is a refusal; an empty listing passes, with a note;
- the probe's own conduct: it sends no real credential and no `tools/call`, and only when the connector goes
  from closed to open;
- the audited override: an administrator who says why opens a server that lists publicly.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider, minted_by_a_fake_provider

from .agent_scopes_kit import as_user
from .kits.ask_sources import ASK_CONNECTORS, _open_to_ask
from .kits.discussion_offers import ADMIN, _house, plugins  # noqa: F401
from .kits.user_exchange import idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_ask_sources import _exchange_connector

CONNECTOR = "fournisseur"
PUT = f"{ASK_CONNECTORS}/{CONNECTOR}"


async def _closed(client: AsyncClient) -> None:
    await _house(client)
    await as_user(client, ADMIN)
    await _exchange_connector(CONNECTOR, ("read_it",), offered=False)


async def _offered(client: AsyncClient) -> bool:
    listed = {i["name"]: i for i in (await client.get(ASK_CONNECTORS)).json()["items"]}
    return bool(listed[CONNECTOR]["offered"])


async def _audit(prefix: str = "ask.connector.") -> list[tuple[str, dict[str, Any]]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(
                select(AuditLog).where(AuditLog.action.like(f"{prefix}%")).order_by(AuditLog.ts)
            )
        ).scalars()
        return [(r.action, dict(r.payload)) for r in rows]


# ───────────────────────────── the refusal ─────────────────────────────


async def test_a_server_that_lists_its_tools_without_a_credential_is_refused_audited_and_stays_closed(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    await _closed(client)
    source.accepts = None  # an open door: no credential asked

    refused = await client.put(PUT)

    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "identity_not_enforced"
    assert refused.json()["reason"] == "unauthenticated_listing"
    assert await _offered(client) is False
    (entry,) = await _audit()
    # Committed although the request answered an error: the audit is the administrator's trail.
    assert entry[0] == "ask.connector.offer_refused" and entry[1]["reason"] == "unauthenticated_listing"
    assert entry[1]["probe"]["attempts"][0] == {"sent": "no_credential", "status": 200}


async def test_a_server_that_takes_a_forged_token_is_refused(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    await _closed(client)
    source.accepts = bool  # asks for a token, reads it, checks nothing

    refused = await client.put(PUT)

    assert refused.status_code == 422, refused.text
    assert refused.json()["reason"] == "forged_token_accepted"
    assert await _offered(client) is False
    assert [a for a, _ in await _audit()] == ["ask.connector.offer_refused"]


async def test_a_server_that_cannot_be_asked_is_a_502_and_nothing_is_opened(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.services import mcp_probe

    await _closed(client)
    mcp_probe.set_probe_transport(httpx.MockTransport(lambda request: httpx.Response(503, text="down")))
    try:
        unavailable = await client.put(PUT)
        assert unavailable.status_code == 502, unavailable.text
        assert unavailable.json()["code"] == "probe_failed"
        assert await _offered(client) is False
        # Not even the override skips it: it answers a verdict, not the absence of one.
        still = await client.put(PUT, json={"accept_open_listing": True, "reason": "checks on call"})
        assert still.status_code == 502, still.text
    finally:
        mcp_probe.set_probe_transport(None)
    assert await _offered(client) is False
    assert await _audit() == []


# ───────────────────────────── the open door ─────────────────────────────


async def test_a_strict_server_opens_and_the_probe_sends_no_credential_of_a_person_and_no_call(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    await _closed(client)
    source.received.clear()

    await _open_to_ask(client, CONNECTOR)

    methods = [method for method, _, _ in source.received]
    assert "initialize" in methods and set(methods) <= {
        "initialize",
        "notifications/initialized",
        "tools/list",
    }, methods
    assert source.calls == []
    bearers = [h.get("authorization") for _, h, _ in source.received]
    assert None in bearers, "one attempt carries no Authorization header at all"
    for header in bearers:
        if header is None:
            continue
        token = header.removeprefix("Bearer ")
        assert token != "supplier-key", "the connector's own key never goes to a probe"
        assert not minted_by_a_fake_provider(token), "a token the provider issued is never sent"
        claims = json.loads(_b64(token.split(".")[1]))
        assert claims["aud"] == "fournisseur-mcp" and claims["sub"] == "tranibor-identity-probe"
    (entry,) = await _audit()
    assert entry[0] == "ask.connector.offered" and entry[1]["probe"]["enforced"] is True
    assert [a["sent"] for a in entry[1]["probe"]["attempts"]] == [
        "no_credential",
        "forged_rs256",
        "forged_alg_none",
    ]
    assert "token" not in json.dumps(entry[1]).lower().replace("forged", "")

    received = len(source.received)
    await _open_to_ask(client, CONNECTOR)  # already open: not asked again
    assert len(source.received) == received


def _b64(part: str) -> bytes:
    import base64

    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


async def test_a_json_rpc_error_counts_as_a_refusal(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.services import mcp_probe

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "id": body["id"], "error": {"code": -32001, "message": "no identity"}},
        )

    await _closed(client)
    mcp_probe.set_probe_transport(httpx.MockTransport(answer))
    try:
        await _open_to_ask(client, CONNECTOR)
    finally:
        mcp_probe.set_probe_transport(None)
    (entry,) = await _audit()
    assert {a["status"] for a in entry[1]["probe"]["attempts"]} == {-32001}


async def test_an_empty_listing_proves_nothing_and_passes_with_a_note(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    await _closed(client)
    source.accepts = None
    source.tools = []

    await _open_to_ask(client, CONNECTOR)

    (entry,) = await _audit()
    assert entry[1]["probe"]["note"]


# ───────────────────────────── the override ─────────────────────────────


async def test_an_administrator_who_says_why_opens_a_server_that_lists_publicly_and_it_is_audited(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    await _closed(client)
    source.accepts = None

    opened = await client.put(
        PUT,
        json={"accept_open_listing": True, "reason": "  It lists publicly and checks rights on each call.  "},
    )

    assert opened.status_code == 200, opened.text
    assert opened.json()["offered"] is True
    (entry,) = await _audit()
    assert entry[0] == "ask.connector.offered"
    assert entry[1]["override"] == "accept_open_listing"
    assert entry[1]["reason"] == "It lists publicly and checks rights on each call."
    assert entry[1]["probe"]["reason"] == "unauthenticated_listing"


async def test_the_override_without_a_reason_is_refused(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: FakeIdentityProvider
) -> None:
    await _closed(client)
    source.accepts = None

    for body in ({"accept_open_listing": True}, {"accept_open_listing": True, "reason": "   "}):
        refused = await client.put(PUT, json=body)
        assert refused.status_code == 422, refused.text
    assert await _offered(client) is False
    assert await _audit() == []
