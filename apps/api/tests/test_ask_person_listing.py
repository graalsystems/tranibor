# SPDX-License-Identifier: Apache-2.0
"""Ask offers what the server lists for the person (S63-130, ADR 0285).

Found on production: ada hides its DAR tools from whoever is not in DAR when it answers `tools/list`, but
the platform discovers a connector once, as the administrator, so Ask offered every member the administrator's
view and the service refused at the call what the model had been told to try. A connector that declares
`config.lists_per_person` is now listed again as each person. Each test names the link it holds and fails
without it:

- the filter: a member is offered what the server lists for their own token, two members differ;
- the identity: the listing is made with the person's exchanged token, never the connector's key;
- the cache: a second turn lists nothing, a discovery or an expired entry lists again;
- every way a listing can end (a table in `services/ask_person_listing`);
- integrity: a tool the person's listing names that was never discovered is not offered, a drifted one stays
  out, and the listing is asked only for a connector that declares it.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from .kits.ask_sources import SUPPLIER, _ask_turn, _open_to_ask
from .kits.assistant_rights import _as
from .kits.discussion_offers import ADMIN, MEMBER, _house, _offered, plugins  # noqa: F401
from .kits.user_exchange import (  # noqa: F401
    EMAIL,
    REFRESH,
    SUBJECT,
    _declare,
    _person,
    idp,
    source,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"
READS = ("suivi_commande", "stock")
WRITE = "commander_poste"
EVERYTHING = {*READS, WRITE}
MEMBER_REFRESH = "refresh-of-the-member"
MEMBER_SUBJECT = f"dev|{MEMBER}"


def _tools(upstream: Upstream, request: int) -> set[str]:
    return {t for t in _offered(upstream, request) if t.startswith(f"{SUPPLIER}__")}


def _named(*operations: str) -> set[str]:
    return {f"{SUPPLIER}__{o}" for o in operations}


@pytest.fixture(autouse=True)
def _a_cold_cache() -> Iterator[None]:
    from tranibor_api.services import ask_person_listing

    ask_person_listing.forget_all()
    yield
    ask_person_listing.forget_all()


async def _seal(email: str, refresh: str) -> None:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.identity_exchange import seal_refresh_token

    async with session_scope(orgs=ALL_ORGS) as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        await seal_refresh_token(session, [org.id], user.id, refresh)


async def _declared(client: AsyncClient, *, lists_per_person: bool = True) -> None:
    """The supplier discovered (as the administrator), opened to Ask; it says it lists by person."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    if lists_per_person:
        async with session_scope(orgs="*") as session:
            row = (
                await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))
            ).scalar_one()
            row.config = {**row.config, "lists_per_person": True}


@pytest.fixture
def listed(source: Any, idp: FakeIdentityProvider) -> dict[str, set[str]]:
    """What the server lists, by the subject of the token it is called with."""
    from tranibor_adapters.token_exchange import claims_of

    idp.refresh_tokens[MEMBER_REFRESH] = MEMBER_SUBJECT
    by_subject: dict[str, set[str]] = {SUBJECT: set(EVERYTHING), MEMBER_SUBJECT: {"suivi_commande"}}

    def visible(bearer: str) -> set[str]:
        try:
            return by_subject.get(str(claims_of(bearer).get("sub")), set(EVERYTHING))
        except Exception:
            return set(EVERYTHING)

    source.listed_for = visible
    return by_subject


def _listings(source: Any) -> list[dict[str, str]]:
    """The headers of the `tools/list` the source received with a PERSON's token (not the connector's key)."""
    return [
        headers
        for method, headers, _ in source.received
        if method == "tools/list" and headers.get("authorization") != "Bearer supplier-key"
    ]


async def _members_turn(app: Any, upstream: Upstream) -> int:
    """A turn of the member (signed in); returns the index of its model request."""
    member = await _as(app, MEMBER)
    before = len(upstream.model.requests)
    await _ask_turn(member, upstream)
    return before


# ───────────────────────────── the filter and the identity ─────────────────────────────


