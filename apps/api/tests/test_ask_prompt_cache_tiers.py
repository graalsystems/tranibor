# SPDX-License-Identifier: Apache-2.0
"""The prompt cache holds a stable prefix of tools across turns and members (S63-128 part 2, ADR 0283).

Anthropic reads tools, then system, then messages, so any tool that changes between two calls of one
discussion invalidates everything after it. Ask's tool list changed with the taint (a write and the web
tools left the list), with the requests that wait (`draft_decision` and its description) and, sorted by
name, in the middle of the stable tools. Each test names the link it holds and fails without it:

- the tools are sorted by tier and the breakpoint sits at the end of the stable ones: two turns of one
  discussion, one of which tainted it and made a decision wait, send a byte-identical prefix;
- two members of the organisation are sent the same tier-0 prefix (the cache is shared);
- a tainted discussion is still offered the `exports_data` write and the web tools, and the call is refused;
- the gauge of the tier-0 definitions' tokens.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.ask_sources import SUPPLIER, _ask_turn, _open_to_ask
from .kits.assistant_rights import ME, _as
from .kits.conversations import taint
from .kits.discussion_offers import ADMIN, MEMBER, _house, plugins  # noqa: F401
from .kits.human_requests import _request
from .kits.user_exchange import _declare, idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"
WRITE = f"{SUPPLIER}__commander_poste"
DRAFT = "draft_decision"
MARK = {"type": "ephemeral"}


async def _opened(client: AsyncClient) -> None:
    """The supplier declared and opened to Ask; its write sends data out (`exports_data`)."""
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    changed = await client.patch(
        f"{ORG}/connectors/{SUPPLIER}/operations/commander_poste",
        json={"policy": "allowed", "effects": ["exports_data"]},
    )
    assert changed.status_code == 200, changed.text


def _sent(upstream: Upstream, index: int) -> dict[str, Any]:
    return upstream.model.requests[index][1]


def _names(body: dict[str, Any]) -> list[str]:
    return [tool["function"]["name"] for tool in body["tools"]]


def _marks(body: dict[str, Any]) -> list[int]:
    return [i for i, tool in enumerate(body["tools"]) if tool.get("cache_control") == MARK]


def _prefix(body: dict[str, Any], through: int) -> str:
    """What the provider's cache reads of the tools up to the marked one, byte for byte."""
    return json.dumps(body["tools"][: through + 1], sort_keys=False)


async def _cache_on(client: AsyncClient, upstream: Upstream, monkeypatch: pytest.MonkeyPatch) -> None:
    """The deployment lists the test model as an Anthropic upstream (`TRANIBOR_PROMPT_CACHE_MODELS`)."""
    await _ask_turn(client, upstream)
    monkeypatch.setenv("TRANIBOR_PROMPT_CACHE_MODELS", str(_sent(upstream, 0)["model"]))
    upstream.model.requests.clear()


