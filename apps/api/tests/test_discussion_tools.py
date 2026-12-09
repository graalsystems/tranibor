# SPDX-License-Identifier: Apache-2.0
"""What a discussion's turn is offered: the bound knowledge, the web and the bound MCP needs (S63-89).

Proven live on dev (2026-12-03): the house assistant Ask listed only the platform readers, the memory and the
proposals; no `knowledge_search` although "What Ask can read" said three bases were searched, no `web_search`
although its agent names it; and on prod an assistant whose needs were bound said their tools were "not
available in this conversation" while its tasks used them. Three causes, each tested here at the level that
failed (the tools the model is sent at a turn, and the readiness an administrator reads):

- Ask's manifest never declared `knowledge: [{reach: person}]` (S63-71 shipped the platform side only), and
  the administrators' page said `searched_by_ask` for every base anyway;
- a discussion runs in the person's personal space, which no administrator ever selects on a
  `selected_projects` connector: the broker dropped a bound need's connector there (#2671), as it did for the
  installation's task steps, which run in the subscriber's personal space (`test_task_need_reach`);
- `web_search` is refused for a personal space when the backend does not declare it reuses no query (the
  space has no policy of its own), with nothing saying so.

These tests drive the real plugins: `plugins/ask` of this repository and the investment-assistant fixture.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_genericity import AUDIENCE, TOOLS, _served
from .kits.assistant_install import FIXTURE as INVESTMENT
from .kits.assistant_install import ORG, _bind, _install, _member, _plugin, _type_keeps_under_approval
from .kits.assistant_rights import ME, _as
from .kits.assistant_rights import OPEN as OPEN_INVESTMENT
from .test_agent_hosted_sessions import REF as HOSTED_REF
from .test_agent_hosted_sessions import registry  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_runner_tokens import INTERNAL, _turn_state, _turn_token, runner_http  # noqa: F401
from .test_network_policy_api import CEILING_URL

ASK = Path(__file__).resolve().parents[3] / "plugins" / "ask"
ADMIN = "admin@northwind.dev"
MEMBER = "member@northwind.dev"
READER = "reader@northwind.dev"
ISIN = "FR0000120271"
ZERO = {"query_retention_days": 0, "query_reuse": False, "terms_ref": "contract BRAVE-2026-07, §4"}


# What an administrator reading a warning in the console cannot act on: a story id of this repository's plan,
# the platform's internal nouns for an assistant, and a manifest snippet.
JARGON = ("S63-", "the installation", "the agent", "reach: person", "knowledge: [")


def _plain(message: str) -> None:
    """A console warning speaks of the assistant and the person, not of the plan or the manifest."""
    found = [word for word in JARGON if word in message]
    assert not found, f"the console shows {found}: {message}"


def _version(plugin: Path) -> str:
    return str(yaml.safe_load((plugin / "plugin.yaml").read_text(encoding="utf-8"))["metadata"]["version"])


def _supply(root: Path) -> None:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    use_plugin_supply(OfflineDirectory(root))


@pytest.fixture
def plugins(tmp_path: Path) -> Iterator[Path]:
    """The offline directory: this repository's `ask` and the investment assistant, as shipped."""
    from tranibor_api.services.plugin_supply import use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(ASK, root / "ask" / _version(ASK))
    shutil.copytree(INVESTMENT, root / "investment-assistant" / "0.1.0")
    _supply(root)
    yield root
    use_plugin_supply(None)


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """One fake MCP server behind the investment assistant's two connectors."""
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(t) for t in TOOLS], token="feed-key")
    server.structured["get_quote"] = {
        "price": 61.4,
        "as_of": "2026-11-10T16:30:00Z",
        "source": "fake-exchange",
    }
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    monkeypatch.setenv("CONNECTOR_TEST_FEED_KEY", "feed-key")
    yield server


