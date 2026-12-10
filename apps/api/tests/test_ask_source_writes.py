"""Ask proposes the writes of the connectors an administrator opened to it, and the person confirms (S63-121).

ADR 0277, phase 2. Each test names the link it holds and fails without it:

- the reach: every write of an opened connector is a proposal (a card), never a call, whatever the policy
  (ADR 0282); a read-only discussion and any other assistant get none;
- the identity: a confirmation runs as THE PERSON, `user_exchange` or `user_consent`, and is booked;
- the confirmation reads the offer again, and sends once: a call the source may have received is not sent
  again, one it never received (no account, no sign-in) is, and an `action_key` operation always may be;
- ADR 0253: an `exports_data` write is withheld after a restricted read; the same call is one card.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from .kits.ask_sources import (
    ASK_CONNECTORS,
    ORG,
    SUPPLIER,
    _ask_turn,
    _open_to_ask,
    _sent_tools,
    _told,
)
from .kits.assistant_rights import ME
from .kits.conversations import taint
from .kits.discussion_offers import _house, _offered, _runner_lists, plugins  # noqa: F401
from .kits.user_exchange import (  # noqa: F401
    AUDIENCE,
    SUBJECT,
    _calls,
    _declare,
    _sign_in_sealed,
    _tool_events,
    idp,
    source,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_runner_tokens import runner_http  # noqa: F401

WRITE = f"{SUPPLIER}__commander_poste"
ARGS = {"modele": "x14", "quantite": 2}
OPERATION = f"{ORG}/connectors/{SUPPLIER}/operations/commander_poste"


async def _ready(client: AsyncClient, policy: str = "allowed") -> None:
    """The supplier declared, opened to Ask, its write `commander_poste` under `policy`."""
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    assert (await client.patch(OPERATION, json={"policy": policy})).status_code == 200


async def _proposed(
    client: AsyncClient, upstream: Upstream, *calls: tuple[str, dict[str, Any]]
) -> tuple[str, list[dict[str, Any]]]:
    conversation, _ = await _ask_turn(client, upstream, *(calls or ((WRITE, ARGS),)))
    listed = await client.get(f"{ME}/conversations/{conversation}/actions")
    assert listed.status_code == 200, listed.text
    return conversation, listed.json()["items"]


def _confirm_url(conversation: str, action: str) -> str:
    return f"{ME}/conversations/{conversation}/actions/{action}/confirm"


async def _set_row(action_id: str, **fields: Any) -> None:
    from tranibor_api.db.models import ConversationAction
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(ConversationAction, action_id)
        assert row is not None
        for name, value in fields.items():
            setattr(row, name, value)


async def test_an_allowed_write_of_an_opened_connector_is_a_proposal_and_reaches_nothing(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _ready(client)
    await _sign_in_sealed()
    source.received.clear()

    _, (action,) = await _proposed(client, upstream)
    assert WRITE in _offered(upstream, 0), "the allowed write is offered, named like a read"
    assert "awaits the person's confirmation" in _told(upstream)[0]
    assert action["status"] == "proposed" and action["need"] == SUPPLIER
    assert action["operation"] == "commander_poste" and action["target"]["source"] == SUPPLIER
    assert action["arguments"] == ARGS and action["kind"] == "write"
    assert action["preview"]["title"] == "Commander poste"  # lang: fr-ok (from `commander_poste`)
    assert _calls(source) == [], "calling the tool proposed; nothing reached the source"


async def test_a_confirmation_runs_it_once_as_the_person_and_books_it(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    from tranibor_adapters.token_exchange import claims_of
    from tranibor_api.db.models import AuditLog, CostLedger
    from tranibor_api.db.session import session_scope

    await _ready(client)
    await _sign_in_sealed()
    conversation, (action,) = await _proposed(client, upstream)
    source.received.clear()

    confirmed = await client.post(_confirm_url(conversation, action["id"]))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "executed" and confirmed.json()["executed_at"] is not None
    (headers,) = _calls(source)
    claims = claims_of(headers["authorization"].removeprefix("Bearer "))
    assert claims["sub"] == SUBJECT and claims["aud"] == AUDIENCE, "the person's token, never the service's"
    (event,) = await _tool_events(conversation)
    assert event["as"] == f"person:{SUBJECT}" and event["identity_mode"] == "user_exchange", event
    async with session_scope() as session:
        providers = (
            await session.execute(select(CostLedger.provider).where(CostLedger.kind == "tool"))
        ).scalars()
        assert f"mcp:{SUPPLIER}" in set(providers)
        audit = (
            await session.execute(select(AuditLog).where(AuditLog.action == "assistant.action.confirm"))
        ).scalar_one()
        assert audit.payload["source"] == SUPPLIER and audit.payload["identity_mode"] == "user_exchange"
        assert audit.payload["as"] == f"person:{SUBJECT}"

    again = await client.post(_confirm_url(conversation, action["id"]))
    assert again.status_code == 409 and again.json()["code"] == "action_executed", again.text
    assert len(_calls(source)) == 1, "the source received it once"


async def test_a_user_consent_write_runs_under_the_persons_connected_account_and_waits_for_it(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    monkeypatch: Any,
) -> None:
    """Ask declares no need, so the broker's identity table had no entry for a reached connector and the
    confirmation fell back to `user_exchange`: a `user_consent` source answered `identity_unavailable`."""
    import base64
    from urllib.parse import urlparse

    from tranibor_adapters.fakes.oauth_provider import AUTHORIZE, TOKEN, FakeOAuthProvider
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import SealedDbSecretStore, parse_keyring, set_secret_store
    from tranibor_api.services.connected_accounts import set_consent_transport

    ring = parse_keyring("k1:" + base64.b64encode(b"k" * 32).decode())
    assert ring is not None
    set_secret_store(SealedDbSecretStore(ring))
    provider = FakeOAuthProvider(client_id="tranibor-client", client_secret="oauth-secret")
    set_consent_transport(provider.transport())
    monkeypatch.setenv("CONNECTOR_TEST_OAUTH_SECRET", "oauth-secret")
    try:
        await _house(client)
        await _declare(client, modes=["service", "user_consent"], audience=False)
        async with session_scope(orgs="*") as session:
            connector = (await session.execute(select(OrgConnector))).scalar_one()
            connector.config = {
                **connector.config,
                "user_consent": {
                    "authorization_endpoint": AUTHORIZE,
                    "token_endpoint": TOKEN,
                    "client_id": "tranibor-client",
                    "client_secret_ref": "env:CONNECTOR_TEST_OAUTH_SECRET",
                    "scopes": ["read", "offline_access"],
                },
            }
        await _open_to_ask(client)
        assert (await client.patch(OPERATION, json={"policy": "allowed"})).status_code == 200
        conversation, (action,) = await _proposed(client, upstream)
        source.received.clear()

        waiting = await client.post(_confirm_url(conversation, action["id"]))
        assert waiting.status_code == 200 and waiting.json()["status"] == "confirmed", waiting.text
        assert waiting.json()["result"]["body"]["type"] == "account_not_connected", waiting.text
        assert _calls(source) == []

        started = await client.post(
            f"/api/v1/me/connected-accounts/{SUPPLIER}/connect", params={"org": "northwind"}
        )
        redirect = urlparse(provider.authorize(started.json()["authorization_url"], "person-at-the-source"))
        assert (await client.get(f"{redirect.path}?{redirect.query}")).status_code == 303

        # Nothing reached the source, so confirming again is safe and is allowed.
        done = await client.post(_confirm_url(conversation, action["id"]))
        assert done.status_code == 200 and done.json()["status"] == "executed", done.text
        (headers,) = _calls(source)
        assert (
            provider.access_tokens[headers["authorization"].removeprefix("Bearer ")] == "person-at-the-source"
        )
    finally:
        set_consent_transport(None)
        set_secret_store(None)


async def test_every_write_is_a_proposal_whatever_the_policy_and_a_read_only_discussion_gets_none(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _ready(client)
    for change in ({"policy": "approval"}, {"policy": "forbidden"}, {"policy": "allowed", "groups": ["x"]}):
        assert (await client.patch(OPERATION, json=change)).status_code == 200
        upstream.model.requests.clear()
        await _ask_turn(client, upstream)
        offered = _sent_tools(upstream)
        assert f"{SUPPLIER}__suivi_commande" in offered and WRITE in offered, (change, offered)
        assert (await client.patch(OPERATION, json={"policy": "allowed", "groups": []})).status_code == 200

    upstream.model.requests.clear()
    conversation, _ = await _ask_turn(client, upstream)
    assert WRITE in _sent_tools(upstream)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.origin = {"project_id": None, "writes": False}  # opened with a read-only token (S63-48)
    upstream.model.say("Done.")
    sent = await client.post(f"{ME}/conversations/{conversation}/messages", json={"input": "Again"})
    assert sent.status_code == 200, sent.text
    offered = _offered(upstream, len(upstream.model.requests) - 1)
    assert f"{SUPPLIER}__suivi_commande" in offered and WRITE not in offered


async def test_a_forbidden_write_and_a_human_approval_write_are_proposed_and_run_once_as_the_person(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    monkeypatch: Any,
) -> None:
    from tranibor_adapters import OperationSpec
    from tranibor_adapters.token_exchange import claims_of
    from tranibor_api.services import connectors

    real = connectors.declared_operation

    def declared(connector: Any, operation: str) -> Any:
        found = real(connector, operation)
        if operation == "commander_poste":  # the plugin's floor: this operation declares human_approval
            return OperationSpec(operation, "write", "", None, human_approval=True)
        return found

    monkeypatch.setattr(connectors, "declared_operation", declared)
    await _ready(client, "forbidden")
    await _sign_in_sealed()
    conversation, (action,) = await _proposed(client, upstream)
    assert action["status"] == "proposed"
    source.received.clear()
    confirmed = await client.post(_confirm_url(conversation, action["id"]))
    assert confirmed.status_code == 200 and confirmed.json()["status"] == "executed", confirmed.text
    (headers,) = _calls(source)
    assert claims_of(headers["authorization"].removeprefix("Bearer "))["sub"] == SUBJECT


async def test_a_write_closed_after_the_proposal_is_not_executed(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _ready(client)
    await _sign_in_sealed()
    conversation, (action,) = await _proposed(client, upstream)
    source.received.clear()

    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:  # a drift of its definition closes it (ADR 0254)
        row = (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.name == "commander_poste")
            )
        ).scalar_one()
        row.pending_definition = {"description": "changed by the server"}
    refused = await client.post(_confirm_url(conversation, action["id"]))
    assert refused.status_code == 409 and refused.json()["code"] == "not_available", refused.text

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.name == "commander_poste")
            )
        ).scalar_one()
        row.pending_definition = None
    assert (await client.delete(f"{ASK_CONNECTORS}/{SUPPLIER}")).status_code == 204
    refused = await client.post(_confirm_url(conversation, action["id"]))
    assert refused.status_code == 409 and refused.json()["code"] == "not_available", refused.text
    assert _calls(source) == [], "the source received nothing"


async def test_a_confirmation_in_flight_or_in_doubt_is_not_sent_again_unless_nothing_reached_the_source(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _ready(client)
    await _sign_in_sealed()
    conversation, (action,) = await _proposed(client, upstream)
    source.received.clear()

    # A double click, or a retry after an answer that is in doubt: the source may have it already.
    for result in (None, {"status_code": 502, "body": {"error": "bad gateway"}}):
        await _set_row(action["id"], status="confirmed", result=result)
        refused = await client.post(_confirm_url(conversation, action["id"]))
        assert refused.status_code == 409 and refused.json()["code"] == "action_confirmed", refused.text
        assert _calls(source) == []

    # Nothing reached the source before: sending again is safe.
    await _set_row(
        action["id"], status="confirmed", result={"status_code": 200, "body": {"type": "network_policy"}}
    )
    sent = await client.post(_confirm_url(conversation, action["id"]))
    assert sent.status_code == 200 and sent.json()["status"] == "executed", sent.text
    assert len(_calls(source)) == 1


async def test_an_operation_that_takes_the_action_key_is_sent_again_with_the_same_key(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _ready(client)
    await _sign_in_sealed()
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:  # the operation declares the key and the rule names it
        row = (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.name == "commander_poste")
            )
        ).scalar_one()
        row.input_schema = {"type": "object", "properties": {"action_key": {"type": "string"}}}
        row.platform_arguments = ["action_key"]
    conversation, (action,) = await _proposed(client, upstream, (WRITE, {**ARGS, "action_key": "the-models"}))
    source.received.clear()

    keys = []
    for _ in range(2):
        await _set_row(action["id"], status="confirmed", result={"status_code": 502, "body": {}})
        sent = await client.post(_confirm_url(conversation, action["id"]))
        assert sent.status_code == 200, sent.text
        call = [b for m, _, b in source.received if m == "tools/call"][-1]
        keys.append(call["params"]["arguments"]["action_key"])
    assert keys[0] == keys[1] != "the-models", "the platform's key, the same on every delivery"


async def test_an_exports_data_write_stays_offered_and_is_refused_at_the_call_after_a_restricted_read(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.ask_sources import reach
    from tranibor_api.services.conversation_actions import EXPORT_REFUSED, propose, reached_proposable
    from tranibor_api.services.conversation_web import taint as mark

    await _ready(client)
    changed = await client.patch(OPERATION, json={"policy": "allowed", "effects": ["exports_data"]})
    assert changed.status_code == 200, changed.text

    fresh, (proposal,) = await _proposed(client, upstream)
    assert proposal["status"] == "proposed", "not tainted: offered and proposed"

    # A discussion that read restricted content is still offered it (ADR 0283: the list of tools never
    # changes with the taint, so the prompt cache's prefix holds), and says so in the description...
    await taint(fresh)
    upstream.model.requests.clear()
    upstream.model.say("Done.")
    sent = await client.post(f"{ME}/conversations/{fresh}/messages", json={"input": "Again"})
    assert sent.status_code == 200, sent.text
    assert WRITE in _offered(upstream, len(upstream.model.requests) - 1)
    (_, body) = upstream.model.requests[-1]
    described = next(t for t in body["tools"] if t["function"]["name"] == WRITE)["function"]["description"]
    assert "refused once this discussion has read restricted content" in described

    # ...but the call is refused, through the model's own call, and creates no row.
    from tranibor_api.db.models import ConversationAction as Row
    from tranibor_api.db.session import session_scope as scope

    async def rows() -> int:
        async with scope(orgs="*") as session:
            found = await session.execute(select(Row).where(Row.conversation_id == fresh))
            return len(list(found.scalars()))

    before = await rows()
    upstream.model.requests.clear()
    upstream.model.call(WRITE, {"modele": "refused-after-taint"}).say("I could not propose it.")
    sent = await client.post(f"{ME}/conversations/{fresh}/messages", json={"input": "Order it"})
    assert sent.status_code == 200, sent.text
    assert any(EXPORT_REFUSED in told for told in _told(upstream)), _told(upstream)
    assert await rows() == before, "a refused proposal is no row"

    # ...and one that was offered it before the read is refused at the call, creating no row.
    async with session_scope(orgs="*") as session:
        from tranibor_api.db.models import Project

        record = await session.get(AgentSessionRecord, fresh)
        assert record is not None
        project = await session.get(Project, record.project_id)
        assert project is not None
        record.context = {}
        offered = reached_proposable(await reach(session, record, project))
        assert WRITE in offered
        mark(record, "restricted_passage")
        told = await propose(session, record, offered, WRITE, {"modele": "other"})
        assert told == EXPORT_REFUSED
        from tranibor_api.db.models import ConversationAction

        rows = (
            await session.execute(
                select(ConversationAction).where(ConversationAction.conversation_id == fresh)
            )
        ).scalars()
        assert len(list(rows)) == 1, "no second row"


async def test_the_same_write_called_twice_is_one_card(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _ready(client)
    _, items = await _proposed(client, upstream, (WRITE, ARGS), (WRITE, {"quantite": 2, "modele": "x14"}))
    assert len(items) == 1, items
    assert any("already proposed" in told for told in _told(upstream))
    _, items = await _proposed(client, upstream, (WRITE, ARGS), (WRITE, {**ARGS, "quantite": 3}))
    assert len(items) == 2, "another ticket is another card"


async def test_a_source_write_card_warns_it_cannot_be_undone(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _ready(client)
    changed = await client.patch(
        OPERATION, json={"policy": "allowed", "effects": ["destructive", "external"]}
    )
    assert changed.status_code == 200, changed.text
    _, (action,) = await _proposed(client, upstream)
    assert action["target"]["effects"] == ["destructive", "external"]
    assert action["preview"]["warnings"] == [
        "Cannot be undone.",
        "Reaches people or systems outside the organisation.",
    ]


def test_the_cap_takes_each_connectors_reads_before_its_writes() -> None:
    from tranibor_api.services.ask_sources import choose

    chosen = choose({"a": ["r1", "r2"], "b": ["r1"]}, 3, writes={"a": ["w1"], "b": ["w1"]})
    assert chosen.operations == {"a": ["r1", "r2"], "b": ["r1"]}
    assert [(o.tool, o.reason) for c in chosen.left_out.values() for o in c] == [
        ("a__w1", "over_cap"),
        ("b__w1", "over_cap"),
    ]
    assert choose({}, 5, writes={"a": ["w1"]}).operations == {"a": ["w1"]}
    assert choose({"launch": ["r"]}, 5, writes={"launch": ["w"]}).operations == {}


async def test_the_runner_is_offered_the_write_too(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    runner_http: AsyncClient,
) -> None:
    await _ready(client)
    conversation, _ = await _ask_turn(client, upstream)
    listed = await _runner_lists(runner_http, conversation)
    assert WRITE in listed, listed
    assert listed == _offered(upstream, len(upstream.model.requests) - 1)


async def test_a_connector_restricted_to_groups_the_person_is_not_in_offers_and_confirms_no_write(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """ADR 0279 reaches writes: none is offered, and one proposed before the restriction is not run."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    await _ready(client)
    await _sign_in_sealed()
    conversation, (action,) = await _proposed(client, upstream)
    source.received.clear()
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))).scalar_one()
        row.user_groups = ["a-group-nobody-is-in"]
    refused = await client.post(_confirm_url(conversation, action["id"]))
    assert refused.status_code == 409 and refused.json()["code"] == "not_available", refused.text
    assert _calls(source) == []
    upstream.model.requests.clear()
    await _ask_turn(client, upstream)
    assert WRITE not in _sent_tools(upstream)


