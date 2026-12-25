"""The standing delegation of a task (S63-14, ADR 0137 points 3-4).

A person agrees once that a read-only task reads on their behalf. Each guard has its test: the agreement is
the exact list of needs (409 shows it); a read while the person is offline goes out under a token exchanged
for them from the sealed OFFLINE token (the sign-in's token having been forgotten) and is journaled with the
delegation's id; it is refused after expiry (a simulated clock), after revocation (the token is revoked at
the provider and the sealed copy is gone), after the person left the audience, after the task's needs
changed in the installed manifest; a write under a delegation is a typed refusal that reaches no source; and
on PostgreSQL another person never reads someone's delegation.

Against a provider that refuses an offline token by exchange, as Keycloak does (found in production on
2026-12-19), the agreement is a 409 `offline_consent_required` whose `consent_url` runs the console's own
sign-in asking `offline_access`; the callback grants the delegation with that offline token, for the same
person only, once, without touching their session. A person's offline tokens share one offline session at
such a provider: a revocation tells the provider only when no other live delegation holds one.
"""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import respx
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
from tranibor_adapters.token_exchange import claims_of

from .conftest import login, without_postgres
from .kits.assistant_install import FIXTURE, MARKET, NEWS, ORG, _bind, _connector, _install, _member, _plugin

AUDIENCE = "investors"
EMAIL = "traveller@northwind.dev"
SUBJECT = f"dev|{EMAIL}"
SIGN_IN_REFRESH = "refresh-of-the-traveller"
ME = "/api/v1/me"
SLUG = "investment-assistant"
TASKS = f"{ME}/assistants/northwind/{SLUG}/tasks"
AUDIENCE_OF_SOURCE = "markets-mcp"
LONG = 3650


WORKFLOW = """apiVersion: tranibor/v1
kind: Workflow
metadata: {name: morning-brief, version: 1}
actors:
  me: {type: human, group: investors}
states:
  brief: {display: Brief, kind: wait}
  done: {display: Done, terminal: true}
transitions:
  - {id: t-done, from: brief, to: done, by: me}
"""


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2030, 1, 7, hour, minute, tzinfo=UTC)


TASKS_BLOCK: list[dict[str, Any]] = [
    {
        "name": "poll_alert",
        "workflow": "workflows/morning-brief.yaml",
        "triggers": [
            {
                "kind": "poll",
                "cron": "*/15 9-17 * * 1-5",
                "operation": "market_data__get_quote",
                "when": {"/events/*/change_pct": {"abs_gte": 3}},
                "idempotency": "/events/*/id",
            }
        ],
        "delegation": "read_only",
        "needs": ["market_data"],
        "deliver": ["inbox"],
    },
    {
        "name": "plain_brief",
        "workflow": "workflows/morning-brief.yaml",
        "triggers": [{"kind": "on_demand"}],
        "delegation": "none",
        "needs": ["news"],
        "deliver": ["inbox"],
    },
]


def _write_manifest(root: Path, version: str, *, extra_need: bool, optional_need: bool = False) -> None:
    target = root / "investment-assistant" / version
    assistant = target / "assistants" / "investment-assistant.yaml"
    document = yaml.safe_load(assistant.read_text())
    for tool in document["tools"]:
        if tool["need"] == "market_data":
            tool["identity"] = "user_exchange"
    tasks = [dict(t) for t in TASKS_BLOCK]
    if extra_need:
        tasks[0] = {**tasks[0], "needs": ["market_data", "news"]}
    if optional_need:  # `bank_accounts` is optional in the fixture, and `_ready` leaves it unbound
        tasks[0] = {**tasks[0], "needs": ["market_data", "bank_accounts"]}
    document["tasks"] = tasks
    (target / "workflows" / "morning-brief.yaml").write_text(WORKFLOW, encoding="utf-8")
    assistant.write_text(yaml.safe_dump(document, sort_keys=False))


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(FIXTURE, root / "investment-assistant" / "0.1.0")
    _write_manifest(root, "0.1.0", extra_need=False)
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