@pytest.fixture
def search(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.web_search import FakeSearchBackend

    fake = FakeSearchBackend()
    monkeypatch.setattr(tranibor_adapters, "FAKE_WEB_SEARCH", fake)
    monkeypatch.setenv("CONNECTOR_TEST_SEARCH_KEY", "search-key")
    yield fake


def _offered(upstream: Upstream, request: int = 0) -> set[str]:
    (_, sent) = upstream.model.requests[request]
    return {tool["function"]["name"] for tool in sent.get("tools") or []}


async def _readiness(client: AsyncClient, slug: str) -> dict[str, Any]:
    found = await client.get(f"{ORG}/assistants/{slug}/readiness")
    assert found.status_code == 200, found.text
    return dict(found.json())


# ───────────────────────────── MCP needs ─────────────────────────────


async def _investment(client: AsyncClient, *, selected: bool) -> None:
    """The investment assistant installed, its two required needs bound to connectors that are
    `selected_projects` (turned on for the team project `billing-api` only) when `selected`."""
    await _member(client, READER, [AUDIENCE])
    await _plugin(client)
    for name in ("news-feed", "markets"):
        await _served(client, name)
        if selected:
            restricted = await client.patch(
                f"{ORG}/connectors/{name}", json={"availability": "selected_projects"}
            )
            assert restricted.status_code == 200, restricted.text
    installed = await _install(client, audience_groups=[AUDIENCE])
    assert installed.status_code == 201, installed.text
    await _bind(client, "news", "news-feed")
    assert (await _bind(client, "market_data", "markets")).json()["status"] == "ready"


async def test_a_need_bound_to_a_selected_projects_connector_is_offered_in_a_discussion(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, sources: Any
) -> None:
    await _investment(client, selected=True)
    readiness = await _readiness(client, "investment-assistant")
    assert (readiness["status"], readiness["items"], readiness["warnings"]) == ("ready", [], []), (
        "a bound `selected_projects` connector reaches every discussion: no `need_unreachable` warning"
    )

    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.call("market_data__get_quote", {"isin": ISIN}).say(
        "61.4 as of 2026-11-10 [fake-exchange]."
    )
    turn = await reader.post(
        f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "How is it?"}
    )
    assert turn.status_code == 200, turn.text

    offered = _offered(upstream)
    # The personal space the discussion runs in is not among the connectors' selected projects: the binding
    # the administrator made while they were restricted is what reaches them (`lifts_availability`); a task
    # step of the installation, in the subscriber's personal space, is lifted the same way
    # (`test_task_need_reach`).
    assert {"market_data__get_quote", "market_data__get_history", "news__search_news"} <= offered, offered
    assert not any(n.startswith(("brokerage__", "bank_accounts__", "orders__")) for n in offered), (
        "an optional need left unbound offers nothing"
    )
    assert sources.calls == [("get_quote", {"isin": ISIN})], "the call reached the source"
    assert "61.4" in turn.json()["output_text"]

    # Only the installation's binding reaches it (#2758): anything else in the same personal space, a run or
    # an agent naming the connector itself, still reads `selected_projects` and is offered nothing.
    from tranibor_api.db.models import Project, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tools_of_selection

    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == READER))).scalar_one()
        space = (
            await session.execute(
                select(Project).where(Project.kind == "personal", Project.owner_user_id == user.id)
            )
        ).scalar_one()
        assert await tools_of_selection(session, {"markets": ["*"]}, space) == {}
        bound = await tools_of_selection(session, {"markets": ["*"]}, space, bound=frozenset({"markets"}))
        assert {t.operation.name for t in bound.values()} >= {"get_quote"}


async def test_an_unbound_need_is_absent_and_the_readiness_says_so(
    client: AsyncClient, org: str, app: Any, plugins: Path, sources: Any
) -> None:
    await _member(client, READER, [AUDIENCE])
    await _plugin(client)
    await _served(client, "news-feed")
    assert (await _install(client, audience_groups=[AUDIENCE])).status_code == 201
    await _bind(client, "news", "news-feed")
    readiness = await _readiness(client, "investment-assistant")
    assert readiness["status"] == "incomplete"
    assert [(i["kind"], i["need"]) for i in readiness["items"]] == [("need_unbound", "market_data")]
    reader = await _as(app, READER)
    refused = await reader.post(OPEN_INVESTMENT, json={})
    assert refused.status_code == 409, "no discussion offers a required need that is not bound"


def _news_optional(plugins: Path) -> None:
    """The investment assistant of the offline directory with its `news` need optional."""
    manifest = plugins / "investment-assistant" / "0.1.0" / "assistants" / "investment-assistant.yaml"
    text = manifest.read_text(encoding="utf-8")
    news = (
        "{ need: news, operations: [search_news, get_article], access: read, identity: service, "
        "required: true }"
    )
    assert news in text
    manifest.write_text(
        text.replace(news, news.replace("required: true", "required: false")), encoding="utf-8"
    )


async def test_a_forbidden_operation_of_an_optional_need_is_a_warning_and_is_not_offered(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, sources: Any
) -> None:
    """The required case (`need_closed` holds the installation back) is `test_assistant_readiness_reach`'s;
    here the warning and the turn agree."""
    _news_optional(plugins)
    await _investment(client, selected=False)
    closed = await client.patch(
        f"{ORG}/connectors/news-feed/operations/get_article", json={"policy": "forbidden"}
    )
    assert closed.status_code == 200, closed.text
    readiness = await _readiness(client, "investment-assistant")
    assert (readiness["status"], readiness["items"]) == ("ready", []), "an optional need never holds it back"
    (warning,) = readiness["warnings"]
    assert (warning["kind"], warning["need"], warning["fix_by"]) == ("need_closed", "news", "org_admin")
    assert "`get_article` (forbidden)" in warning["message"] and "`news-feed`" in warning["message"]

    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.say("Nothing to read.")
    turn = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "News?"})
    assert turn.status_code == 200, turn.text
    offered = _offered(upstream)
    assert "news__search_news" in offered and "news__get_article" not in offered


async def test_a_read_its_connector_type_keeps_under_approval_is_a_warning_and_is_not_offered(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    sources: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The organisation leaves `get_article` `allowed`, but the connector's type declares it never below
    `approval` (`connectors.human_floor`): the turn is not offered it, and the readiness says so rather than
    nothing. The required case is `test_assistant_readiness_reach`'s."""
    _news_optional(plugins)
    await _investment(client, selected=False)
    _type_keeps_under_approval(monkeypatch, "get_article")
    readiness = await _readiness(client, "investment-assistant")
    assert (readiness["status"], readiness["items"]) == ("ready", []), "an optional need never holds it back"
    (warning,) = readiness["warnings"]
    assert (warning["kind"], warning["need"]) == ("need_closed", "news")
    assert "`get_article` (under approval)" in warning["message"], warning["message"]

    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.say("Nothing to read.")
    turn = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "News?"})
    assert turn.status_code == 200, turn.text
    offered = _offered(upstream)
    assert "news__search_news" in offered and "news__get_article" not in offered