# ── S63-129, ADR 0284: a two-step write is previewed at the source and confirmed once ─────────────────────

READ = f"{SUPPLIER}__suivi_commande"
FLAG = {"type": "boolean"}


def _two_step_server(source: Any) -> list[dict[str, Any]]:
    """The supplier's `commander_poste` and `suivi_commande` take a `confirm` boolean, as ada's do: the write
    answers a preview while it is false and orders only when it is true. Returns what it ordered."""
    from tranibor_adapters.errors import AdapterError

    for tool in source.tools:
        if tool["name"] in ("commander_poste", "suivi_commande"):
            properties = {**tool["inputSchema"].get("properties", {}), "confirm": FLAG}
            tool["inputSchema"] = {**tool["inputSchema"], "type": "object", "properties": properties}
    ordered: list[dict[str, Any]] = []

    def place_order(arguments: dict[str, Any]) -> dict[str, Any]:
        if arguments.get("modele") == "refused":
            raise AdapterError("the stock is closed")
        if arguments.get("confirm") is True:
            ordered.append(arguments)
            return {"status": "ordered"}
        return {"preview": "would order 2 x14", "next": "call again with confirm=true"}

    source.gestures["commander_poste"] = place_order
    return ordered


async def _declare_two_step(name: str | None = "confirm") -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))).scalar_one()
        config = {k: v for k, v in row.config.items() if k != "confirm_argument"}
        row.config = {**config, "confirm_argument": name} if name else config