@pytest.fixture
def markets(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """The source: it accepts any bearer and records them, so a test reads WHICH one arrived."""
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    tools = [
        {
            "name": n,
            "description": n,
            "annotations": {"readOnlyHint": True},
            "inputSchema": {"type": "object"},
        }
        for n in MARKET
    ]
    server = FakeMcpServer(tools=tools, token="")
    server.structured["get_quote"] = {"events": [{"id": "e1", "change_pct": 4.2}]}
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_MARKETS_KEY", "markets-key")
    yield server


@pytest.fixture
async def idp() -> AsyncIterator[FakeIdentityProvider]:
    from tranibor_api.services.identity_exchange import set_exchange_transport

    provider = FakeIdentityProvider(refresh_tokens={SIGN_IN_REFRESH: SUBJECT})
    set_exchange_transport(provider.transport())
    yield provider
    set_exchange_transport(None)


async def _as(app: Any, email: str) -> AsyncClient:
    person = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await login(person, email)
    return person


async def _ready(client: AsyncClient) -> None:
    await _plugin(client)
    await _connector("news-feed", NEWS)
    installed = await _install(client, audience_groups=[AUDIENCE])
    assert installed.status_code == 201, installed.text
    assert (await _bind(client, "news", "news-feed")).status_code == 200
    config = {
        "url": "https://markets.test/mcp",
        "identity_modes": ["service", "user_exchange"],
        "token_exchange": {"audience": AUDIENCE_OF_SOURCE},
    }
    body = {
        "name": "markets",
        "type": "mcp",
        "config": config,
        "secret_refs": {"token": "env:CONNECTOR_TEST_MARKETS_KEY"},
    }
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/markets/discover")).status_code == 200
    for operation in MARKET:
        opened = await client.patch(
            f"{ORG}/connectors/markets/operations/{operation}", json={"policy": "allowed"}
        )
        assert opened.status_code == 200, opened.text
    ready = await _bind(client, "market_data", "markets")
    assert ready.json()["status"] == "ready", ready.text
    capped = await client.patch(
        f"{ORG}/assistants/{SLUG}", json={"policy_overrides": {"delegation": {"max_days": LONG}}}
    )
    assert capped.status_code == 200, capped.text


async def _user_id(email: str = EMAIL) -> tuple[str, str]:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        return user.id, org.id


async def _sign_in_sealed() -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.identity_exchange import seal_refresh_token

    user_id, org_id = await _user_id()
    async with session_scope(orgs="*") as session:
        await seal_refresh_token(session, [org_id], user_id, SIGN_IN_REFRESH)


async def _forget_sign_in() -> None:
    """The person is away: their sign-in token is not there any more."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.identity_exchange import forget_refresh_token

    user_id, org_id = await _user_id()
    async with session_scope(orgs="*") as session:
        await forget_refresh_token(session, [org_id], user_id)


async def _traveller(client: AsyncClient, app: Any) -> AsyncClient:
    await _member(client, EMAIL, [AUDIENCE])
    await _sign_in_sealed()
    person = await _as(app, EMAIL)
    put = await person.put(f"{TASKS}/poll_alert", json={"kind": "poll"})
    assert put.status_code == 200, put.text
    return person


def _agreement(**extra: Any) -> dict[str, Any]:
    return {"org": "northwind", "assistant": SLUG, "task": "poll_alert", "agree_to": ["market_data"], **extra}


async def _agree(person: AsyncClient, **extra: Any) -> dict[str, Any]:
    response = await person.post(f"{ME}/delegations", json=_agreement(**extra))
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def _pass(now: datetime) -> dict[str, str]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_tasks import run_due

    async with session_scope(orgs="*") as session:
        return await run_due(session, now)


async def _subscription() -> Any:
    from tranibor_api.db.models import TaskSubscription
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        sub = (await session.execute(select(TaskSubscription))).scalar_one()
        session.expunge(sub)
        return sub


async def _delegation(delegation_id: str) -> Any:
    from tranibor_api.db.models import Delegation
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(Delegation, delegation_id)
        assert row is not None
        session.expunge(row)
        return row


async def _sealed(name: str) -> str | None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store
    from tranibor_core.secrets import SecretNotFound

    _, org_id = await _user_id()
    async with session_scope(orgs="*") as session:
        try:
            return (await get_secret_store().get_many(session, org_id, [name])).get(name)
        except SecretNotFound:
            return None


def _calls(source: Any) -> list[dict[str, str]]:
    return [headers for method, headers, _ in source.received if method == "tools/call"]


async def _reads() -> list[Any]:
    from tranibor_api.db.models import AssistantRead
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(AssistantRead))).scalars())
        for row in rows:
            session.expunge(row)
        return rows


# ───────────────────────── the agreement ─────────────────────────


async def test_the_agreement_is_the_exact_list_of_needs_and_the_offline_token_is_sealed(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)

    for agree in ([], ["news"], ["market_data", "news"]):
        refused = await person.post(f"{ME}/delegations", json=_agreement(agree_to=agree))
        assert refused.status_code == 409, refused.text
        assert refused.json()["agree_to"] == ["market_data"]
        (need,) = refused.json()["needs"]
        assert need["need"] == "market_data" and "get_quote" in need["operations"]
    assert idp.offline_tokens == set(), "nothing was asked of the provider before the person agreed"

    granted = await _agree(person)
    assert granted["status"] == "active" and granted["task"] == "poll_alert"
    assert [n["need"] for n in granted["needs"]] == ["market_data"]
    assert len(idp.offline_tokens) == 1
    offline_token = next(iter(idp.offline_tokens))
    assert offline_token not in str(granted), "the token is never returned"
    assert await _sealed(f"user/{(await _user_id())[0]}/delegation/{granted['id']}") == offline_token
    assert (await _subscription()).delegation_id == granted["id"], "linked to the subscription"
    listed = (await person.get(f"{ME}/delegations")).json()["items"]
    assert [d["id"] for d in listed] == [granted["id"]] and listed[0]["expires_at"]


async def test_the_expiry_defaults_to_ninety_days_and_the_installation_caps_it(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)

    def days(body: dict[str, Any]) -> float:
        granted = datetime.fromisoformat(body["granted_at"])
        return (datetime.fromisoformat(body["expires_at"]) - granted).total_seconds() / 86400

    assert round(days(await _agree(person, expires_in_days=None))) == 90
    cap = await client.patch(
        f"{ORG}/assistants/{SLUG}", json={"policy_overrides": {"delegation": {"max_days": 30}}}
    )
    assert cap.status_code == 200, cap.text
    assert round(days(await _agree(person, expires_in_days=400))) == 30, "capped by the installation"
    assert round(days(await _agree(person, expires_in_days=7))) == 7
    active = [d for d in (await person.get(f"{ME}/delegations")).json()["items"] if d["status"] == "active"]
    assert len(active) == 1, "a new agreement replaces the previous one"


async def test_what_cannot_be_delegated_is_refused(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    none = await person.post(f"{ME}/delegations", json=_agreement(task="plain_brief", agree_to=["news"]))
    assert none.status_code == 422, "`delegation: none`: nothing to delegate"
    unknown = await person.post(f"{ME}/delegations", json=_agreement(task="nope"))
    assert unknown.status_code == 404
    outsider = await _as(app, "outsider@northwind.dev")
    assert (await outsider.post(f"{ME}/delegations", json=_agreement())).status_code == 404, (
        "outside the audience"
    )
    await _member(client, "not-subscribed@northwind.dev", [AUDIENCE])
    other = await _as(app, "not-subscribed@northwind.dev")
    assert (await other.post(f"{ME}/delegations", json=_agreement())).status_code == 409, "subscribe first"


async def test_a_write_need_cannot_be_delegated() -> None:
    from tranibor_api.errors import ApiError
    from tranibor_api.services.assistant_delegations import agreement_of

    document = {"tools": [{"need": "orders", "operations": ["place_order"], "access": "write"}]}
    (found,) = agreement_of(document, {"needs": ["orders"]})
    assert found["access"] == "write"
    with pytest.raises(ApiError):
        agreement_of(document, {"needs": ["unknown"]})


async def test_an_optional_need_left_unbound_is_not_part_of_the_agreement(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    _write_manifest(offline, "0.1.0", extra_need=False, optional_need=True)
    use_plugin_supply(OfflineDirectory(offline))
    await _ready(client)
    person = await _traveller(client, app)

    asked = await person.post(f"{ME}/delegations", json=_agreement(agree_to=[]))
    assert asked.status_code == 409, asked.text
    assert asked.json()["agree_to"] == ["market_data"], "the unbound optional need offers no tool to agree to"
    both = _agreement(agree_to=["market_data", "bank_accounts"])
    with_it = await person.post(f"{ME}/delegations", json=both)
    assert with_it.status_code == 409, "agreeing to a need the task cannot read is not the agreement"
    granted = await _agree(person, expires_in_days=LONG)
    assert [n["need"] for n in granted["needs"]] == ["market_data"]
    passed = await _pass(at(9, 0))
    refusal = (await person.get(f"{TASKS}/poll_alert")).json()["last_refusal"]
    assert list(passed.values()) == ["poll:e1"], refusal


# ───────────────────────── a delegated read, offline ─────────────────────────


async def test_a_delegated_read_works_while_the_person_is_offline_and_is_journaled(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    await _forget_sign_in()  # the person is away: no sign-in token is left, only the delegation's

    started = await _pass(at(9, 0))
    assert list(started.values()) == ["poll:e1"], started
    (headers,) = _calls(markets)
    bearer = headers["authorization"].removeprefix("Bearer ")
    claims = claims_of(bearer)
    assert claims["sub"] == SUBJECT and claims["aud"] == AUDIENCE_OF_SOURCE, (
        "a token of the PERSON for the source"
    )
    assert claims["act"]["sub"] == f"assistant:{SLUG}"
    assert bearer != "markets-key"
    (read,) = await _reads()
    assert read.delegation_id == granted["id"] and read.need == "market_data"
    assert read.operation == "market_data__get_quote" and read.conversation_id is None

    audit = await client.get(f"{ORG}/assistants/{SLUG}/reads")
    assert audit.status_code == 200, audit.text
    assert [i["delegation_id"] for i in audit.json()["items"]] == [granted["id"]]
    # Each read exchanges again: one more call, one more line.
    markets.structured["get_quote"] = {"events": [{"id": "e2", "change_pct": 5}]}
    assert list((await _pass(at(9, 15))).values()) == ["poll:e2"]
    assert len(_calls(markets)) == 2 and len(await _reads()) == 2


async def test_without_a_delegation_the_scheduled_run_is_refused_and_reads_nothing(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    assert await _pass(at(9, 0)) == {}
    refused = (await person.get(f"{TASKS}/poll_alert")).json()["last_refusal"]
    assert "standing delegation" in refused and "/me/delegations" in refused
    assert _calls(markets) == [] and await _reads() == []


# ───────────────────────── the refusals ─────────────────────────


async def test_the_delegation_is_refused_after_its_expiry_by_the_clock(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=1)
    assert await _pass(at(9, 0)) == {}, "a day later it is expired (2030 against a grant of today)"
    assert "expired" in (await person.get(f"{TASKS}/poll_alert")).json()["last_refusal"]
    row = await _delegation(granted["id"])
    assert row.status == "suspended" and "expired" in row.suspended_reason
    assert _calls(markets) == [] and await _reads() == []


async def test_the_delegation_is_refused_after_revocation_and_the_token_is_killed(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    user_id, _ = await _user_id()
    name = f"user/{user_id}/delegation/{granted['id']}"
    offline_token = await _sealed(name)
    assert offline_token

    assert list((await _pass(at(9, 0))).values()) == ["poll:e1"]
    gone = await person.delete(f"{ME}/delegations/{granted['id']}")
    assert gone.status_code == 204, gone.text
    assert idp.revoked == [offline_token] and offline_token not in idp.refresh_tokens, (
        "revoked at the provider"
    )
    assert await _sealed(name) is None, "the sealed copy is deleted"
    markets.structured["get_quote"] = {"events": [{"id": "e9", "change_pct": 9}]}
    before = len(_calls(markets))
    assert await _pass(at(9, 15)) == {}
    assert "revoked" in (await person.get(f"{TASKS}/poll_alert")).json()["last_refusal"]
    assert len(_calls(markets)) == before, "the next delegated read reaches no source"
    assert (await person.get(f"{ME}/delegations")).json()["items"][0]["status"] == "revoked"


async def test_the_delegation_is_refused_when_the_person_leaves_the_audience(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)

    async def groups(value: list[str]) -> None:
        async with session_scope(orgs="*") as session:
            user = (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()
            user.groups = value

    await groups([])
    assert await _pass(at(9, 0)) == {}
    assert "audience" in (await _subscription()).last_refusal
    assert (await _delegation(granted["id"])).status == "suspended"
    assert _calls(markets) == []
    await groups([AUDIENCE])  # back in the audience: the same delegation serves again
    assert list((await _pass(at(9, 15))).values()) == ["poll:e1"]
    assert (await _delegation(granted["id"])).status == "active"


async def test_the_delegation_is_refused_when_the_person_is_no_longer_a_member(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import Membership
    from tranibor_api.db.session import session_scope

    await _ready(client)
    person = await _traveller(client, app)
    await _agree(person, expires_in_days=LONG)
    user_id, _ = await _user_id()
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Membership).where(Membership.user_id == user_id))
    assert await _pass(at(9, 0)) == {}
    assert _calls(markets) == []


async def test_the_delegation_is_refused_when_the_needs_of_the_task_changed(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    assert list((await _pass(at(9, 0))).values()) == ["poll:e1"]

    target = offline / "investment-assistant" / "0.2.0"
    shutil.copytree(offline / "investment-assistant" / "0.1.0", target)
    plugin = target / "plugin.yaml"
    plugin.write_text(plugin.read_text().replace("version: 0.1.0", "version: 0.2.0"))
    _write_manifest(offline, "0.2.0", extra_need=True)  # the task now also reads `news`
    upgraded = await client.post(f"{ORG}/plugins/investment-assistant/upgrade", json={"version": "0.2.0"})
    assert upgraded.status_code == 200, upgraded.text

    markets.structured["get_quote"] = {"events": [{"id": "e7", "change_pct": 8}]}
    before = len(_calls(markets))
    assert await _pass(at(9, 15)) == {}
    assert "changed" in (await person.get(f"{TASKS}/poll_alert")).json()["last_refusal"]
    assert len(_calls(markets)) == before
    assert (await _delegation(granted["id"])).status == "suspended"
    # A new agreement, to the new list, serves again.
    stale = await person.post(f"{ME}/delegations", json=_agreement())
    assert stale.status_code == 409 and stale.json()["agree_to"] == ["market_data", "news"]
    await _agree(person, agree_to=["market_data", "news"], expires_in_days=LONG)
    assert list((await _pass(at(9, 30))).values()) == ["poll:e7"]


# ───────────────────────── a write under a delegation ─────────────────────────


async def test_a_write_under_a_delegation_is_a_typed_refusal_that_reaches_no_source(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.db.models import AssistantInstallation, ConnectorOperation, Delegation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_delegations import DelegationRefused
    from tranibor_api.services.assistant_tasks import read_operation

    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    async with session_scope(orgs="*") as session:
        operation = (
            await session.execute(select(ConnectorOperation).where(ConnectorOperation.name == "get_quote"))
        ).scalar_one()
        operation.access = "write"  # the source's operation now changes something
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AssistantInstallation))).scalar_one()
        delegation = await session.get(Delegation, granted["id"])
        with pytest.raises(DelegationRefused) as refused:
            await read_operation(session, row, "market_data__get_quote", {}, delegation=delegation, now=at(9))
    assert refused.value.code == "write_under_delegation"
    assert "no conversation" in str(refused.value), "a task has no conversation to propose it in"
    assert _calls(markets) == [] and await _reads() == []
    assert await _pass(at(9, 0)) == {}
    assert "write_under_delegation" in (await person.get(f"{TASKS}/poll_alert")).json()["last_refusal"]


async def test_a_delegated_read_outside_the_agreement_is_refused(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.db.models import AssistantInstallation, Delegation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_delegations import DelegationRefused
    from tranibor_api.services.assistant_tasks import read_operation

    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AssistantInstallation))).scalar_one()
        delegation = await session.get(Delegation, granted["id"])
        with pytest.raises(DelegationRefused) as refused:  # `news` is bound, but not agreed to
            await read_operation(session, row, "news__search_news", {}, delegation=delegation, now=at(9))
    assert refused.value.code == "outside_agreement"


@pytest.mark.parametrize("drift", ["identity", "connector"])
async def test_a_need_bound_otherwise_than_when_the_person_agreed_suspends_the_delegation(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
    idp: FakeIdentityProvider,
    drift: str,
) -> None:
    """Security review S63-14: the agreement names the need, but the person agreed to read it AS THEM, at the
    source it was bound to. An administrator who re-binds it (to the connector's own identity, or to another
    source) must not make the standing token read there: a new agreement is needed, and nothing is called."""
    from tranibor_api.db.models import AssistantToolBinding, OrgConnector
    from tranibor_api.db.session import session_scope

    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    async with session_scope(orgs="*") as session:
        binding = (
            await session.execute(
                select(AssistantToolBinding).where(AssistantToolBinding.need == "market_data")
            )
        ).scalar_one()
        if drift == "identity":
            binding.identity = "service"
        else:
            other = (
                await session.execute(select(OrgConnector).where(OrgConnector.name == "news-feed"))
            ).scalar_one()
            binding.connector_id = other.id
    before = len(_calls(markets))
    assert await _pass(at(9, 0)) == {}
    assert "not bound as it was" in (await person.get(f"{TASKS}/poll_alert")).json()["last_refusal"]
    assert len(_calls(markets)) == before, "no source was called under any identity"
    assert (await _delegation(granted["id"])).status == "suspended"


async def test_a_delegated_read_of_an_operation_the_person_did_not_agree_to_is_refused(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.db.models import AssistantInstallation, AssistantToolBinding, Delegation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_delegations import DelegationRefused, guard_read

    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(AssistantInstallation))).scalar_one()
        binding = (
            await session.execute(
                select(AssistantToolBinding).where(AssistantToolBinding.need == "market_data")
            )
        ).scalar_one()
        delegation = await session.get(Delegation, granted["id"])
        assert delegation is not None
        with pytest.raises(DelegationRefused) as refused:
            await guard_read(
                session,
                delegation,
                row,
                need="market_data",
                access="read",
                binding=binding,
                operation="export_everything",
                now=at(9),
            )
    assert refused.value.code == "outside_agreement"


# ───────────────────────── another person, and erasure ─────────────────────────


async def test_another_person_never_sees_or_revokes_someones_delegation(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    await _member(client, "colleague@northwind.dev", [AUDIENCE])
    colleague = await _as(app, "colleague@northwind.dev")
    assert (await colleague.get(f"{ME}/delegations")).json()["items"] == []
    assert (await client.get(f"{ME}/delegations")).json()["items"] == [], "not even an administrator's"
    assert (await colleague.delete(f"{ME}/delegations/{granted['id']}")).status_code == 404
    assert (await client.delete(f"{ME}/delegations/{granted['id']}")).status_code == 404
    assert (await _delegation(granted["id"])).status == "active"


async def test_erasing_a_person_from_an_assistant_removes_their_delegations_and_tokens(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    user_id, _ = await _user_id()
    name = f"user/{user_id}/delegation/{granted['id']}"
    erased = await person.delete(f"{ME}/assistants/northwind/{SLUG}")
    assert erased.status_code == 200, erased.text
    assert erased.json()["others"]["delegations"] == 1
    assert (await person.get(f"{ME}/delegations")).json()["items"] == []
    assert await _sealed(name) is None and len(idp.revoked) == 1


# ───────────────────────── PostgreSQL: RLS ─────────────────────────


async def test_the_table_is_under_forced_rls_with_an_owner_only_policy() -> None:
    from tranibor_api.db.models import Delegation

    assert Delegation.__tablename__ == "delegations"
    migration = Path(__file__).parent.parent / "src/tranibor_api/migrations/versions"
    text = next(migration.glob("*delegations.py")).read_text()
    assert "FORCE ROW LEVEL SECURITY" in text and "AS RESTRICTIVE" in text
    assert "user_id = choregos_utilisateur_courant()" in text


@pytest.fixture
async def organisation_a(pg_app: Any) -> str:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = Organization(slug="a", name="A")
        session.add(organisation)
        await session.flush()
        return organisation.id


@without_postgres
async def test_another_person_never_reads_someones_delegation_on_postgresql(
    pg_app: Any, organisation_a: str
) -> None:
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import (
        AssistantInstallation,
        Delegation,
        Organization,
        User,
    )
    from tranibor_api.db.session import limit_to_organisations, name_the_user, session_scope

    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as http:
        await login(http, "admin@a.test")
        await login(http, "dev@a.test")
    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization).where(Organization.slug == "a"))).scalar_one()
        users = {u.email: u.id for u in (await session.execute(select(User))).scalars()}
        installation = AssistantInstallation(
            org_id=org.id,
            slug="x",
            plugin="p",
            plugin_version="1",
            manifest_digest="d",
            assistant_name="x",
            audience_groups=[],
            owner_groups=[],
        )
        session.add(installation)
        await session.flush()
        now = datetime.now(UTC)
        session.add(
            Delegation(
                org_id=org.id,
                installation_id=installation.id,
                user_id=users["dev@a.test"],
                task="t",
                needs=[],
                granted_at=now,
                expires_at=now,
                manifest_digest="d",
            )
        )
        org_id, installation_id = org.id, installation.id
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, users["admin@a.test"])
        assert (await session.execute(select(Delegation))).all() == [], "not even an administrator"
    async with session_scope(orgs=["a"]) as session:
        await name_the_user(session, users["dev@a.test"])
        assert len((await session.execute(select(Delegation))).all()) == 1
    async with session_scope() as session:  # no user named: nothing
        await limit_to_organisations(session, ["a"])
        assert (await session.execute(select(Delegation))).all() == []
    with pytest.raises(DBAPIError):  # nor writes one in someone else's name
        async with session_scope(orgs=["a"]) as session:
            await name_the_user(session, users["admin@a.test"])
            now = datetime.now(UTC)
            session.add(
                Delegation(
                    org_id=org_id,
                    installation_id=installation_id,
                    user_id=users["dev@a.test"],
                    task="u",
                    needs=[],
                    granted_at=now,
                    expires_at=now,
                    manifest_digest="d",
                )
            )
    async with session_scope(orgs="*") as session:
        assert len((await session.execute(select(Delegation))).all()) == 1, "the platform scope reads"


# ───────────────────────── the steps of a task's workflow, and the reminder (E3) ─────────────────────────


async def _task_run_tools(client: AsyncClient, server: str = "markets") -> tuple[str, dict[str, str], str]:
    """An agent step on the task's work item (the personal space's): tool route, headers, work item key. The
    agent names `server` in its `mcp_servers`: a connector, or a need of the installation as a plugin's
    assistant agent does."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    spec = {"mcp_servers": [{"connector": server, "tools": ["get_quote"]}]}
    made = await client.post(f"{ORG}/agents", json={"slug": "briefer", "display_name": "B", "spec": spec})
    assert made.status_code == 201, made.text
    async with session_scope(orgs="*") as session:
        item, slug = (
            await session.execute(
                select(WorkItem, Project.slug)
                .join(Project, Project.id == WorkItem.project_id)
                .where(Project.kind == "personal")
            )
        ).one()
        session.add(
            Run(
                id="run-task-step-1",
                work_item_id=item.id,
                project_id=item.project_id,
                stage_role="brief",
                status="running",
                agent_slug="briefer",
                agent_version=1,
            )
        )
        key = item.tracker_key
    token = mint_run_token("run-task-step-1", project_slug=slug, work_item_key=key, ttl_minutes=30)
    return (
        f"/api/v1/internal/runs/run-task-step-1/tools/{server}__get_quote",
        {"Authorization": f"Bearer {token}"},
        key,
    )