def _orders_governed_by_service(plugins: Path) -> None:
    """The investment assistant of the offline directory with its `orders` write made under the connector's
    own identity, approved in the console: what a discussion proposes as a governed action."""
    manifest = plugins / "investment-assistant" / "0.1.0" / "assistants" / "investment-assistant.yaml"
    text = manifest.read_text(encoding="utf-8")
    orders = "access: write, identity: user_consent,\n      approval: console"
    assert orders in text
    manifest.write_text(text.replace(orders, orders.replace("user_consent", "service")), encoding="utf-8")


async def test_a_governed_write_a_discussion_cannot_propose_is_named_by_the_readiness(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, sources: Any
) -> None:
    """The binding lifts `selected_projects` for a need's reads, not for a write governed in the console
    under the connector's identity: that write is an action of the person's space, proposed only where the
    space reaches the connector (`conversation_actions.governed_proposable`). The readiness names who is left
    out, and the warning goes once the connector is turned on for their space."""
    from tranibor_api.db.models import OrgConnector, Project, User
    from tranibor_api.db.models.connectors import OrgConnectorProject
    from tranibor_api.db.session import session_scope

    from .kits.assistant_install import _connector

    _orders_governed_by_service(plugins)
    await _investment(client, selected=True)
    await _connector("broker", ("place_order",), access="write")
    restricted = await client.patch(f"{ORG}/connectors/broker", json={"availability": "selected_projects"})
    assert restricted.status_code == 200, restricted.text
    bound = await client.put(
        f"{ORG}/assistants/investment-assistant/bindings/orders", json={"connector": "broker"}
    )
    assert bound.status_code == 200, bound.text

    readiness = await _readiness(client, "investment-assistant")
    assert (readiness["status"], readiness["items"]) == ("ready", []), "a warning never holds it back"
    (warning,) = readiness["warnings"]
    assert (warning["kind"], warning["need"], warning["fix_by"]) == (
        "need_unreachable",
        "orders",
        "org_admin",
    )
    assert "1 member(s) of the audience have no personal space yet" in warning["message"], warning["message"]
    assert "do not propose them" in warning["message"]
    assert warning["rebind"] is False, "binding a governed write again does not let a discussion propose it"
    _plain(warning["message"])

    reader = await _as(app, READER)
    assert (await reader.post(OPEN_INVESTMENT, json={})).status_code == 201
    (warning,) = (await _readiness(client, "investment-assistant"))["warnings"]
    assert f"not turned on for the personal space of {READER}" in warning["message"], warning["message"]

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == READER))).scalar_one()
        space = (
            await session.execute(
                select(Project).where(Project.kind == "personal", Project.owner_user_id == user.id)
            )
        ).scalar_one()
        broker = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "broker"))
        ).scalar_one()
        session.add(OrgConnectorProject(org_id=broker.org_id, connector_id=broker.id, project_id=space.id))
    assert (await _readiness(client, "investment-assistant"))["warnings"] == []


async def test_only_an_administrator_binds_a_need_to_a_selected_projects_connector(
    client: AsyncClient, org: str, app: Any, plugins: Path
) -> None:
    """The binding reaches a `selected_projects` connector from every discussion of the audience: lifting the
    restriction is the administrator's gesture (SET_AVAILABILITY, ADR 0074), not the owner groups'."""
    from .kits.assistant_install import NEWS, _connector

    owners = "investment-owners"
    await _member(client, MEMBER, [owners])
    await _plugin(client)
    await _connector("news-feed", NEWS)
    await _connector("restricted-feed", NEWS)
    restricted = await client.patch(
        f"{ORG}/connectors/restricted-feed", json={"availability": "selected_projects"}
    )
    assert restricted.status_code == 200, restricted.text
    assert (await _install(client, owner_groups=[owners])).status_code == 201

    owner = await _as(app, MEMBER)
    refused = await _bind(owner, "news", "restricted-feed")
    assert refused.status_code == 403, refused.text
    assert "only the administrator of northwind binds it" in refused.text, refused.text
    assert (await _bind(owner, "news", "news-feed")).status_code == 200, "a connector open to every project"
    off = await owner.put(
        f"{ORG}/assistants/investment-assistant/bindings/brokerage",
        json={"connector": "restricted-feed", "enabled": False},
    )
    assert off.status_code == 200, "an optional need switched off reaches nothing: the owners' to do"
    assert (await _bind(client, "news", "restricted-feed")).status_code == 200, "the administrator binds it"


async def _lifts(need: str) -> bool:
    from tranibor_api.db.models import AssistantToolBinding
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        binding = (
            await session.execute(select(AssistantToolBinding).where(AssistantToolBinding.need == need))
        ).scalar_one()
        return bool(binding.lifts_availability)