async def test_a_member_is_offered_what_the_server_lists_for_them_and_two_members_differ(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    await _declared(client)
    await _seal(EMAIL, REFRESH)
    await _seal(MEMBER, MEMBER_REFRESH)

    await _ask_turn(client, upstream)  # the administrator
    assert _tools(upstream, 0) == _named(*EVERYTHING), _tools(upstream, 0)
    first = await _members_turn(app, upstream)
    assert _tools(upstream, first) == _named("suivi_commande"), (
        "the member is offered what the server lists for their token, a write included"
    )
    assert _tools(upstream, 0) != _tools(upstream, first)


async def test_the_listing_is_made_as_the_person_with_their_exchanged_token(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    from tranibor_adapters.token_exchange import claims_of

    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    source.received.clear()

    await _members_turn(app, upstream)
    sent = _listings(source)
    assert sent, "the server was listed"
    for headers in sent:
        claims = claims_of(headers["authorization"].removeprefix("Bearer "))
        assert claims["sub"] == MEMBER_SUBJECT and claims["aud"] == "supplier-mcp", claims
    assert not [h for m, h, _ in source.received if m == "tools/list" and "supplier-key" in str(h)]


# ───────────────────────────── the cache ─────────────────────────────


async def test_a_second_turn_does_not_list_again_and_a_discovery_or_the_ttl_does(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import ask_person_listing

    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    source.received.clear()
    member = await _as(app, MEMBER)

    await _ask_turn(member, upstream)
    asked = len(_listings(source))
    assert asked >= 1
    await _ask_turn(member, upstream)
    assert len(_listings(source)) == asked, "the second turn was answered from what was kept"

    # a discovery is a new key, on every replica, with no message between them
    assert (await client.post(f"{ORG}/connectors/{SUPPLIER}/discover")).status_code == 200
    await _ask_turn(member, upstream)
    after_discovery = len(_listings(source))
    assert after_discovery > asked, "a discovery invalidates what was kept"

    await _ask_turn(member, upstream)
    assert len(_listings(source)) == after_discovery
    clock = ask_person_listing.now()
    monkeypatch.setattr(ask_person_listing, "now", lambda: clock + 601)
    await _ask_turn(member, upstream)
    assert len(_listings(source)) > after_discovery, "past `ask_person_listing_ttl_s` it is listed again"


# ───────────────────────────── how a listing can end ─────────────────────────────


async def _after_a_good_listing_then(
    app: Any,
    upstream: Upstream,
    source: Any,
    age: float,
    monkeypatch: pytest.MonkeyPatch,
) -> set[str]:
    """The member listed once (narrow); the entry expires `age` seconds later and the server is down."""
    from tranibor_api.services import ask_person_listing

    member = await _as(app, MEMBER)
    await _ask_turn(member, upstream)
    clock = ask_person_listing.now()
    monkeypatch.setattr(ask_person_listing, "now", lambda: clock + age)
    source.listing_status = 503
    await _ask_turn(member, upstream)
    return _tools(upstream, len(upstream.model.requests) - 1)


async def test_a_server_that_fails_leaves_the_last_good_listing_for_a_day_then_the_full_set(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    assert await _after_a_good_listing_then(app, upstream, source, 3600, monkeypatch) == _named(
        "suivi_commande"
    ), "5xx: the last good listing of this person, under 24 h old"


async def test_a_listing_older_than_a_day_is_no_stand_in_and_the_full_set_is_offered(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    assert await _after_a_good_listing_then(app, upstream, source, 24 * 3600 + 1, monkeypatch) == _named(
        *EVERYTHING
    ), "a stand-in that old is not kept: fail open"


async def test_a_server_that_fails_and_was_never_listed_offers_the_full_set_and_a_failure_is_kept_briefly(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import ask_person_listing

    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    source.listing_status = 500
    member = await _as(app, MEMBER)
    await _ask_turn(member, upstream)
    assert _tools(upstream, 0) == _named(*EVERYTHING)
    source.received.clear()
    await _ask_turn(member, upstream)
    assert not _listings(source), "a failure is not asked again at once"

    source.listing_status = None
    clock = ask_person_listing.now()
    monkeypatch.setattr(ask_person_listing, "now", lambda: clock + 61)
    await _ask_turn(member, upstream)
    assert _tools(upstream, len(upstream.model.requests) - 1) == _named("suivi_commande")


async def test_a_network_error_and_a_timeout_fail_open(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from tranibor_adapters.mcp import McpClient
    from tranibor_api.config import get_settings

    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    member = await _as(app, MEMBER)

    async def unreachable(self: Any) -> list[Any]:
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(McpClient, "list_tools", unreachable)
    await _ask_turn(member, upstream)
    assert _tools(upstream, 0) == _named(*EVERYTHING), "network error: the full set"

    from tranibor_api.services import ask_person_listing

    ask_person_listing.forget_all()

    async def slow(self: Any) -> list[Any]:
        await asyncio.sleep(5)
        return []

    monkeypatch.setattr(McpClient, "list_tools", slow)
    monkeypatch.setattr(get_settings(), "ask_person_listing_timeout_s", 0.05)
    await _ask_turn(member, upstream)
    assert _tools(upstream, 1) == _named(*EVERYTHING), "timeout: the full set, the turn did not wait"


@pytest.mark.parametrize("status", [401, 403])
async def test_a_server_that_refuses_the_persons_valid_token_offers_nothing_of_that_connector(
    status: int,
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    source.listing_status = status
    await _members_turn(app, upstream)
    assert _tools(upstream, 0) == set(), "every call would be refused: nothing is offered"


async def test_a_person_with_no_sign_in_is_offered_the_full_set_and_nothing_is_listed(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    """The first call gives the link to connect, as before: a missing sign-in is no verdict."""
    await _declared(client)
    source.received.clear()
    await _members_turn(app, upstream)
    assert _tools(upstream, 0) == _named(*EVERYTHING)
    assert not _listings(source)


async def test_an_empty_listing_offers_nothing_of_that_connector(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    listed[MEMBER_SUBJECT] = set()
    await _members_turn(app, upstream)
    assert _tools(upstream, 0) == set()


# ───────────────────────────── integrity ─────────────────────────────


async def test_a_tool_listed_for_the_person_that_was_never_discovered_is_not_offered_but_counted(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    from tranibor_api import metrics

    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    source.tools.append({"name": "nouveau", "description": "new", "inputSchema": {"type": "object"}})
    listed[MEMBER_SUBJECT] = {"suivi_commande", "nouveau"}
    before = metrics.registry.get_sample_value("tranibor_ask_listing_undiscovered_total") or 0.0

    await _members_turn(app, upstream)
    assert _tools(upstream, 0) == _named("suivi_commande"), (
        "a listing chooses among the discovered operations, it never brings a definition in"
    )
    after = metrics.registry.get_sample_value("tranibor_ask_listing_undiscovered_total") or 0.0
    assert after == before + 1, "the administrator is told by a metric to discover the connector again"


async def test_a_drifted_operation_stays_out_even_when_the_person_lists_it(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    listed[MEMBER_SUBJECT] = {"suivi_commande", "stock"}
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(ConnectorOperation).where(ConnectorOperation.name == "stock"))
        ).scalar_one()
        row.pending_definition = {"description": "changed by the server"}
    await _members_turn(app, upstream)
    assert _tools(upstream, 0) == _named("suivi_commande")


async def test_a_connector_that_does_not_declare_it_is_never_listed_as_a_person(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    await _declared(client, lists_per_person=False)
    await _seal(MEMBER, MEMBER_REFRESH)
    source.received.clear()
    await _members_turn(app, upstream)
    assert _tools(upstream, 0) == _named(*EVERYTHING)
    assert not _listings(source), "no declaration, no listing, no cost"


async def test_the_confirmation_of_a_write_does_not_read_the_listing(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    listed: dict[str, set[str]],
) -> None:
    """The filter is `reach`'s only: a proposal stays confirmable, the server judges at the call."""
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.ask_sources import reached_write

    await _declared(client)
    await _seal(MEMBER, MEMBER_REFRESH)
    member = await _as(app, MEMBER)
    conversation, _ = await _ask_turn(member, upstream)
    assert _tools(upstream, 0) == _named("suivi_commande")
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        project = await session.get(Project, record.project_id)
        assert project is not None
        assert await reached_write(session, record, project, SUPPLIER, WRITE) is not None


# ───────────────────────────── the sharing with calls ─────────────────────────────


async def test_list_as_refuses_a_listing_that_is_not_as_a_person(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: Any
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import list_as
    from tranibor_api.services.identity_exchange import SERVICE, Acting, IdentityUnavailable

    await _declared(client)
    async with session_scope(orgs="*") as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))
        ).scalar_one()
        with pytest.raises(IdentityUnavailable):
            await list_as(session, connector, Acting(SERVICE, org_id=connector.org_id))