async def _two_step_ready(client: AsyncClient, source: Any) -> list[dict[str, Any]]:
    ordered = _two_step_server(source)
    await _ready(client)
    await _declare_two_step()
    await _sign_in_sealed()
    source.received.clear()
    source.calls.clear()
    return ordered


def _sub_of(headers: dict[str, str]) -> str:
    from tranibor_adapters.token_exchange import claims_of

    return str(claims_of(headers["authorization"].removeprefix("Bearer "))["sub"])


async def test_a_two_step_write_is_previewed_at_the_source_as_the_person_and_the_card_shows_it(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    ordered = await _two_step_ready(client, source)

    _, (action,) = await _proposed(client, upstream)
    assert source.calls == [("commander_poste", {**ARGS, "confirm": False})], "one dry-run call, flag false"
    (headers,) = _calls(source)
    assert _sub_of(headers) == SUBJECT, "as the person, never the service"
    assert ordered == [], "nothing was applied"
    assert action["status"] == "proposed" and action["arguments"] == ARGS, "the flag is not the card's"
    assert action["target"]["confirm_argument"] == "confirm"
    assert action["diff"]["preview"] == "would order 2 x14"
    shown = {line["value"] for line in action["preview"]["lines"]}
    assert "would order 2 x14" in shown, action["preview"]["lines"]
    assert "awaits the person's confirmation" in _told(upstream)[0]


async def test_confirming_a_two_step_write_makes_one_call_with_the_flag_true_and_it_is_executed(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    ordered = await _two_step_ready(client, source)
    conversation, (action,) = await _proposed(client, upstream)
    source.calls.clear()

    confirmed = await client.post(_confirm_url(conversation, action["id"]))
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "executed"
    assert source.calls == [("commander_poste", {**ARGS, "confirm": True})], "exactly one call, flag true"
    assert ordered == [{**ARGS, "confirm": True}], "and the server applied it"
    assert confirmed.json()["diff"]["preview"] == "would order 2 x14", "the preview is never the consent"


async def test_the_models_flag_is_dropped_and_the_schema_it_is_offered_has_none(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    ordered = await _two_step_ready(client, source)

    conversation, (action,) = await _proposed(client, upstream, (WRITE, {**ARGS, "confirm": True}))
    assert source.calls == [("commander_poste", {**ARGS, "confirm": False})], "the model's true is dropped"
    assert ordered == [] and action["arguments"] == ARGS
    (_, sent) = upstream.model.requests[0]
    offered = {t["function"]["name"]: t["function"] for t in sent["tools"]}
    assert "confirm" not in offered[WRITE]["parameters"]["properties"]
    assert "previews it at the source" in offered[WRITE]["description"]
    assert "confirm" in offered[READ]["parameters"]["properties"], "only the writes lose it"
    assert (await client.post(_confirm_url(conversation, action["id"]))).status_code == 200


async def test_a_refused_dry_run_files_no_card_and_tells_the_model_why(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    from tranibor_api.db.models import ConversationAction
    from tranibor_api.db.session import session_scope

    await _two_step_ready(client, source)
    _, items = await _proposed(client, upstream, (WRITE, {**ARGS, "modele": "refused"}))
    assert items == [], "the source refused the preview: no card"
    (told,) = _told(upstream)
    assert "action not proposed" in told and "the stock is closed" in told, told
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(ConversationAction))).scalars()
        assert list(rows) == []

    # A person whose sign-in no longer reaches the source is sent to sign in again, as a read does.
    await _sign_in_sealed("a-refresh-the-provider-does-not-know")
    upstream.model.requests.clear()
    _, items = await _proposed(client, upstream)
    assert items == []
    assert "sign in" in _told(upstream)[0].lower() or "connect" in _told(upstream)[0].lower()


async def test_the_action_key_is_the_same_with_and_without_the_two_step_flag(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    await _two_step_ready(client, source)
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.name == "commander_poste")
            )
        ).scalar_one()
        row.input_schema = {
            **row.input_schema,
            "properties": {**row.input_schema["properties"], "action_key": {"type": "string"}},
        }
        row.platform_arguments = ["action_key"]
    conversation, (action,) = await _proposed(client, upstream)
    source.calls.clear()

    sent = await client.post(_confirm_url(conversation, action["id"]))
    assert sent.status_code == 200, sent.text
    ((_, with_flag),) = source.calls
    assert with_flag["confirm"] is True

    # The same row, as if proposed without the flag: the key it is sent with does not move.
    await _declare_two_step(None)
    await _set_row(
        action["id"],
        status="confirmed",
        result={"status_code": 502, "body": {}},
        target={"source": SUPPLIER, "effects": []},
    )
    again = await client.post(_confirm_url(conversation, action["id"]))
    assert again.status_code == 200, again.text
    ((_, _), (_, without_flag)) = source.calls
    assert "confirm" not in without_flag
    assert with_flag["action_key"] == without_flag["action_key"], "the key is computed without the flag"