async def test_a_binding_made_before_the_lift_was_recorded_is_given_its_connector_again(
    client: AsyncClient, org: str, app: Any, plugins: Path, sources: Any
) -> None:
    """The prod case: both needs were bound while their connectors were already `selected_projects`, before
    S63-89 added `lifts_availability` (the migration leaves every existing row false). The warning must not
    claim the connector was restricted after the binding, and the administrator's fix is to bind the need to
    the same connector again, which is what the console's button sends."""
    from tranibor_api.db.models import AssistantToolBinding
    from tranibor_api.db.session import session_scope

    await _investment(client, selected=True)
    async with session_scope(orgs="*") as session:
        for binding in (await session.execute(select(AssistantToolBinding))).scalars():
            binding.lifts_availability = False  # what migration `8e4a2c6f1b97` leaves on an existing row

    reader = await _as(app, READER)
    assert (await reader.post(OPEN_INVESTMENT, json={})).status_code == 201
    warnings = (await _readiness(client, "investment-assistant"))["warnings"]
    assert sorted((w["kind"], w["need"], w["rebind"]) for w in warnings) == [
        ("need_unreachable", "market_data", True),
        ("need_unreachable", "news", True),
    ]
    assert all("restricted to selected projects after" not in w["message"] for w in warnings), warnings
    for w in warnings:
        _plain(w["message"])

    # The console's "give the connector" gesture: the same connector, approval and switch, sent again.
    for need, connector in (("news", "news-feed"), ("market_data", "markets")):
        again = await client.put(
            f"{ORG}/assistants/investment-assistant/bindings/{need}",
            json={"connector": connector, "enabled": True, "approval": None},
        )
        assert again.status_code == 200, again.text
        assert await _lifts(need)
    assert (await _readiness(client, "investment-assistant"))["warnings"] == []


async def test_an_owner_keeps_editing_a_need_the_administrator_bound_to_a_restricted_connector(
    client: AsyncClient, org: str, app: Any, plugins: Path, sources: Any
) -> None:
    """Raising an approval and switching an optional need off and on are the owners' (S63-10): an owner who
    saves again the connector an administrator bound while it was restricted keeps the lift, and one who saves
    again a binding that does not lift keeps it not lifting. Only a new lift is the administrator's."""
    from .kits.assistant_install import _connector

    owners = "investment-owners"
    _orders_governed_by_service(plugins)
    await _member(client, MEMBER, [owners])
    await _plugin(client)
    for name in ("news-feed", "markets"):
        await _served(client, name)
    await _connector("broker", ("place_order",), access="write")
    await _connector("positions", ("list_positions",), identity_modes=["user_consent"])
    await _connector("other-broker", ("place_order",), access="write")
    for name in ("broker", "positions", "other-broker"):
        restricted = await client.patch(
            f"{ORG}/connectors/{name}", json={"availability": "selected_projects"}
        )
        assert restricted.status_code == 200, restricted.text
    assert (await _install(client, owner_groups=[owners])).status_code == 201
    await _bind(client, "market_data", "markets")
    for need, connector in (("orders", "broker"), ("brokerage", "positions")):
        bound = await _bind(client, need, connector)
        assert bound.status_code == 200, bound.text
        assert await _lifts(need), "the administrator's binding to a restricted connector lifts it"

    owner = await _as(app, MEMBER)
    bindings = f"{ORG}/assistants/investment-assistant/bindings"
    saved = await owner.put(f"{bindings}/orders", json={"connector": "broker", "approval": "console"})
    assert saved.status_code == 200, saved.text
    assert await _lifts("orders"), "an approval saved again keeps the lift"
    off = await owner.put(f"{bindings}/brokerage", json={"connector": "positions", "enabled": False})
    assert off.status_code == 200, off.text
    on = await owner.put(f"{bindings}/brokerage", json={"connector": "positions", "enabled": True})
    assert on.status_code == 200, "an owner undoes their own switching off"
    assert await _lifts("brokerage"), "switched off and on, the need keeps the administrator's lift"

    moved = await owner.put(f"{bindings}/orders", json={"connector": "other-broker"})
    assert moved.status_code == 403, "another restricted connector is a new lift: the administrator's"
    assert await _lifts("orders")

    # A binding the owner made while the connector was open does not lift once it is restricted, and the owner
    # saving it again neither is refused nor makes it lift.
    assert (await _bind(owner, "news", "news-feed")).status_code == 200
    restricted = await client.patch(f"{ORG}/connectors/news-feed", json={"availability": "selected_projects"})
    assert restricted.status_code == 200, restricted.text
    assert (await _bind(owner, "news", "news-feed")).status_code == 200
    assert not await _lifts("news")


async def _bind_audit() -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "assistant.bind").order_by(AuditLog.ts, AuditLog.id)
            )
        ).scalars()
        return [dict(row.payload) for row in rows]


async def test_the_audit_log_says_which_binding_lifts_a_restriction(
    client: AsyncClient, org: str, app: Any, plugins: Path
) -> None:
    """Lifting a `selected_projects` restriction through a binding has SET_AVAILABILITY's effect, which is
    audited as `org.connector.availability`: the `assistant.bind` row says whether it lifts, the connector's
    availability, and what the binding lifted before, so an owner's save carrying an administrator's lift
    forward is told apart from an ordinary binding (the connector's page lists no lifting binding)."""
    from .kits.assistant_install import NEWS, _connector

    owners = "investment-owners"
    await _member(client, MEMBER, [owners])
    await _plugin(client)
    await _connector("news-feed", NEWS)
    await _connector("restricted-feed", NEWS)
    restricted = await client.patch(
        f"{ORG}/connectors/restricted-feed", json={"availability": "selected_projects"}
    )
    assert restricted.status_code == 200, restricted.text
    assert (await _install(client, owner_groups=[owners])).status_code == 201

    owner = await _as(app, MEMBER)
    assert (await _bind(owner, "news", "news-feed")).status_code == 200
    assert (await _bind(client, "news", "restricted-feed")).status_code == 200
    saved = await owner.put(
        f"{ORG}/assistants/investment-assistant/bindings/news", json={"connector": "restricted-feed"}
    )
    assert saved.status_code == 200, saved.text

    fields = ("connector", "availability", "lifts_availability", "previous_lift")
    assert [tuple(row.get(f) for f in fields) for row in await _bind_audit()] == [
        ("news-feed", "all_projects", False, None),  # an ordinary binding
        ("restricted-feed", "selected_projects", True, False),  # the administrator's lift
        ("restricted-feed", "selected_projects", True, True),  # the owner's save carries it forward
    ]