async def test_two_turns_of_an_ask_discussion_send_a_byte_identical_tools_prefix(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    project: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _opened(client)
    await _cache_on(client, upstream, monkeypatch)

    opened = await client.post(f"{ME}/conversations", json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    conversation = opened.json()["id"]
    upstream.model.say("First.")
    assert (
        await client.post(f"{ME}/conversations/{conversation}/messages", json={"input": "One"})
    ).status_code == 200

    # The discussion reads restricted content, and a request now waits for the person.
    await taint(conversation)
    await _request(client, project["id"], "Ship 1.2", user=ADMIN)
    upstream.model.say("Second.")
    assert (
        await client.post(f"{ME}/conversations/{conversation}/messages", json={"input": "Two"})
    ).status_code == 200

    first, second = _sent(upstream, 0), _sent(upstream, 1)
    assert DRAFT not in _names(first) and DRAFT in _names(second), "the tool list did change at its end"
    assert WRITE in _names(first) and WRITE in _names(second), "the taint does not take the write away"
    marked = _marks(first)
    assert marked and _marks(second)[: len(marked)] == marked, "the breakpoints sit at the same places"
    for through in marked:
        assert _prefix(first, through) == _prefix(second, through), "the cached prefix did not move"
    assert _names(second).index(DRAFT) > marked[-1], "what changes comes after the last breakpoint"
    assert _names(first)[marked[0]].startswith(f"{SUPPLIER}__"), "tier 0 is the reached connector's tools"
    for body in (first, second):  # the next turn sends the same history again: its last message is marked
        last = body["messages"][-1]["content"]
        assert isinstance(last, list) and last[-1].get("cache_control") == MARK, "the history breakpoint"
    assert json.dumps(second).count("cache_control") <= 4, "Anthropic refuses more than four"


async def test_two_members_get_the_same_tier0_prefix(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _opened(client)
    await _cache_on(client, upstream, monkeypatch)

    await _ask_turn(client, upstream)  # the administrator
    member = await _as(app, MEMBER)
    await _ask_turn(member, upstream)  # a member, who carries other tools of their own

    admin_body, member_body = _sent(upstream, 0), _sent(upstream, 1)
    (admin_end, *_), (member_end, *_) = _marks(admin_body), _marks(member_body)
    assert admin_end == member_end and admin_end >= 0
    assert _prefix(admin_body, admin_end) == _prefix(member_body, member_end), (
        "one prefix for the organisation"
    )
    ours = [n for n in _names(admin_body) if n.startswith(f"{SUPPLIER}__")]
    assert _names(admin_body)[: admin_end + 1] == ours and len(ours) > 1, (
        "and it is made of the connector's tools only, its reads and its write alike"
    )


async def test_a_connector_that_lists_by_person_or_by_group_is_not_in_the_shared_prefix(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: Any
) -> None:
    """Their tools differ between members: tier 1, never the tier 0 every member is sent alike."""
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_toolset import is_shared

    await _opened(client)
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))).scalar_one()
        assert is_shared(row), "the same tools for every member"
        row.user_groups = ["somebody"]
        assert not is_shared(row), "restricted to groups (ADR 0279)"
        row.user_groups = []
        row.config = {**row.config, "lists_per_person": True}
        assert not is_shared(row), "listed by person (ADR 0285)"


async def test_a_tainted_discussion_is_still_offered_the_write_and_refused_at_the_call(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
) -> None:
    from tranibor_api.services.conversation_actions import EXPORT_REFUSED

    await _opened(client)
    opened = await client.post(f"{ME}/conversations", json={"about": {"kind": "organisation"}})
    conversation = opened.json()["id"]
    await taint(conversation)
    upstream.model.call(WRITE, {"modele": "x14", "quantite": 2}).say("Refused.")
    sent = await client.post(f"{ME}/conversations/{conversation}/messages", json={"input": "Order"})
    assert sent.status_code == 200, sent.text
    assert WRITE in _names(_sent(upstream, 0)), "offered after the taint: the list never changes with it"
    (_, last) = upstream.model.requests[-1]
    assert [m["content"] for m in last["messages"] if m["role"] == "tool"] == [EXPORT_REFUSED]
    actions = await client.get(f"{ME}/conversations/{conversation}/actions")
    assert actions.json()["items"] == [], "refused: no card"


async def test_the_gauge_estimates_the_tokens_of_the_shared_tool_definitions(
    client: AsyncClient, org: str, app: Any, plugins: Path, source: Any, idp: Any
) -> None:
    from tranibor_api.metrics import refresh

    await _opened(client)
    shared = (await refresh()).ask_tool_tokens
    assert shared["northwind"] > 0, "the supplier's definitions weigh something"

    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))).scalar_one()
        row.user_groups = ["somebody"]
    assert (await refresh()).ask_tool_tokens["northwind"] == 0, "a restricted connector is not shared"


async def test_the_gauge_is_a_declared_series_and_on_the_costs_dashboard() -> None:
    from tranibor_api.metric_series import CURRENT_NAMES

    root = Path(__file__).resolve().parents[3]
    dashboard = (root / "charts/tranibor/dashboards/costs.json").read_text(encoding="utf-8")
    assert "tranibor_ask_tool_definition_tokens" in CURRENT_NAMES
    assert "tranibor_ask_tool_definition_tokens" in dashboard