async def test_the_steps_of_a_delegated_task_read_as_the_person_and_are_journaled(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_delegations import DelegationRefused
    from tranibor_api.services.task_reads import refuse_write

    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=LONG)
    await _forget_sign_in()
    assert list((await _pass(at(9, 0))).values()) == ["poll:e1"]
    route, headers, key = await _task_run_tools(client)
    before = len(_calls(markets))

    answer = await client.post(route, headers=headers, json={})
    assert answer.status_code == 200 and answer.json()["status_code"] == 200, answer.text
    sent = _calls(markets)[before:]
    assert len(sent) == 1
    claims = claims_of(sent[0]["authorization"].removeprefix("Bearer "))
    assert claims["sub"] == SUBJECT and claims["aud"] == AUDIENCE_OF_SOURCE, "the step read as the PERSON"
    lines = [r for r in await _reads() if r.work_item_key]
    # The poll's own line (it names the work item it started) and the step's.
    assert [(r.work_item_key, r.delegation_id, r.need) for r in lines] == [
        (key, granted["id"], "market_data")
    ] * 2

    # A write by a step of a delegated task is refused, typed (a task has no conversation to confirm it in).
    async with session_scope(orgs="*") as session:
        run = await session.get(Run, "run-task-step-1")
        assert run is not None
        with pytest.raises(DelegationRefused) as write:
            await refuse_write(session, run)
    assert write.value.code == "write_under_delegation"

    # Revoked: the next read of the step is refused, typed, and reaches no source.
    assert (await person.delete(f"{ME}/delegations/{granted['id']}")).status_code == 204
    before = len(_calls(markets))
    refused = await client.post(route, headers=headers, json={})
    assert refused.json()["status_code"] == 403 and "revoked" in refused.text, refused.text
    assert len(_calls(markets)) == before