async def test_a_restriction_set_after_an_owner_s_binding_is_not_lifted_by_it(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, sources: Any
) -> None:
    """An owner group's member binds a need to a connector open to every project, which is theirs to do; the
    administrator then restricts the connector to selected projects. The owner's binding does not lift that
    restriction: the discussion is offered none of the need's tools and the readiness says why, until the
    administrator binds the need again (which records the lift, `lifts_availability`)."""
    owners = "investment-owners"
    await _member(client, READER, [AUDIENCE])
    await _member(client, MEMBER, [owners])
    await _plugin(client)
    for name in ("news-feed", "markets"):
        await _served(client, name)
    installed = await _install(client, audience_groups=[AUDIENCE], owner_groups=[owners])
    assert installed.status_code == 201, installed.text
    owner = await _as(app, MEMBER)
    assert (await _bind(owner, "news", "news-feed")).status_code == 200
    assert (await _bind(owner, "market_data", "markets")).json()["status"] == "ready"

    restricted = await client.patch(f"{ORG}/connectors/markets", json={"availability": "selected_projects"})
    assert restricted.status_code == 200, restricted.text

    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.say("No quote.")
    turn = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "Quote?"})
    assert turn.status_code == 200, turn.text
    offered = _offered(upstream)
    assert "news__search_news" in offered, offered
    assert not any(n.startswith("market_data__") for n in offered), (
        "the administrator's restriction holds against a binding made before it"
    )

    readiness = await _readiness(client, "investment-assistant")
    assert (readiness["status"], readiness["items"]) == ("ready", []), "a warning never holds it back"
    (warning,) = readiness["warnings"]
    assert (warning["kind"], warning["need"], warning["fix_by"]) == (
        "need_unreachable",
        "market_data",
        "org_admin",
    )
    assert "the binding of the need `market_data` does not lift the restriction" in warning["message"]
    assert (
        "it was bound before the restriction, by an owner, or before this platform version"
        in warning["message"]
    )
    assert "gives the connector to the assistant by binding the need to it again" in warning["message"]
    _plain(warning["message"])
    assert warning["rebind"] is True, "the console offers the administrator to bind the need again"
    assert f"not turned on for the personal space of {READER}" in warning["message"], warning["message"]

    # The administrator confirms the binding while the connector is restricted: it now lifts it.
    assert (await _bind(client, "market_data", "markets")).status_code == 200
    assert (await _readiness(client, "investment-assistant"))["warnings"] == []
    upstream.model.say("Still no quote.")
    again = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "Now?"})
    assert again.status_code == 200, again.text
    assert "market_data__get_quote" in _offered(upstream, 1), _offered(upstream, 1)


async def test_an_owner_cannot_widen_the_audience_an_administrator_s_lift_reaches(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, sources: Any
) -> None:
    """An administrator's binding to a restricted connector lifts it for the installation's audience: an owner
    who could set the audience would hand the connector to anybody. While such a lift stands, a change of
    audience is the administrator's (SET_AVAILABILITY); the owner keeps every other setting."""
    owners = "investment-owners"
    outsider = "outsider@northwind.dev"
    await _member(client, MEMBER, [owners])
    await _member(client, outsider, ["somebody-else"])
    await _investment(client, selected=True)
    patched = await client.patch(f"{ORG}/assistants/investment-assistant", json={"owner_groups": [owners]})
    assert patched.status_code == 200, patched.text

    owner = await _as(app, MEMBER)
    url = f"{ORG}/assistants/investment-assistant"
    widened = await owner.patch(url, json={"audience_groups": [AUDIENCE, "somebody-else"]})
    assert widened.status_code == 403, widened.text
    assert "only the administrator" in widened.json()["detail"], widened.text
    same = await owner.patch(url, json={"audience_groups": [AUDIENCE]})
    assert same.status_code == 200, "the audience saved unchanged is not a change"

    stranger = await _as(app, outsider)
    assert (await stranger.post(OPEN_INVESTMENT, json={})).status_code in (403, 404), (
        "the outsider stays outside the audience"
    )

    # The administrator may widen it: the lift is theirs to give.
    assert (await client.patch(url, json={"audience_groups": [AUDIENCE, "somebody-else"]})).status_code == 200
    opened = await stranger.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text


