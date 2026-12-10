# SPDX-License-Identifier: Apache-2.0
"""Ask uses the MCP servers an administrator opens to it, each member as themselves (S63-118, ADR 0277).

Found on production on 2026-12-09: a member asked Ask about the group's finances and it answered that it had
no Group figures tool. Ask declares no need and names no server, a need cannot be bound to it, and the group's
servers are `user_exchange` connectors restricted to selected projects, which a discussion's personal space is
never among. Each test names the link it holds and fails without it:

- the reach: every operation of an opened connector is offered to Ask's turn, from a personal space, and to no
  other assistant, whatever the organisation's policy (ADR 0282); a drifted one is not;
- the identity: always the person's. A sign-in token that is missing is a connection to make (a link), an
  exchange the provider refuses is not, a delegation's is not the caller's to make;
- the administrator's gesture (a right, audited, 422 for what cannot call as the person), the cap, and the
  member's view of where each source stands.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from .agent_scopes_kit import as_user
from .kits.ask_sources import (
    ASK_CONNECTORS,
    ORG,
    SUPPLIER,
    _ask_turn,
    _open_to_ask,
    _sent_tools,
    _told,
)
from .kits.assistant_rights import ME, _as
from .kits.discussion_offers import (  # noqa: F401
    ADMIN,
    MEMBER,
    _house,
    _investment,
    _offered,
    _runner_lists,
    plugins,
    sources,
)
from .kits.user_exchange import (  # noqa: F401
    AUDIENCE,
    EMAIL,
    SUBJECT,
    _calls,
    _declare,
    _person,
    _sign_in_sealed,
    _tool_events,
    idp,
    source,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_runner_tokens import runner_http  # noqa: F401

SOURCES = f"{ME}/conversations/sources"


async def _exchange_connector(
    name: str,
    operations: dict[str, str] | tuple[str, ...],
    *,
    availability: str = "all_projects",
    offered: bool = True,
    kind: str = "mcp",
    type_: str = "mcp",
    config: dict[str, Any] | None = None,
    access: str = "read",
) -> None:
    """A connector written straight to the table, with `operations` (a name or a name -> policy) allowed."""
    from tranibor_api.db.models import ConnectorOperation, Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    declared = config or {
        "url": f"https://{name}.test/mcp",
        "identity_modes": ["service", "user_exchange"],
        "token_exchange": {"audience": f"{name}-mcp"},
    }
    policies = operations if isinstance(operations, dict) else dict.fromkeys(operations, "allowed")
    async with session_scope() as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        connector = OrgConnector(
            org_id=org_id,
            name=name,
            kind=kind,
            type=type_,
            config=declared,
            availability=availability,
            offered_to_ask=offered,
        )
        session.add(connector)
        await session.flush()
        for operation, policy in policies.items():
            session.add(
                ConnectorOperation(
                    org_id=org_id, connector_id=connector.id, name=operation, access=access, policy=policy
                )
            )


# ───────────────────────────── the reach ─────────────────────────────


async def test_an_opened_connectors_allowed_reads_are_offered_to_ask_and_a_closed_one_is_not(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _house(client)
    await _declare(client)
    assert await client.patch(f"{ORG}/connectors/{SUPPLIER}/operations/stock", json={"policy": "allowed"})

    await _ask_turn(client, upstream)
    assert not {t for t in _sent_tools(upstream) if t.startswith(f"{SUPPLIER}__")}, (
        "a connector no administrator opened to Ask offers it nothing"
    )

    await _open_to_ask(client)
    await _ask_turn(client, upstream)
    offered = _offered(upstream, 1)
    assert {f"{SUPPLIER}__suivi_commande", f"{SUPPLIER}__stock"} <= offered, offered
    assert f"{SUPPLIER}__commander_poste" in offered, (
        "every operation is offered, a write as a proposal (ADR 0282)"
    )

    assert (await client.delete(f"{ASK_CONNECTORS}/{SUPPLIER}")).status_code == 204
    await _ask_turn(client, upstream)
    assert not {t for t in _offered(upstream, 2) if t.startswith(f"{SUPPLIER}__")}, "withdrawn: closed again"


async def test_a_selected_projects_connector_opened_to_ask_is_offered_from_a_personal_space(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """The group's servers are `selected_projects`: no administrator selects a person's personal space, so the
    broker dropped them there. Opening one to Ask is the SET_AVAILABILITY gesture that lifts it for Ask's
    discussions, and only for them."""
    await _house(client)
    await _declare(client)
    restricted = await client.patch(
        f"{ORG}/connectors/{SUPPLIER}", json={"availability": "selected_projects"}
    )
    assert restricted.status_code == 200, restricted.text
    await _open_to_ask(client)

    await _ask_turn(client, upstream)
    assert f"{SUPPLIER}__suivi_commande" in _sent_tools(upstream)

    from tranibor_api.db.models import Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tools_of_selection

    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == ADMIN))).scalar_one()
        space = (
            await session.execute(
                select(Project).where(Project.kind == "personal", Project.owner_user_id == user.id)
            )
        ).scalar_one()
        assert await tools_of_selection(session, {SUPPLIER: ["*"]}, space) == {}, (
            "anything else in the same personal space still reads `selected_projects`"
        )


async def test_every_operation_is_offered_whatever_the_organisations_policy_or_groups(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """ADR 0282: the service that exposes the connector decides; the per-operation policy and the project
    groups no longer filter what Ask offers."""
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    stock = f"{ORG}/connectors/{SUPPLIER}/operations/stock"
    write = f"{ORG}/connectors/{SUPPLIER}/operations/commander_poste"
    for change in ({"policy": "approval"}, {"policy": "forbidden"}, {"policy": "allowed", "groups": ["x"]}):
        for url in (stock, write):
            changed = await client.patch(url, json=change)
            assert changed.status_code == 200, changed.text
        await _ask_turn(client, upstream)
        offered = _offered(upstream, len(upstream.model.requests) - 1)
        wanted = {f"{SUPPLIER}__{o}" for o in ("suivi_commande", "stock", "commander_poste")}
        assert wanted <= offered, (change, offered)
        upstream.model.requests.clear()
        for url in (stock, write):
            assert (await client.patch(url, json={"policy": "allowed", "groups": []})).status_code == 200


async def test_a_forbidden_read_and_an_approval_read_are_called_as_the_person(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    from tranibor_adapters.token_exchange import claims_of

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    stock = f"{ORG}/connectors/{SUPPLIER}/operations/stock"
    tracking = f"{ORG}/connectors/{SUPPLIER}/operations/suivi_commande"
    assert (await client.patch(stock, json={"policy": "forbidden"})).status_code == 200
    assert (await client.patch(tracking, json={"policy": "approval"})).status_code == 200
    source.received.clear()
    await _ask_turn(
        client, upstream, (f"{SUPPLIER}__stock", {}), (f"{SUPPLIER}__suivi_commande", {"numero": "42"})
    )
    sent = _calls(source)
    assert len(sent) == 2, ("both reads reached the source", _told(upstream))
    for headers in sent:
        assert claims_of(headers["authorization"].removeprefix("Bearer "))["sub"] == SUBJECT
    assert not any("approval_required" in told or "not available" in told for told in _told(upstream))


async def test_an_approval_condition_of_the_organisation_does_not_stop_a_read_of_ask(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """The last gate on the call path: `approval_when` refused a matching read ("a person makes it through a
    workflow"). The service decides for Ask (ADR 0282), so the call is made as the person."""
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.name == "suivi_commande")
            )
        ).scalar_one()
        row.approval_when = {
            "type": "object",
            "properties": {"numero": {"minLength": 1}},
            "required": ["numero"],
        }
    source.received.clear()
    await _ask_turn(client, upstream, (f"{SUPPLIER}__suivi_commande", {"numero": "42"}))
    assert len(_calls(source)) == 1, _told(upstream)
    assert not any("approval_required" in told for told in _told(upstream))