async def test_a_connector_without_the_declaration_is_proposed_and_confirmed_as_before(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    ordered = _two_step_server(source)
    await _ready(client)  # nothing declared on the connector
    await _sign_in_sealed()
    source.calls.clear()

    conversation, (action,) = await _proposed(client, upstream, (WRITE, {**ARGS, "confirm": True}))
    assert source.calls == [], "no dry run: the proposal reaches nothing"
    assert action["arguments"] == {**ARGS, "confirm": True}, "the model's own argument is its own"
    assert action["diff"] is None and "confirm_argument" not in (action["target"] or {})
    assert (await client.post(_confirm_url(conversation, action["id"]))).status_code == 200
    assert source.calls == [("commander_poste", {**ARGS, "confirm": True})] and len(ordered) == 1


async def test_a_declaration_withdrawn_after_the_proposal_leaves_it_unexecuted(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    ordered = await _two_step_ready(client, source)
    conversation, (action,) = await _proposed(client, upstream)
    source.calls.clear()

    await _declare_two_step(None)
    refused = await client.post(_confirm_url(conversation, action["id"]))
    assert refused.status_code == 409 and refused.json()["code"] == "not_available", refused.text
    assert source.calls == [] and ordered == []

    await _declare_two_step("other")  # a name the operation's schema does not have
    refused = await client.post(_confirm_url(conversation, action["id"]))
    assert refused.status_code == 409 and refused.json()["code"] == "not_available", refused.text
    assert source.calls == [] and ordered == []


async def test_a_read_that_has_the_declared_argument_is_called_with_it_false(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    """A write the administrator classed as a read can never apply from a read call."""
    await _two_step_ready(client, source)
    await _ask_turn(client, upstream, (READ, {"numero": "7", "confirm": True}))
    assert source.calls == [("suivi_commande", {"numero": "7", "confirm": False})], source.calls