async def test_an_owner_cannot_widen_the_audience_by_switching_the_lifted_need_off_first(
    client: AsyncClient, org: str, app: Any, plugins: Path, sources: Any
) -> None:
    """The stored lift is what counts, not whether it is on right now: an owner who switches the lifted
    optional need off, widens the audience, then switches it on again would hand the restricted connector to
    the wider audience. The same holds while the connector is reopened to every project for a while."""
    from .kits.assistant_install import _connector

    owners = "investment-owners"
    await _member(client, MEMBER, [owners])
    await _plugin(client)
    for name in ("news-feed", "markets"):
        await _served(client, name)
    await _connector("positions", ("list_positions",), identity_modes=["user_consent"])
    restricted = await client.patch(f"{ORG}/connectors/positions", json={"availability": "selected_projects"})
    assert restricted.status_code == 200, restricted.text
    assert (await _install(client, audience_groups=[AUDIENCE], owner_groups=[owners])).status_code == 201
    await _bind(client, "news", "news-feed")
    await _bind(client, "market_data", "markets")
    assert (await _bind(client, "brokerage", "positions")).status_code == 200
    assert await _lifts("brokerage")

    owner = await _as(app, MEMBER)
    url = f"{ORG}/assistants/investment-assistant"
    off = await owner.put(f"{url}/bindings/brokerage", json={"connector": "positions", "enabled": False})
    assert off.status_code == 200, off.text
    widened = await owner.patch(url, json={"audience_groups": [AUDIENCE, "somebody-else"]})
    assert widened.status_code == 403, "a switched-off lift still decides who the audience may be"

    reopened = await client.patch(f"{ORG}/connectors/positions", json={"availability": "all_projects"})
    assert reopened.status_code == 200, reopened.text
    widened = await owner.patch(url, json={"audience_groups": [AUDIENCE, "somebody-else"]})
    assert widened.status_code == 403, (
        "a lift on a connector reopened for now comes back with the restriction"
    )

    reordered = await owner.patch(url, json={"audience_groups": [AUDIENCE]})
    assert reordered.status_code == 200, "the same audience is not a change"


# ───────────────────────────── the house assistant: knowledge and web ─────────────────────────────


async def _house(client: AsyncClient) -> None:
    from tranibor_api.services import ask_install

    assert await ask_install.reconcile_all() == [("northwind", "installed")]
    await as_user(client, ADMIN)
    await add_member(client, MEMBER, "contributor")
    await as_user(client, ADMIN)


async def _base(slug: str, text: str) -> None:
    """An organisation base every member reads, indexed."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import index_document

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        base = KnowledgeBase(org_id=org.id, slug=slug, name=slug, scope="org", serving_mode="index")
        session.add(base)
        await session.flush()
        document = KnowledgeDocument(
            org_id=org.id, knowledge_base_id=base.id, filename=f"{slug}.md", title=slug.upper(),
            mime="text/markdown", size_bytes=1, digest=f"sha256:{slug}", markdown=text, status="ready",
            source_version="v1",
        )  # fmt: skip
        session.add(document)
        await session.flush()
        document_id = document.id
    assert await index_document("northwind", document_id) > 0


async def _search_connector(client: AsyncClient, handling: dict[str, Any] | None) -> None:
    body = {
        "name": "web-search",
        "kind": "web_search",
        "type": "brave",
        "config": {"data_handling": handling} if handling is not None else {},
        "secret_refs": {"api_key": "env:CONNECTOR_TEST_SEARCH_KEY"},
    }
    made = await client.post(f"{ORG}/connectors", json=body)
    assert made.status_code == 201, made.text


async def _ask_turn(app: Any, upstream: Upstream) -> set[str]:
    member = await _as(app, MEMBER)
    opened = await member.post(f"{ME}/conversations", json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"
    upstream.model.say("Here is what I can read.")
    turn = await member.post(
        f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "What can you do?"}
    )
    assert turn.status_code == 200, turn.text
    return _offered(upstream, len(upstream.model.requests) - 1)


async def test_ask_is_offered_the_bases_its_person_reads_and_the_web_the_organisation_serves(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, search: Any
) -> None:
    await _house(client)
    await _base("handbook", "Refunds are paid within fourteen days of the return.")
    await _search_connector(client, ZERO)
    stored = await client.put(CEILING_URL, json={"ceiling": {"web_search": {"mode": "allow"}}})
    assert stored.status_code == 200, stored.text

    reach = (await client.get(f"{ORG}/ask/knowledge")).json()["bases"]
    assert [(b["slug"], b["searched_by_ask"]) for b in reach] == [("handbook", True)]
    readiness = await _readiness(client, "ask")
    assert (readiness["status"], readiness["warnings"]) == ("ready", [])

    offered = await _ask_turn(app, upstream)
    assert {"knowledge_search", "knowledge_get", "web_search"} <= offered, offered
    assert {"platform_whats_waiting", "memory_propose"} <= offered


async def test_without_the_reach_declaration_no_base_is_said_to_be_searched(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.services.plugin_supply import use_plugin_supply

    # Ask as dev ran it (0.3.1): the same plugin without `knowledge: [{reach: person}]`.
    copy = plugins / "ask" / _version(ASK)
    manifest = copy / "assistants" / "ask.yaml"
    document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    document.pop("knowledge")
    manifest.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    _supply(plugins)
    try:
        await _house(client)
        await _base("handbook", "Refunds are paid within fourteen days of the return.")
        page = (await client.get(f"{ORG}/ask/knowledge")).json()
        assert [(b["slug"], b["searched_by_ask"]) for b in page["bases"]] == [("handbook", False)], (
            "the page said Ask searches a base no discussion is offered"
        )
        # The page links the installation whose readiness names the upgrade (`knowledge_not_offered`).
        assert page["ask_installation"] == "ask"
        (warning,) = [
            w for w in (await _readiness(client, "ask"))["warnings"] if w["kind"] == "knowledge_not_offered"
        ]
        assert warning["fix_by"] == "org_admin"
        offered = await _ask_turn(app, upstream)
        assert not offered & {"knowledge_search", "knowledge_get", "knowledge_list"}, offered
    finally:
        use_plugin_supply(None)


@pytest.mark.parametrize(
    ("ceiling", "handling", "reason"),
    [
        ({"mode": "allow"}, None, "does not say whether it reuses queries, and reuse is not allowed"),
        (None, ZERO, "the organisation's ceiling does not open web search"),
    ],
    ids=["undeclared-reuse", "ceiling-closed"],
)
async def test_the_web_a_discussion_is_not_offered_is_named_by_the_readiness(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    search: Any,
    ceiling: dict[str, Any] | None,
    handling: dict[str, Any] | None,
    reason: str,
) -> None:
    await _house(client)
    await _search_connector(client, handling)
    if ceiling is not None:
        stored = await client.put(CEILING_URL, json={"ceiling": {"web_search": ceiling}})
        assert stored.status_code == 200, stored.text

    readiness = await _readiness(client, "ask")
    assert (readiness["status"], readiness["items"]) == ("ready", []), "the web never blocks Ask"
    (warning,) = readiness["warnings"]
    assert (warning["kind"], warning["fix_by"]) == ("web_not_offered", "org_admin")
    assert reason in warning["message"], warning["message"]
    assert warning["message"].startswith("the assistant searches the web, but"), warning["message"]
    _plain(warning["message"])
    assert "web_search" not in await _ask_turn(app, upstream), "the readiness and the turn agree"


def test_the_shipped_ask_declares_the_persons_reach() -> None:
    """The archive the core ships carries the declaration, not only the source directory."""
    import io
    import tarfile

    shipped = Path(__file__).resolve().parents[3] / "plugins" / "offline" / f"ask-{_version(ASK)}.tar.gz"
    with tarfile.open(fileobj=io.BytesIO(shipped.read_bytes()), mode="r:gz") as archive:
        member = next(m for m in archive.getmembers() if m.name.endswith("assistants/ask.yaml"))
        extracted = archive.extractfile(member)
        assert extracted is not None
        document = yaml.safe_load(extracted.read().decode("utf-8"))
    assert {"reach": "person"} in (document.get("knowledge") or []), json.dumps(document.get("knowledge"))


# ───────────────────────────── the reviewer's cases (S63-89) ─────────────────────────────


async def test_a_second_installation_of_ask_leaves_what_ask_can_read_readable(
    client: AsyncClient, org: str, app: Any, plugins: Path
) -> None:
    """Only (org, slug) is unique: an organisation may install Ask once per audience."""
    await _house(client)
    await _base("handbook", "Refunds are paid within fourteen days of the return.")
    second = await client.post(
        f"{ORG}/assistants",
        json={"plugin": "ask", "assistant": "ask", "slug": "ask-two", "audience_groups": ["@members"]},
    )
    assert second.status_code == 201, second.text
    reach = await client.get(f"{ORG}/ask/knowledge")
    assert reach.status_code == 200, reach.text
    assert [(b["slug"], b["searched_by_ask"]) for b in reach.json()["bases"]] == [("handbook", True)]


async def test_an_operation_restricted_to_groups_holds_a_required_need_back(
    client: AsyncClient, org: str, app: Any, plugins: Path, sources: Any
) -> None:
    """A discussion runs in its person's personal space, which carries no group: the broker drops an
    operation restricted to groups there, so a required need's operation so restricted is `need_closed`."""
    await _investment(client, selected=False)
    restricted = await client.patch(
        f"{ORG}/connectors/news-feed/operations/get_article", json={"groups": ["traders"]}
    )
    assert restricted.status_code == 200, restricted.text
    readiness = await _readiness(client, "investment-assistant")
    assert readiness["status"] == "incomplete"
    assert [(i["kind"], i["need"]) for i in readiness["items"]] == [("need_closed", "news")]
    assert "`get_article` (restricted to the groups `traders`" in readiness["items"][0]["message"]