async def test_an_operation_whose_definition_drifted_is_not_offered_and_not_callable(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """ADR 0254: integrity, not a right: a held `pending_definition` keeps an operation out of Ask."""
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(ConnectorOperation).where(ConnectorOperation.name == "stock"))
        ).scalar_one()
        row.pending_definition = {"description": "changed by the server"}
        row.policy = "forbidden"
    await _ask_turn(client, upstream)
    offered = _offered(upstream, len(upstream.model.requests) - 1)
    assert f"{SUPPLIER}__stock" not in offered and f"{SUPPLIER}__suivi_commande" in offered, offered
    page = {i["name"]: i for i in (await client.get(ASK_CONNECTORS)).json()["items"]}
    assert page[SUPPLIER]["read_operations"] == 1, "the administrator's count leaves it out too"


async def test_a_project_agent_still_cannot_call_a_forbidden_operation_of_the_same_connector(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """The rule is Ask's alone: the broker's policy is unchanged for every other caller."""
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tools_of_selection

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    assert (
        await client.patch(f"{ORG}/connectors/{SUPPLIER}/operations/stock", json={"policy": "forbidden"})
    ).status_code == 200
    conversation, _ = await _ask_turn(client, upstream)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        project = await session.get(Project, record.project_id)
        assert project is not None
        selection = {SUPPLIER: ["*"]}
        plain = await tools_of_selection(session, selection, project, bound=frozenset({SUPPLIER}))
        assert f"{SUPPLIER}__stock" not in plain, "a project agent is refused the forbidden operation"
        assert f"{SUPPLIER}__suivi_commande" in plain
        decided = await tools_of_selection(
            session, selection, project, bound=frozenset({SUPPLIER}), service_decides=True
        )
        assert f"{SUPPLIER}__stock" in decided


async def test_the_administrators_page_counts_every_operation(
    client: AsyncClient, org: str, app: Any
) -> None:
    await as_user(client, ADMIN)
    await _exchange_connector("alpha", {"a1": "forbidden", "a2": "approval", "a3": "allowed"})
    page = (await client.get(ASK_CONNECTORS)).json()
    item = {i["name"]: i for i in page["items"]}["alpha"]
    assert (item["read_operations"], item["offered_operations"]) == (3, 3), item


def test_the_cap_defaults_to_two_hundred() -> None:
    from tranibor_api.config import Settings

    assert Settings.model_fields["ask_source_tool_cap"].default == 200


async def test_another_assistant_is_not_offered_the_connectors_opened_to_ask(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, sources: Any
) -> None:
    from .kits.assistant_rights import OPEN as OPEN_INVESTMENT
    from .kits.discussion_offers import READER

    await _house(client)
    await _investment(client, selected=False)
    await _exchange_connector("insights", ("revenue",))

    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.say("Nothing.")
    turn = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "Hi"})
    assert turn.status_code == 200, turn.text
    assert not {t for t in _offered(upstream) if t.startswith("insights__")}, (
        "the rule is the house assistant's, not any assistant's"
    )

    await _ask_turn(client, upstream)
    assert "insights__revenue" in _offered(upstream, len(upstream.model.requests) - 1)


