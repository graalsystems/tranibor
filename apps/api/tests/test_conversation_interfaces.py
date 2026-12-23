# SPDX-License-Identifier: Apache-2.0
"""A server's own interface in a discussion of Ask, from the call to the frame (MCP Apps, ADR 0353).

Each test names the link it holds and fails without it: nothing is kept until an administrator turns the
connector's interfaces on; the call's answer names the interface and the model is told it is shown; only the
owner of the discussion opens it, from their browser session; the server's page is read as the person and
served under a policy that names the approved domains alone; its calls reach its own server only, a read as
the person, a write as a proposal the person decides.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select

from .kits.artifact_pages import CONSOLE, CONTENT, another_browser, content_host, page_store  # noqa: F401
from .kits.ask_sources import ASK_CONNECTORS, ORG, SUPPLIER, _ask_turn, _open_to_ask, _sent_tools, _told
from .kits.assistant_rights import ME
from .kits.discussion_offers import ADMIN, MEMBER, _house, as_user, plugins  # noqa: F401
from .kits.user_exchange import (  # noqa: F401
    AUDIENCE,
    SUBJECT,
    _calls,
    _declare,
    _sign_in_sealed,
    idp,
    source,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

URI = "ui://supplier/order.html"
PAGE = "<!doctype html><title>Order</title><p>OKAPIHERON</p><script>parent.postMessage({}, '*')</script>"
READ = f"{SUPPLIER}__suivi_commande"
ORDER = {"numero": "42"}
CDN = "https://cdn.supplier.example"
OTHER = "https://tracker.example"

pytestmark = pytest.mark.usefixtures("content_host", "page_store", "plugins", "idp")


@pytest.fixture(autouse=True)
def limits() -> Iterator[None]:
    from tranibor_api.services import conversation_interfaces as service

    for limiter in (service.ASKED, service.OPENED, service.CALLED):
        limiter._windows.clear()
    yield


def _announces(source: Any) -> None:
    """The supplier shows an order in a card, keeps one tool for that card and one for the model."""
    by_name = {tool["name"]: tool for tool in source.tools}
    by_name["suivi_commande"].update(title="Order status", _meta={"ui": {"resourceUri": URI}})
    by_name["stock"]["_meta"] = {"ui": {"visibility": ["app"]}}
    source.tools.append(
        {
            "name": "for_the_model",
            "inputSchema": {"type": "object"},
            "annotations": {"readOnlyHint": True},
            "_meta": {"ui": {"visibility": ["model"]}},
        }
    )
    csp = {"resourceDomains": [CDN, OTHER], "connectDomains": [CDN]}
    source.contents[URI] = [
        {"uri": URI, "mimeType": "text/html;profile=mcp-app", "text": PAGE, "_meta": {"ui": {"csp": csp}}}
    ]
    source.structured["suivi_commande"] = {"state": "shipped"}


async def _ready(client: AsyncClient, source: Any, *, on: bool = True, domains: tuple[str, ...] = ()) -> None:
    _announces(source)
    await _house(client)
    await _declare(client)
    for operation in ("stock", "commander_poste", "for_the_model"):
        url = f"{ORG}/connectors/{SUPPLIER}/operations/{operation}"
        assert (await client.patch(url, json={"policy": "allowed"})).status_code == 200
    if on:
        await _turned(client, on=True, domains=domains)
    await _open_to_ask(client)
    await _sign_in_sealed()


async def _turned(client: AsyncClient, *, on: bool, domains: tuple[str, ...] = ()) -> None:
    read = (await client.get(f"{ORG}/connectors/{SUPPLIER}")).json()
    config = {**read["config"], "interfaces": on, "interface_domains": list(domains)}
    changed = await client.patch(f"{ORG}/connectors/{SUPPLIER}", json={"config": config})
    assert changed.status_code == 200, changed.text


async def _shown(client: AsyncClient, conversation: str) -> list[dict[str, Any]]:
    read = await client.get(f"{ME}/conversations/{conversation}")
    assert read.status_code == 200, read.text
    return [i for m in read.json()["messages"] for i in m.get("interfaces") or []]


async def _asked(client: AsyncClient, upstream: Upstream, source: Any, **ready: Any) -> tuple[str, str]:
    """A discussion whose answer has the order's card; `(conversation, interface)`."""
    await _ready(client, source, **ready)
    conversation, _ = await _ask_turn(client, upstream, (READ, ORDER))
    (interface,) = await _shown(client, conversation)
    source.received.clear()
    source.calls.clear()
    return conversation, interface["id"]


def _url(conversation: str, interface: str, what: str = "open") -> str:
    return f"{ME}/conversations/{conversation}/interfaces/{interface}/{what}"


async def _open(client: AsyncClient, conversation: str, interface: str) -> Response:
    return await client.post(_url(conversation, interface), headers={"Origin": CONSOLE})


async def _call(client: AsyncClient, where: tuple[str, str], name: str, arguments: Any = None) -> Response:
    return await client.post(_url(*where, "calls"), json={"name": name, "arguments": arguments or {}})