async def test_an_operation_restricted_to_groups_of_an_optional_need_is_a_warning_and_is_not_offered(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, sources: Any
) -> None:
    _news_optional(plugins)
    await _investment(client, selected=False)
    restricted = await client.patch(
        f"{ORG}/connectors/news-feed/operations/get_article", json={"groups": ["traders"]}
    )
    assert restricted.status_code == 200, restricted.text
    readiness = await _readiness(client, "investment-assistant")
    assert (readiness["status"], readiness["items"]) == ("ready", [])
    (warning,) = readiness["warnings"]
    assert (warning["kind"], warning["need"], warning["fix_by"]) == ("need_closed", "news", "org_admin")
    assert "`get_article` (restricted to the groups `traders`" in warning["message"], warning["message"]

    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.say("Nothing to read.")
    turn = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "News?"})
    assert turn.status_code == 200, turn.text
    offered = _offered(upstream)
    assert "news__search_news" in offered and "news__get_article" not in offered, (
        "the warning and the turn agree"
    )


def _without_reach(plugin: Path, version: str) -> None:
    """`plugin` turned into Ask as dev ran it: no `knowledge: [{reach: person}]`, at `version`."""
    manifest = plugin / "assistants" / "ask.yaml"
    document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    document.pop("knowledge")
    manifest.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    head = plugin / "plugin.yaml"
    meta = yaml.safe_load(head.read_text(encoding="utf-8"))
    meta["metadata"]["version"] = version
    head.write_text(yaml.safe_dump(meta, sort_keys=False), encoding="utf-8")