async def test_an_on_demand_step_reads_as_the_person_who_started_it_and_is_still_journaled(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    # On demand is the session's identity (ADR 0137 point 2): a need bound in `user_exchange` reads as the
    # person, from the token sealed at their sign-in, as their conversation does.
    await _ready(client)
    person = await _traveller(client, app)
    assert (await person.post(f"{TASKS}/plain_brief/run")).status_code == 201
    route, headers, key = await _task_run_tools(client)
    answer = await client.post(route, headers=headers, json={})
    assert answer.json()["status_code"] == 200, answer.text
    (call,) = _calls(markets)
    claims = claims_of(call["authorization"].removeprefix("Bearer "))
    assert claims["sub"] == SUBJECT and claims["aud"] == AUDIENCE_OF_SOURCE, "the PERSON, not markets-key"
    (line,) = await _reads()
    assert line.work_item_key == key and line.delegation_id is None and line.conversation_id is None


async def test_an_on_demand_step_never_reads_under_the_connector_s_account(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    # The person's sign-in token is gone: the read is refused, typed, and the source never sees markets-key.
    await _ready(client)
    person = await _traveller(client, app)
    assert (await person.post(f"{TASKS}/plain_brief/run")).status_code == 201
    await _forget_sign_in()
    route, headers, _ = await _task_run_tools(client)
    answer = await client.post(route, headers=headers, json={})
    assert answer.json()["status_code"] != 200, answer.text
    assert all(c["authorization"] != "Bearer markets-key" for c in _calls(markets))


async def test_a_task_step_whose_agent_names_a_need_is_offered_the_need_s_tools(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    # A plugin's assistant agent names its NEEDS (`connector: market_data`), not a connector: a step of a task
    # is offered `market_data__get_quote` through the bound connector, as a conversation is.
    await _ready(client)
    person = await _traveller(client, app)
    assert (await person.post(f"{TASKS}/plain_brief/run")).status_code == 201
    route, headers, _ = await _task_run_tools(client, server="market_data")
    listed = await client.get("/api/v1/internal/runs/run-task-step-1/tools", headers=headers)
    assert listed.status_code == 200, listed.text
    assert "market_data__get_quote" in {t["name"] for t in listed.json()["tools"]}
    answer = await client.post(route, headers=headers, json={})
    assert answer.status_code == 200 and answer.json()["status_code"] == 200, answer.text
    (call,) = _calls(markets)
    assert claims_of(call["authorization"].removeprefix("Bearer "))["sub"] == SUBJECT


async def test_the_person_is_reminded_once_before_the_delegation_ends(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    from datetime import timedelta

    from tranibor_adapters.fakes.notify import FakeNotifier
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_delegations import remind_expiring
    from tranibor_api.services.task_delivery import set_notifier_factory

    await _ready(client)
    person = await _traveller(client, app)
    granted = await _agree(person, expires_in_days=10)
    notifier = FakeNotifier()
    set_notifier_factory(lambda row, channel: notifier if channel == "email" else None)
    start = datetime.now(UTC)

    async def remind(days: float) -> int:
        async with session_scope(orgs="*") as session:
            return await remind_expiring(session, start + timedelta(days=days))

    try:
        assert await remind(2) == 0, "eight days are left: more than the seven of the default"
        assert notifier.sent == []
        assert await remind(4) == 1, "six days are left"
        ((to, message),) = notifier.sent
        assert to == EMAIL and "poll_alert" in message.title and "ends" in message.title
        assert await remind(5) == 0, "told once"
        assert (await _delegation(granted["id"])).reminded_at is not None
        assert (await person.get(f"{ME}/delegations")).json()["items"][0]["reminded_at"] is not None

        # An ended delegation is not reminded of; the installation may widen the window.
        again = await _agree(person, expires_in_days=10)
        assert await remind(11) == 0, "already ended"
        patched = await client.patch(
            f"{ORG}/assistants/{SLUG}",
            json={"policy_overrides": {"delegation": {"max_days": LONG, "remind_days": 30}}},
        )
        assert patched.status_code == 200, patched.text
        assert await remind(0) == 1, "ten days left, within the thirty the installation asks for"
        assert again["id"] != granted["id"] and len(notifier.sent) == 2
    finally:
        set_notifier_factory(None)


# ──────────────────── the offline token consented at the provider (2026-12-19) ────────────────────

#: The person's subject at a provider like Keycloak (a development sign-in's `dev|…` never answers a consent).
KC_SUBJECT = "kc-traveller"
SESSION = "tranibor_session"
HANDSHAKE = "tranibor_oidc"


@pytest.fixture
def keycloak(monkeypatch: pytest.MonkeyPatch, idp: FakeIdentityProvider) -> Iterator[FakeIdentityProvider]:
    """The instance's provider is the fake one, behaving as Keycloak 26 did in production on 2026-12-19: it
    refuses an offline token by exchange, and a person's offline tokens share one offline session."""
    from tranibor_adapters.fakes import identity_provider as fake
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_OIDC_ISSUER", fake.ISSUER)
    monkeypatch.setenv("TRANIBOR_OIDC_AUTHORIZATION_ENDPOINT", fake.AUTHORIZATION_ENDPOINT)
    monkeypatch.setenv("TRANIBOR_OIDC_TOKEN_ENDPOINT", fake.ENDPOINT)
    monkeypatch.setenv("TRANIBOR_OIDC_USERINFO_ENDPOINT", fake.USERINFO_ENDPOINT)
    reset_settings_cache()
    idp.refuse_offline_exchange = True
    idp.shared_offline_session = True
    idp.people[KC_SUBJECT] = {"email": EMAIL, "name": "Traveller", "email_verified": True}
    idp.signed_in = KC_SUBJECT
    yield idp
    reset_settings_cache()


async def _bound_to_the_provider() -> None:
    """The person's account is bound to their subject at the provider, as an OIDC sign-in leaves it."""
    from tranibor_adapters.fakes.identity_provider import ISSUER
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()
        user.oidc_sub, user.oidc_issuer = KC_SUBJECT, ISSUER


async def _consent_url(person: AsyncClient) -> str:
    refused = await person.post(f"{ME}/delegations", json=_agreement(expires_in_days=LONG))
    assert refused.status_code == 409, refused.text
    problem = refused.json()
    assert problem["code"] == "offline_consent_required", problem
    url: str = problem["consent_url"]
    assert url.startswith("/api/v1/auth/login?consent=") and url in problem["detail"]
    return url


async def _at_the_provider(person: AsyncClient, url: str, idp: FakeIdentityProvider) -> dict[str, str]:
    """The browser: the console's sign-in, then the provider, which sends it back with a code."""
    import httpx
    from tranibor_adapters.fakes.identity_provider import AUTHORIZATION_ENDPOINT

    start = await person.get(url)
    assert start.status_code == 307, start.text
    location = start.headers["location"]
    assert location.startswith(f"{AUTHORIZATION_ENDPOINT}?"), location
    back = idp.respond(httpx.Request("GET", location))
    query = parse_qs(urlparse(back.headers["location"]).query)
    return {k: v[0] for k, v in query.items()}


async def _callback(person: AsyncClient, answer: dict[str, str], idp: FakeIdentityProvider) -> Any:
    """The provider's redirect reaches the callback, which exchanges the code with the provider."""
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="fake-idp.test").mock(side_effect=idp.respond)
        return await person.get("/api/v1/auth/callback", params=answer)


def _outcome(response: Any) -> dict[str, str]:
    assert response.status_code == 307, response.text
    target = urlparse(response.headers["location"])
    assert target.path == f"/assistants/northwind/{SLUG}", "back to the assistant's tasks"
    return {k: v[0] for k, v in parse_qs(target.query).items()}


async def test_against_keycloak_the_offline_token_is_consented_at_the_provider_and_reads_while_away(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, keycloak: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    await _bound_to_the_provider()
    user_id, _ = await _user_id()
    url = await _consent_url(person)
    assert keycloak.offline_tokens == set() and (await person.get(f"{ME}/delegations")).json()["items"] == []
    session_before = person.cookies.get(SESSION)
    sign_in_token = await _sealed(f"user/{user_id}/oidc_refresh")
    assert sign_in_token == SIGN_IN_REFRESH

    answer = await _at_the_provider(person, url, keycloak)
    (asked,) = keycloak.authorizations
    assert set(asked["scope"].split()) >= {"openid", "email", "offline_access"}, "offline_access is asked"
    assert asked["redirect_uri"].endswith("/api/v1/auth/callback"), "the one redirect URI the provider knows"
    done = await _callback(person, answer, keycloak)
    assert _outcome(done) == {"tab": "Tasks", "delegation": "agreed", "task": "poll_alert"}

    # The person's session is not touched: no new cookie, the same session, the same sealed sign-in token.
    assert SESSION not in done.headers.get("set-cookie", "")
    assert person.cookies.get(SESSION) == session_before
    assert (await person.get(ME)).json()["email"] == EMAIL
    assert await _sealed(f"user/{user_id}/oidc_refresh") == sign_in_token
    (granted,) = (await person.get(f"{ME}/delegations")).json()["items"]
    assert granted["status"] == "active" and granted["task"] == "poll_alert"
    sealed = await _sealed(f"user/{user_id}/delegation/{granted['id']}")
    assert sealed in keycloak.offline_tokens and claims_of(sealed or "")["typ"] == "Offline"

    # Away: the sign-in token is gone, the consented offline token reads as the person.
    await _forget_sign_in()
    assert list((await _pass(at(9, 0))).values()) == ["poll:e1"]
    (headers,) = _calls(markets)
    claims = claims_of(headers["authorization"].removeprefix("Bearer "))
    assert claims["sub"] == KC_SUBJECT and claims["aud"] == AUDIENCE_OF_SOURCE


async def test_a_consent_answered_by_another_person_at_the_provider_agrees_to_nothing(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, keycloak: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    await _bound_to_the_provider()
    url = await _consent_url(person)
    keycloak.people["kc-someone-else"] = {"email": "someone@northwind.dev"}
    keycloak.signed_in = "kc-someone-else"
    session_before = person.cookies.get(SESSION)

    done = await _callback(person, await _at_the_provider(person, url, keycloak), keycloak)
    outcome = _outcome(done)
    assert outcome["delegation"] == "refused" and "another person" in outcome["reason"], outcome
    assert (await person.get(f"{ME}/delegations")).json()["items"] == []
    assert person.cookies.get(SESSION) == session_before
    assert (await person.get(ME)).json()["email"] == EMAIL, "still the person's own session"


async def test_a_consent_without_an_offline_token_or_without_the_provider_s_answer_agrees_to_nothing(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, keycloak: FakeIdentityProvider
) -> None:
    await _ready(client)
    person = await _traveller(client, app)
    await _bound_to_the_provider()
    url = await _consent_url(person)

    keycloak.offline_scope_granted = False  # `offline_access` is not a scope the client may be granted
    outcome = _outcome(await _callback(person, await _at_the_provider(person, url, keycloak), keycloak))
    assert outcome["delegation"] == "refused" and "did not issue an offline token" in outcome["reason"]
    assert keycloak.offline_tokens == set()

    keycloak.signed_in = None  # the provider answers with an error, not a code
    outcome = _outcome(await _callback(person, await _at_the_provider(person, url, keycloak), keycloak))
    assert outcome["delegation"] == "refused" and "login_required" in outcome["reason"], outcome
    assert (await person.get(f"{ME}/delegations")).json()["items"] == []


async def test_a_consent_link_serves_its_own_session_only_and_a_forged_or_expired_one_is_refused(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, keycloak: FakeIdentityProvider
) -> None:
    import time

    from tranibor_api.security import sign_session
    from tranibor_api.services.assistant_delegations import CONSENT_PURPOSE, read_consent_ticket

    await _ready(client)
    person = await _traveller(client, app)
    await _bound_to_the_provider()
    url = await _consent_url(person)
    ticket = parse_qs(urlparse(url).query)["consent"][0]

    await _member(client, "colleague@northwind.dev", [AUDIENCE])
    colleague = await _as(app, "colleague@northwind.dev")
    assert (await colleague.get(url)).status_code == 401, "another person's session cannot answer it"
    assert (await person.get(f"{url}x")).status_code == 401, "a forged link"
    pending = read_consent_ticket(ticket)
    assert pending is not None
    stale = sign_session(pending.claims() | {"exp": int(time.time()) - 1}, purpose=CONSENT_PURPOSE)
    assert (await person.get("/api/v1/auth/login", params={"consent": stale})).status_code == 401, "expired"
    assert keycloak.authorizations == []

    answer = await _at_the_provider(person, url, keycloak)
    forged = await _callback(person, {**answer, "state": answer["state"] + "x"}, keycloak)
    assert forged.status_code == 401
    expired_state = sign_session(
        {"n": "n", "r": "/", "exp": int(time.time()) - 1, "d": pending.claims()}, purpose="oidc-state"
    )
    assert (await _callback(person, {**answer, "state": expired_state}, keycloak)).status_code == 401
    assert (await person.get(f"{ME}/delegations")).json()["items"] == []


async def test_a_consent_serves_once(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, keycloak: FakeIdentityProvider
) -> None:
    import httpx

    await _ready(client)
    person = await _traveller(client, app)
    await _bound_to_the_provider()
    url = await _consent_url(person)
    start = await person.get(url)
    handshake = person.cookies.get(HANDSHAKE)
    location = start.headers["location"]
    answer = {
        k: v[0]
        for k, v in parse_qs(
            urlparse(keycloak.respond(httpx.Request("GET", location)).headers["location"]).query
        ).items()
    }
    assert _outcome(await _callback(person, answer, keycloak))["delegation"] == "agreed"

    # Replayed as is: the handshake cookie went with the first answer.
    assert (await _callback(person, answer, keycloak)).status_code == 401
    # Replayed with a copy of the handshake cookie and a new code for the same state: the consent was used.
    again = {
        k: v[0]
        for k, v in parse_qs(
            urlparse(keycloak.respond(httpx.Request("GET", location)).headers["location"]).query
        ).items()
    }
    replayer = AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"cookie": f"{SESSION}={person.cookies.get(SESSION)}; {HANDSHAKE}={handshake}"},
    )
    outcome = _outcome(await _callback(replayer, again, keycloak))
    assert outcome["delegation"] == "refused" and "serves once" in outcome["reason"], outcome
    assert len((await person.get(f"{ME}/delegations")).json()["items"]) == 1


async def test_a_new_agreement_does_not_revoke_the_offline_session_the_new_token_shares(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any, idp: FakeIdentityProvider
) -> None:
    # A provider that issues offline tokens by exchange, but keeps one offline session per person, as Keycloak
    # does: revoking the replaced delegation's token there would end the new one.
    idp.shared_offline_session = True
    await _ready(client)
    person = await _traveller(client, app)
    first = await _agree(person, expires_in_days=LONG)
    second = await _agree(person, expires_in_days=LONG)
    user_id, _ = await _user_id()
    assert (await _delegation(first["id"])).status == "revoked"
    assert await _sealed(f"user/{user_id}/delegation/{first['id']}") is None, "the sealed copy is deleted"
    assert idp.revoked == [], "the provider is not told: the new delegation shares the offline session"

    await _forget_sign_in()
    assert list((await _pass(at(9, 0))).values()) == ["poll:e1"], "the new delegation still reads"

    kept = await _sealed(f"user/{user_id}/delegation/{second['id']}")
    assert (await person.delete(f"{ME}/delegations/{second['id']}")).status_code == 204
    assert idp.revoked == [kept], "the last one held: the provider ends the offline session"
    assert idp.offline_tokens == set()


async def test_a_task_s_delegation_ends_at_the_identity_provider_s_bound_too(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,
    markets: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import reset_settings_cache

    await _ready(client)
    person = await _traveller(client, app)
    monkeypatch.setenv("TRANIBOR_OFFLINE_SESSION_MAX_DAYS", "20")
    reset_settings_cache()
    try:
        granted = await _agree(person, expires_in_days=60)
    finally:
        monkeypatch.delenv("TRANIBOR_OFFLINE_SESSION_MAX_DAYS")
        reset_settings_cache()
    row = await _delegation(granted["id"])
    assert (row.expires_at - row.granted_at).days == 20