async def _framed(client: AsyncClient, url: str, part: str = "p", **headers: str) -> Response:
    """The page (`p`) or its shell (`s`), as the browser that asked for the address frames it."""
    token = urlsplit(url).path.rsplit("/", 1)[-1]
    sent = {"Host": CONTENT, "Sec-Fetch-Dest": "iframe", **headers}
    async with another_browser(client) as nobody:
        return await nobody.get(f"/{part}/{token}", headers=sent)


# ───────────────────────── the call, and what the answer says ─────────────────────────


async def test_an_answer_names_the_interface_of_its_call_and_the_model_is_told(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    await _ready(client, source)
    conversation, _ = await _ask_turn(client, upstream, (READ, ORDER))
    (shown,) = await _shown(client, conversation)
    assert {k: v for k, v in shown.items() if k != "id"} == {
        "connector": SUPPLIER,
        "connector_title": shown["connector_title"],
        "operation": "suivi_commande",
        "title": "Order status",
    }
    assert "interactive card" in _told(upstream)[0]
    (initialized,) = {
        json.dumps(b["params"]["capabilities"]) for m, _, b in source.received if m == "initialize"
    }
    assert "io.modelcontextprotocol/ui" in initialized


async def test_nothing_is_kept_until_an_administrator_turns_it_on(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    from tranibor_api.db.models import ConversationInterface
    from tranibor_api.db.session import session_scope

    await _ready(client, source, on=False)
    conversation, _ = await _ask_turn(client, upstream, (READ, ORDER))
    assert await _shown(client, conversation) == []
    assert "interactive card" not in _told(upstream)[0]
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(ConversationInterface))).scalars().all() == []