async def test_an_ask_older_than_the_reach_is_told_to_upgrade(
    client: AsyncClient, org: str, app: Any, plugins: Path
) -> None:
    """The reconcile never upgrades an installed plugin: an organisation that had Ask 0.3.1 keeps it, and
    its readiness names the version to take."""
    shipped = plugins / "ask" / _version(ASK)
    old = plugins / "ask" / "0.3.1"
    shutil.move(shipped, old)
    _without_reach(old, "0.3.1")
    _supply(plugins)
    await _house(client)
    readiness = await _readiness(client, "ask")
    assert readiness["status"] == "ready", "an Ask without knowledge still answers"
    (warning,) = [w for w in readiness["warnings"] if w["kind"] == "knowledge_not_offered"]
    assert warning["fix_by"] == "org_admin"
    assert "(0.3.1)" in warning["message"] and "no version of the plugin" in warning["message"], warning[
        "message"
    ]
    assert "does not read the organisation's knowledge bases" in warning["message"], warning["message"]
    _plain(warning["message"])

    # The deployment now carries the Ask of this repository, which declares the reach: that is the fix.
    shutil.copytree(ASK, shipped)
    _supply(plugins)
    warnings = (await _readiness(client, "ask"))["warnings"]
    (warning,) = [w for w in warnings if w["kind"] == "knowledge_not_offered"]
    assert f"upgrade the plugin `ask` to {_version(ASK)}, which reads them" in warning["message"], warning[
        "message"
    ]
    _plain(warning["message"])


@pytest.fixture
def hosted_investment(tmp_path: Path, registry: Any) -> Iterator[Path]:
    """The investment assistant whose agent is HOSTED (ADR 0133 lets an assistant wrap one): an image the
    registry serves, the same needs."""
    from tranibor_api.services.plugin_supply import use_plugin_supply

    root = tmp_path / "hosted-plugins"
    copy = root / "investment-assistant" / "0.1.0"
    shutil.copytree(INVESTMENT, copy)
    agent = copy / "agents" / "investment-analyst.yaml"
    document = yaml.safe_load(agent.read_text(encoding="utf-8"))
    document["agent"]["spec"]["runtime"] = {"kind": "hosted", "source": {"type": "image", "ref": HOSTED_REF}}
    agent.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    _supply(root)
    yield root
    use_plugin_supply(None)


async def test_no_discussion_of_an_assistant_runs_on_a_hosted_agent(
    client: AsyncClient, org: str, app: Any, hosted_investment: Path, sources: Any
) -> None:
    """Why the hosted pod's tool listing (`routers/agent_session_pods`, `session_tools`) and the voice
    session's need no need tools: an assistant's discussion is a durable conversation, and
    `agent_sessions.open_session` refuses a conversation on any agent that is not `prompt`. So every
    discussion of an installation runs the prompt loop, which reads the bound needs
    (`conversation_needs.need_tools`). Should a hosted conversation ever open, this fails first."""
    await _investment(client, selected=True)
    reader = await _as(app, READER)
    refused = await reader.post(OPEN_INVESTMENT, json={})
    assert refused.status_code == 422, refused.text
    assert "has no conversation" in refused.text
    assert sources.calls == []


# ───────────────────────────── a discussion placed on its owner's runner (S89) ─────────────────────────────


async def _runner_lists(runner_http: AsyncClient, conversation: str) -> set[str]:
    """What the conversation's owner's runner is offered at its next turn (`sandbox.personal_runner`,
    placement `personal_runner`): the internal tools route, under the turn's token."""
    await _turn_state(conversation, placement="personal_runner", turns=2)
    listed = await runner_http.get(f"{INTERNAL}/{conversation}/tools", headers=_turn_token(conversation, 2))
    assert listed.status_code == 200, listed.text
    return {tool["name"] for tool in listed.json()["tools"]}


async def test_a_discussion_on_its_owner_s_runner_is_offered_the_bound_needs(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    sources: Any,
    runner_http: AsyncClient,
) -> None:
    """A turn placed on the person's own runner builds its tools through the same `turn_toolset`
    (`need_tools`, `offered_writes`, `offered_web`) as the platform's loop: the lifted needs reach it too."""
    await _investment(client, selected=True)
    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.say("Ready.")
    conversation = opened.json()["id"]
    turn = await reader.post(f"{ME}/conversations/{conversation}/messages", json={"input": "Hello"})
    assert turn.status_code == 200, turn.text

    listed = await _runner_lists(runner_http, conversation)
    assert {"market_data__get_quote", "market_data__get_history", "news__search_news"} <= listed, listed
    assert listed == _offered(upstream), "the runner is offered what the platform's loop offered"


async def test_ask_on_its_owner_s_runner_is_offered_the_bases_and_the_web(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    search: Any,
    runner_http: AsyncClient,
) -> None:
    await _house(client)
    await _base("handbook", "Refunds are paid within fourteen days of the return.")
    await _search_connector(client, ZERO)
    stored = await client.put(CEILING_URL, json={"ceiling": {"web_search": {"mode": "allow"}}})
    assert stored.status_code == 200, stored.text

    member = await _as(app, MEMBER)
    opened = await member.post(f"{ME}/conversations", json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    upstream.model.say("Here is what I can read.")
    conversation = opened.json()["id"]
    turn = await member.post(
        f"{ME}/conversations/{conversation}/messages", json={"input": "What can you do?"}
    )
    assert turn.status_code == 200, turn.text

    listed = await _runner_lists(runner_http, conversation)
    assert {"knowledge_search", "knowledge_get", "web_search"} <= listed, listed
    assert listed == _offered(upstream, len(upstream.model.requests) - 1)