# ───────────────────────────── the gesture ─────────────────────────────


async def test_a_connector_that_cannot_call_as_the_person_cannot_be_opened(
    client: AsyncClient, org: str, app: Any
) -> None:
    await as_user(client, ADMIN)
    await _exchange_connector(
        "own-key", ("read_it",), offered=False, config={"url": "https://own-key.test/mcp"}
    )
    await _exchange_connector("outposted", ("read_it",), offered=False, type_="mcp-outpost")
    await _exchange_connector("gatewayed", ("read_it",), offered=False, type_="mcp-gateway")
    await _exchange_connector("directory", ("read_it",), offered=False, kind="directory", type_="entra")
    await _exchange_connector(
        "no-audience",
        ("read_it",),
        offered=False,
        config={"url": "https://x.test/mcp", "identity_modes": ["user_exchange"]},
    )
    expected = {
        "own-key": "own_identity_only",
        "outposted": "outpost",
        "gatewayed": "gateway",
        "directory": "not_mcp",
        "no-audience": "own_identity_only",
    }
    for name, reason in expected.items():
        refused = await client.put(f"{ASK_CONNECTORS}/{name}")
        assert refused.status_code == 422, (name, refused.text)
        assert refused.json()["code"] == "not_offerable" and refused.json()["reason"] == reason, refused.text
    assert (await client.put(f"{ASK_CONNECTORS}/unknown")).status_code == 404

    listed = {i["name"]: i for i in (await client.get(ASK_CONNECTORS)).json()["items"]}
    assert {n: listed[n]["not_offerable"] for n in expected} == expected
    assert all(not listed[n]["offered"] and listed[n]["identity"] is None for n in expected)