async def test_a_result_too_large_to_keep_shows_no_interface(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    await _ready(client, source)
    source.answers["suivi_commande"] = "x" * (257 * 1024)
    conversation, _ = await _ask_turn(client, upstream, (READ, ORDER))
    assert await _shown(client, conversation) == []


async def test_a_tool_the_server_keeps_for_its_interface_is_not_the_models(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    await _ready(client, source)
    await _ask_turn(client, upstream, (READ, ORDER))
    offered = _sent_tools(upstream)
    assert {READ, f"{SUPPLIER}__for_the_model"} <= offered
    assert f"{SUPPLIER}__stock" not in offered


# ───────────────────────── opening it ─────────────────────────


async def test_its_page_is_read_as_the_person_and_served_with_the_approved_domains_alone(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    from tranibor_adapters.token_exchange import claims_of

    conversation, interface = await _asked(client, upstream, source, domains=(CDN,))
    opened = await _open(client, conversation, interface)
    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert body["tool"]["name"] == "suivi_commande" and body["tool"]["title"] == "Order status"
    assert body["arguments"] == ORDER and body["result"]["structuredContent"] == {"state": "shipped"}
    assert (body["missing_domains"], body["open_domains"], body["border"]) == ([OTHER], [CDN], True)
    (headers,) = [headers for method, headers, _ in source.received if method == "resources/read"]
    claims = claims_of(headers["authorization"].removeprefix("Bearer "))
    assert claims["sub"] == SUBJECT and claims["aud"] == AUDIENCE, "never the connector's own identity"

    shell = await _framed(client, body["url"], "s")
    assert shell.status_code == 200 and f'data-console="{CONSOLE}"' in shell.text
    assert "OKAPIHERON" not in shell.text and 'sandbox="allow-scripts allow-forms"' in shell.text
    page = await _framed(client, body["url"])
    assert page.status_code == 200 and page.text == PAGE, "the server's page as it wrote it"
    policy = page.headers["content-security-policy"].split("; ")
    assert "sandbox allow-scripts allow-forms" in policy, "an opaque origin: never `allow-same-origin`"
    assert f"script-src 'unsafe-inline' {CDN}" in policy and f"connect-src {CDN}" in policy
    assert "frame-src 'none'" in policy and "form-action 'none'" in policy
    assert OTHER not in page.headers["content-security-policy"]


async def test_a_domain_withdrawn_or_interfaces_turned_off_close_an_address_already_given(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    conversation, interface = await _asked(client, upstream, source, domains=(CDN,))
    url = (await _open(client, conversation, interface)).json()["url"]
    await _turned(client, on=True)
    page = await _framed(client, url)
    assert page.status_code == 200 and CDN not in page.headers["content-security-policy"]
    await _turned(client, on=False)
    assert (await _framed(client, url)).status_code == 404
    refused = await _open(client, conversation, interface)
    assert (refused.status_code, refused.json()["code"]) == (403, "interfaces_off")


async def test_only_its_owner_opens_it_and_only_from_a_browser(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    conversation, interface = await _asked(client, upstream, source)
    other, _ = await _ask_turn(client, upstream)
    assert (await _open(client, other, interface)).status_code == 404, "another discussion's"

    minted = await client.post("/api/v1/me/tokens", json={"name": "t", "scopes": ["*"]})
    assert minted.status_code == 201, minted.text
    async with another_browser(client) as script:
        script.headers["Authorization"] = f"Bearer {minted.json()['token']}"
        for refused in (
            await script.post(_url(conversation, interface)),
            await _call(script, (conversation, interface), "stock"),
        ):
            assert (refused.status_code, refused.json()["code"]) == (403, "no_browser_session"), refused.text

    url = (await _open(client, conversation, interface)).json()["url"]
    assert (await client.post("/api/v1/auth/logout")).status_code in {200, 204}
    assert (await _framed(client, url)).status_code == 404, "the session it was given to is over"

    await as_user(client, MEMBER)
    assert (await _open(client, conversation, interface)).status_code == 404
    assert (await _call(client, (conversation, interface), "stock")).status_code == 404
    assert _calls(source) == []


@pytest.mark.parametrize(
    "contents",
    [
        [],
        [{"uri": URI, "mimeType": "text/html", "text": PAGE}],
        [{"uri": "ui://supplier/other.html", "mimeType": "text/html;profile=mcp-app", "text": PAGE}],
        [{"uri": URI, "mimeType": "text/html;profile=mcp-app", "blob": "not base64!"}],
        [{"uri": URI, "mimeType": "text/html;profile=mcp-app", "text": ""}],
    ],
)
async def test_a_resource_that_is_not_an_interface_is_not_shown(
    client: AsyncClient, org: str, upstream: Upstream, source: Any, contents: list[dict[str, Any]]
) -> None:
    conversation, interface = await _asked(client, upstream, source)
    source.contents[URI] = contents
    refused = await _open(client, conversation, interface)
    assert (refused.status_code, refused.json()["code"]) == (502, "interface_unreadable"), refused.text


async def test_openings_are_bounded_per_browser_session(
    client: AsyncClient, org: str, upstream: Upstream, source: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.rate_limit import RateLimiter
    from tranibor_api.services import conversation_interfaces as service

    monkeypatch.setattr(service, "ASKED", RateLimiter(1))
    monkeypatch.setattr(service, "CALLED", RateLimiter(1))
    where = await _asked(client, upstream, source)
    assert (await _open(client, *where)).status_code == 200
    assert (await _call(client, where, "stock")).status_code == 200
    for refused in (await _open(client, *where), await _call(client, where, "stock")):
        assert (refused.status_code, refused.json()["code"]) == (429, "too_many")
        assert int(refused.headers["retry-after"]) >= 1


# ───────────────────────── its calls ─────────────────────────


async def test_it_reads_its_own_server_as_the_person(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    from tranibor_adapters.token_exchange import claims_of

    where = await _asked(client, upstream, source)
    source.structured["stock"] = {"left": 3}
    read = await _call(client, where, "stock")
    assert read.status_code == 200, read.text
    assert read.json()["action"] is None and read.json()["result"]["structuredContent"] == {"left": 3}
    (headers,) = _calls(source)
    assert claims_of(headers["authorization"].removeprefix("Bearer "))["sub"] == SUBJECT
    assert len(await _shown(client, where[0])) == 1, "a call of the card opens no other card"


async def test_a_write_reaches_nothing_until_the_person_confirms_it(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    where = await _asked(client, upstream, source)
    asked = await _call(client, where, "commander_poste", {"modele": "x14"})
    assert asked.status_code == 200, asked.text
    action = asked.json()["action"]
    assert asked.json()["result"] is None and action["status"] == "proposed"
    assert action["arguments"] == {"modele": "x14"} and action["target"]["interface"] == where[1]
    assert _calls(source) == [], "a page the server wrote writes nothing by itself"

    confirmed = await client.post(f"{ME}/conversations/{where[0]}/actions/{action['id']}/confirm")
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "executed", confirmed.text
    assert source.calls == [("commander_poste", {"modele": "x14"})]
    again = await _call(client, where, "commander_poste", {"modele": "x14"})
    assert again.json()["action"]["id"] != action["id"], "a second click is another proposal"


async def test_it_calls_no_tool_that_is_not_its_own(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    where = await _asked(client, upstream, source)
    for name in ("for_the_model", "unknown", f"{SUPPLIER}__stock", "launch_workflow"):
        refused = await _call(client, where, name)
        assert (refused.status_code, refused.json()["code"]) == (403, "not_its_tool"), name
    wrong = await _call(client, where, "suivi_commande", {"numero": 42})
    assert wrong.status_code == 200 and wrong.json()["result"]["isError"] is True
    assert (await client.delete(f"{ASK_CONNECTORS}/{SUPPLIER}")).status_code in {200, 204}
    closed = await _call(client, where, "stock")
    assert (closed.status_code, closed.json()["code"]) == (403, "not_its_tool"), "closed to Ask since"
    assert _calls(source) == []


async def test_a_read_only_discussion_files_no_write(
    client: AsyncClient, org: str, upstream: Upstream, source: Any
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    where = await _asked(client, upstream, source)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, where[0])
        assert record is not None
        record.origin = {"project_id": None, "writes": False}
    refused = await _call(client, where, "commander_poste", {"modele": "x14"})
    assert refused.status_code == 403 and refused.json()["code"] in {"read_only", "not_its_tool"}
    assert _calls(source) == []