async def test_a_body_is_refused_until_the_override_is_served(
    client: AsyncClient, org: str, app: Any
) -> None:
    """The contract declares `accept_open_listing` and `reason` (ADR 0286) before the API honours them: a body
    is refused (422) rather than ignored, and the connector stays closed (S63-131, contract first)."""
    await as_user(client, ADMIN)
    await _exchange_connector("insights", ("read_it",), offered=False)
    refused = await client.put(
        f"{ASK_CONNECTORS}/insights", json={"accept_open_listing": True, "reason": "checks on call"}
    )
    assert refused.status_code == 422, refused.text
    listed = {i["name"]: i for i in (await client.get(ASK_CONNECTORS)).json()["items"]}
    assert listed["insights"]["offered"] is False


async def test_only_an_administrator_opens_or_withdraws_and_each_is_audited(
    client: AsyncClient, org: str, app: Any, plugins: Path
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _house(client)
    await _exchange_connector("insights", ("revenue",), offered=False)
    member = await _as(app, MEMBER)
    for refused in (
        await member.get(ASK_CONNECTORS),
        await member.put(f"{ASK_CONNECTORS}/insights"),
        await member.delete(f"{ASK_CONNECTORS}/insights"),
    ):
        assert refused.status_code == 403, refused.text
    await as_user(client, ADMIN)

    await _open_to_ask(client, "insights")
    await _open_to_ask(client, "insights")  # idempotent: one row
    assert (await client.delete(f"{ASK_CONNECTORS}/insights")).status_code == 204
    assert (await client.delete(f"{ASK_CONNECTORS}/insights")).status_code == 204
    async with session_scope() as session:
        rows = (
            await session.execute(
                select(AuditLog).where(AuditLog.action.like("ask.connector.%")).order_by(AuditLog.ts)
            )
        ).scalars()
        kept = [(r.action, r.payload["connector"], r.actor_id is not None) for r in rows]
    assert kept == [
        ("ask.connector.offered", "insights", True),
        ("ask.connector.withdrawn", "insights", True),
    ]


# ───────────────────────────── the identity ─────────────────────────────


async def test_a_call_goes_with_the_token_exchanged_for_the_person(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    from tranibor_adapters.token_exchange import claims_of

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    source.received.clear()

    conversation, turn = await _ask_turn(client, upstream, (f"{SUPPLIER}__suivi_commande", {"numero": "42"}))
    (headers,) = _calls(source)
    claims = claims_of(headers["authorization"].removeprefix("Bearer "))
    assert claims["sub"] == SUBJECT and claims["aud"] == AUDIENCE, "the token is the person's, for the source"
    (event,) = await _tool_events(conversation)
    assert event["identity_mode"] == "user_exchange" and event["as"] == f"person:{SUBJECT}", event
    assert turn["missing_accounts"] == []


async def test_a_sign_in_that_is_gone_is_a_connection_to_make_not_an_unavailable_identity(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    source.received.clear()  # no sign-in token sealed

    conversation, turn = await _ask_turn(client, upstream, (f"{SUPPLIER}__suivi_commande", {"numero": "42"}))
    url = f"{get_settings().public_url.rstrip('/')}/me/connected-accounts/{SUPPLIER}/connect?org=northwind"
    (text,) = [t for t in _told(upstream) if "account_not_connected" in t]
    assert url in text, text
    assert turn["missing_accounts"] == [{"need": SUPPLIER, "connect_url": url}]
    assert _calls(source) == [], "nothing reached the source, under any identity"
    async with session_scope() as session:
        types = (
            await session.execute(
                select(AgentSessionEvent.type).where(AgentSessionEvent.session_id == conversation)
            )
        ).scalars()
        assert "account.missing" in set(types)

    # What the link starts is the platform's own sign-in, which brings the person back to the console.
    started = await client.post(
        f"/api/v1/me/connected-accounts/{SUPPLIER}/connect", params={"org": "northwind"}
    )
    assert started.status_code == 200, started.text
    assert "/api/v1/auth/login?" in started.json()["authorization_url"]


async def test_an_exchange_the_provider_refuses_stays_unavailable_with_no_link(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
) -> None:
    """A refusal of the exchange is a rights decision: signing in again would not change it."""
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    idp.allowed_audiences = {"another-source"}
    source.received.clear()

    _, turn = await _ask_turn(client, upstream, (f"{SUPPLIER}__suivi_commande", {"numero": "42"}))
    (text,) = [t for t in _told(upstream) if "identity_unavailable" in t]
    assert "/connect" not in text and "account_not_connected" not in text, text
    assert turn["missing_accounts"] == []
    assert _calls(source) == []


async def test_a_delegations_missing_offline_token_is_not_turned_into_a_link_for_the_caller(
    client: AsyncClient, org: str, app: Any, source: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.db.models import ConnectorOperation, OrgConnector
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.broker import BrokerTool, _client_for
    from tranibor_api.services.connected_accounts import AccountNotConnected
    from tranibor_api.services.identity_exchange import (
        USER_EXCHANGE,
        Acting,
        IdentityUnavailable,
        SignInAgain,
    )

    await as_user(client, ADMIN)
    await _declare(client)
    user_id, org_id = await _person()
    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))
        ).scalar_one()
        operation = (await session.execute(select(ConnectorOperation).limit(1))).scalars().first()
        assert operation is not None
        tool = BrokerTool(f"{SUPPLIER}__suivi_commande", connector, operation)
        own = Acting(USER_EXCHANGE, user_id=user_id, subject=SUBJECT, org_id=org_id)
        with pytest.raises(AccountNotConnected):
            await _client_for(session, tool, False, None, None, own)
        delegated = Acting(
            USER_EXCHANGE, user_id=user_id, subject=SUBJECT, org_id=org_id, refresh_secret="user/x/offline"
        )
        with pytest.raises(SignInAgain) as raised:
            await _client_for(session, tool, False, None, None, delegated)
        assert isinstance(raised.value, IdentityUnavailable)


async def test_a_user_consent_connector_without_an_account_asks_to_connect_through_ask(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_adapters.fakes.oauth_provider import AUTHORIZE, TOKEN

    await _house(client)
    await _exchange_connector(
        "tickets",
        ("search_issues",),
        config={
            "url": "https://tickets.test/mcp",
            "identity_modes": ["user_consent"],
            "user_consent": {
                "authorization_endpoint": AUTHORIZE,
                "token_endpoint": TOKEN,
                "client_id": "tranibor",
                "scopes": ["read"],
            },
        },
    )
    listed = {i["name"]: i for i in (await client.get(ASK_CONNECTORS)).json()["items"]}
    assert listed["tickets"]["identity"] == "user_consent"

    _, turn = await _ask_turn(client, upstream, ("tickets__search_issues", {}))
    (text,) = [t for t in _told(upstream) if "account_not_connected" in t]
    assert "/me/connected-accounts/tickets/connect?org=northwind" in text, text
    assert [m["need"] for m in turn["missing_accounts"]] == ["tickets"]


# ───────────────────────────── the cap ─────────────────────────────


def test_the_cap_is_taken_round_robin_and_what_is_left_out_is_named() -> None:
    from tranibor_api.services.ask_sources import choose

    chosen = choose(
        {
            "big": [f"op{i:02d}" for i in range(10)],
            "small": ["a", "b"],
            "launch": ["x"],
            "odd": ["a name", "é", "x" * 80, "fine"],
        },
        5,
    )
    assert chosen.operations == {"big": ["op00", "op01"], "odd": ["fine"], "small": ["a", "b"]}
    reasons = {(c, o.tool, o.reason) for c, found in chosen.left_out.items() for o in found}
    assert ("launch", "launch__x", "reserved") in reasons
    assert {t for _, t, r in reasons if r == "bad_name"} == {"odd__a name", "odd__é", f"odd__{'x' * 80}"}
    assert {t for c, t, r in reasons if r == "over_cap"} == {f"big__op{i:02d}" for i in range(2, 10)}
    assert choose({"big": ["a", "b", "c"]}, 200).left_out == {}, "under the cap nothing is left out"


async def test_the_administrators_page_names_what_the_cap_leaves_out(
    client: AsyncClient, org: str, app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import config

    await as_user(client, ADMIN)
    monkeypatch.setenv("TRANIBOR_ASK_SOURCE_TOOL_CAP", "3")
    config.get_settings.cache_clear()
    try:
        await _exchange_connector("alpha", ("a1", "a2", "a3"))
        await _exchange_connector("beta", ("b1", "b2", "b 3"))
        page = (await client.get(ASK_CONNECTORS)).json()
        assert page["tool_cap"] == 3 and page["can_change"] is True
        items = {i["name"]: i for i in page["items"]}
        assert (items["alpha"]["read_operations"], items["alpha"]["offered_operations"]) == (3, 2)
        assert (items["beta"]["read_operations"], items["beta"]["offered_operations"]) == (3, 1)
        assert items["alpha"]["left_out"] == [{"tool": "alpha__a3", "reason": "over_cap"}]
        assert {(o["tool"], o["reason"]) for o in items["beta"]["left_out"]} == {
            ("beta__b 3", "bad_name"),
            ("beta__b2", "over_cap"),
        }
    finally:
        config.get_settings.cache_clear()


async def test_the_turn_is_offered_no_more_than_the_cap(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api import config

    await _house(client)
    monkeypatch.setenv("TRANIBOR_ASK_SOURCE_TOOL_CAP", "3")
    config.get_settings.cache_clear()
    try:
        await _exchange_connector("alpha", ("a1", "a2", "a3"))
        await _exchange_connector("beta", ("b1", "b2", "b3"))
        await _ask_turn(client, upstream)
        offered = {t for t in _sent_tools(upstream) if t.startswith(("alpha__", "beta__"))}
        assert offered == {"alpha__a1", "alpha__a2", "beta__b1"}, offered
    finally:
        config.get_settings.cache_clear()


# ───────────────────────────── the runner and the member's view ─────────────────────────────


async def test_the_runner_is_offered_the_same_source_tools_as_the_platforms_loop(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    runner_http: AsyncClient,
) -> None:
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    conversation, _ = await _ask_turn(client, upstream)

    listed = await _runner_lists(runner_http, conversation)
    assert f"{SUPPLIER}__suivi_commande" in listed, listed
    assert listed == _offered(upstream, len(upstream.model.requests) - 1)


async def _consent_account(connector: str, status: str, *, digest: bool = True) -> None:
    from tranibor_api.db.models import ConnectedAccount, OrgConnector
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.connected_accounts import consent_settings, provider_digest

    user_id, org_id = await _person()
    async with session_scope(orgs=ALL_ORGS) as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == connector))).scalar_one()
        declared = consent_settings(row)
        assert declared is not None
        session.add(
            ConnectedAccount(
                org_id=org_id,
                user_id=user_id,
                connector=connector,
                secret_ref="store:x",
                status=status,
                provider_digest=provider_digest(row, declared) if digest else "stale",
            )
        )


async def test_a_member_sees_where_each_source_stands(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    from tranibor_adapters.fakes.oauth_provider import AUTHORIZE, TOKEN

    def consent(name: str) -> dict[str, Any]:
        return {
            "url": f"https://{name}.test/mcp",
            "identity_modes": ["user_consent"],
            "user_consent": {
                "authorization_endpoint": AUTHORIZE,
                "token_endpoint": TOKEN,
                "client_id": "tranibor",
                "scopes": ["read"],
            },
        }

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    for name in ("consented", "expired", "unconnected", "changed"):
        await _exchange_connector(name, ("read_it", "read_more"), config=consent(name))
    await _exchange_connector("closed", ("read_it",), offered=False)
    await _consent_account("consented", "connected")
    await _consent_account("expired", "reconnect")
    await _consent_account("changed", "connected", digest=False)

    shown = await client.get(SOURCES, params={"org": "northwind"})
    assert shown.status_code == 200, shown.text
    states = {i["connector"]: i for i in shown.json()["items"]}
    assert {n: s["state"] for n, s in states.items()} == {
        SUPPLIER: "connect",
        "consented": "ready",
        "expired": "reconnect",
        "changed": "reconnect",
        "unconnected": "connect",
    }, "the closed connector is not a source"
    assert states["consented"]["connect_url"] is None and states["consented"]["tools"] == 2
    assert states["unconnected"]["connect_url"].endswith(
        "/me/connected-accounts/unconnected/connect?org=northwind"
    )
    assert states[SUPPLIER]["identity"] == "user_exchange" and states[SUPPLIER]["title"] == SUPPLIER

    await _sign_in_sealed()
    again = {
        i["connector"]: i["state"]
        for i in (await client.get(SOURCES, params={"org": "northwind"})).json()["items"]
    }
    assert again[SUPPLIER] == "ready", "the sealed sign-in token is what makes an exchange source ready"
    assert idp.requests == [], "no token is drawn to say it"

    # Every member reads their own state; a discussion of someone else's is a 404, and one that is not
    # the house assistant's has no source.
    conversation, _ = await _ask_turn(client, upstream)
    own = await client.get(SOURCES, params={"conversation": conversation})
    assert own.status_code == 200 and len(own.json()["items"]) == 5
    member = await _as(app, MEMBER)
    assert (await member.get(SOURCES, params={"conversation": conversation})).status_code == 404
    assert (await member.get(SOURCES, params={"org": "northwind"})).json()["items"][0]["state"] == "connect"
    assert (await member.get(SOURCES, params={"org": "elsewhere"})).status_code == 404


async def test_a_connector_restricted_to_groups_is_offered_to_the_discussions_of_its_members_only(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """ADR 0279: `user_groups` reaches Ask as it reaches a run. A discussion's person is its user: outside the
    groups the opened connector is neither offered to the turn, nor listed as a source for them, while the
    administrator's table says who it is restricted to."""
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    groups = f"{ORG}/groups"
    created = await client.post(groups, json={"slug": "infrastructure-admins", "name": "Infrastructure"})
    assert created.status_code == 201, created.text
    joined = await client.post(f"{groups}/infrastructure-admins/members", json={"email": MEMBER})
    assert joined.status_code == 201, joined.text
    restricted = await client.patch(
        f"{ORG}/connectors/{SUPPLIER}", json={"user_groups": ["infrastructure-admins"]}
    )
    assert restricted.status_code == 200, restricted.text

    await _ask_turn(client, upstream)
    assert not {t for t in _sent_tools(upstream) if t.startswith(f"{SUPPLIER}__")}, (
        "the discussion of a person outside the groups is offered nothing of it"
    )
    listed = await client.get(SOURCES, params={"org": "northwind"})
    assert [i["connector"] for i in listed.json()["items"]] == [], "and it is not one of their sources"
    table = {i["name"]: i for i in (await client.get(ASK_CONNECTORS)).json()["items"]}
    assert table[SUPPLIER]["user_groups"] == ["infrastructure-admins"] and table[SUPPLIER]["offered"] is True

    added = await client.post(f"{groups}/infrastructure-admins/members", json={"email": ADMIN})
    assert added.status_code == 201, added.text
    upstream.model.requests.clear()
    await _ask_turn(client, upstream)
    assert f"{SUPPLIER}__suivi_commande" in _sent_tools(upstream), "a member of a group is offered it"
    listed = await client.get(SOURCES, params={"org": "northwind"})
    assert [i["connector"] for i in listed.json()["items"]] == [SUPPLIER]
