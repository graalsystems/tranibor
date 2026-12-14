# SPDX-License-Identifier: Apache-2.0
"""Past a size, Ask names the connectors' tools in an index and loads the ones it needs (S63-139, ADR 0296).

Each test names the link it holds: under the limit nothing changes; above it, or above the cap, the turn is
sent one loader that names every tool and leaves none out; a loaded tool is called under its own name, stays
for the discussion and sits after the stable tools; one that was not loaded reaches nothing; a runner keeps
the list.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.services.conversation_tool_index import (
    MAX_PER_CALL,
    TOOL_NAME,
    ToolIndex,
    index_line,
    indexed,
)
from tranibor_core.prompt_loop import LoopTool

from .agent_scopes_kit import as_user
from .kits.ask_sources import (
    ASK_CONNECTORS,
    ORG,
    SUPPLIER,
    _ask_turn,
    _exchange_connector,
    _open_to_ask,
    _told,
)
from .kits.assistant_rights import ME
from .kits.discussion_offers import ADMIN, _house, _runner_lists, plugins  # noqa: F401
from .kits.user_exchange import _calls, _declare, _sign_in_sealed, idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_conversation_runner_tokens import runner_http  # noqa: F401

READ = f"{SUPPLIER}__suivi_commande"
WRITE = f"{SUPPLIER}__commander_poste"


@pytest.fixture
def small_limit(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from tranibor_api import config

    monkeypatch.setenv("TRANIBOR_ASK_DIRECT_TOOL_TOKENS", "1")
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def _sent(upstream: Upstream, index: int) -> dict[str, dict[str, Any]]:
    return {t["function"]["name"]: t["function"] for t in upstream.model.requests[index][1]["tools"]}


def test_the_index_is_for_what_is_too_heavy_or_over_the_cap() -> None:
    assert not indexed(30_000, 200, limit=30_000, cap=200)
    assert indexed(30_001, 10, limit=30_000, cap=200)
    assert indexed(10, 201, limit=30_000, cap=200), "the cap would leave one out without the model knowing"
    assert not indexed(99_999, 999, limit=0, cap=200), "0 switches the index off"


def test_a_line_is_the_first_sentence_on_one_line() -> None:
    assert index_line("a__b", "Lists  the\n   people. Then more.") == "a__b: Lists the people."
    assert index_line("a__b", None) == "a__b"
    assert index_line("a__b", "Creates one", write=True) == "a__b (write): Creates one"
    long = index_line("a__b", "word " * 60)
    assert long.endswith("word…") and len(long) < 115


def test_loading_answers_what_is_ready_and_what_does_not_exist() -> None:
    tools = {n: LoopTool(n, "d", {"type": "object"}) for n in ("a__x", "a__y")}
    index = ToolIndex(tools, {"a": ["a__x", "a__y"]})
    said, added = index.load({"names": ["a__x", "a__x", "a__nope"]})
    assert [t.name for t in added] == ["a__x"] and added[0].tier == 3
    assert "a__x" in said and "No such tool: a__nope" in said
    assert index.load({"names": ["a__x"]})[1] == [], "loaded once"
    for bad in ({}, {"names": "a__y"}, {"names": []}, {"names": [f"n{i}" for i in range(MAX_PER_CALL + 1)]}):
        assert index.load(bad)[1] == []
    assert index.loaded == {"a__x"}


async def test_the_index_says_the_organisations_name_for_a_connector(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    small_limit: None,
) -> None:
    """A question that says "Keystone" finds the tools of the connector the organisation calls so (ADR 0292)."""
    await _house(client)
    await _declare(client)
    renamed = await client.patch(f"{ORG}/connectors/{SUPPLIER}", json={"title": "Keystone"})
    assert renamed.status_code == 200, renamed.text
    await _open_to_ask(client)
    await _ask_turn(client, upstream)
    assert f"[Keystone, {SUPPLIER}]\n{SUPPLIER}__" in _sent(upstream, 0)[TOOL_NAME]["description"]


async def test_under_the_limit_every_tool_is_sent(
    client: AsyncClient, org: str, app: Any, plugins: Path, upstream: Upstream, source: Any, idp: Any
) -> None:
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _ask_turn(client, upstream)
    sent = _sent(upstream, 0)
    assert READ in sent and WRITE in sent and TOOL_NAME not in sent


async def test_a_tool_is_loaded_then_called_and_stays_for_the_discussion(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    small_limit: None,
) -> None:
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    source.received.clear()
    arguments = {"numero": "42"}
    conversation, _ = await _ask_turn(
        client, upstream, (READ, arguments), (TOOL_NAME, {"names": [READ]}), (READ, arguments)
    )

    first, loaded = _sent(upstream, 0), _sent(upstream, 2)
    assert not {n for n in first if n.startswith(f"{SUPPLIER}__")}
    assert READ in first[TOOL_NAME]["description"]
    assert f"{WRITE} (write)" in first[TOOL_NAME]["description"]
    assert READ in loaded and WRITE not in loaded
    told = _told(upstream)
    assert "is offered to you" in told[0], "named in the index, not loaded: refused by the loop"
    assert told[1].startswith("Loaded")
    assert len(_calls(source)) == 1, "only the loaded call reached the service"

    upstream.model.say("Again.")
    turn = await client.post(f"{ME}/conversations/{conversation}/messages", json={"input": "And now?"})
    assert turn.status_code == 200, turn.text
    last = upstream.model.requests[-1][1]["tools"]
    assert last[-1]["function"]["name"] == READ, "still loaded, after the stable tools"
    stable = [t for t in last if t["function"]["name"] != READ]
    assert json.dumps(stable) == json.dumps(upstream.model.requests[0][1]["tools"]), "the prefix did not move"


async def test_a_loaded_write_is_still_a_proposal(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    small_limit: None,
) -> None:
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    await _ask_turn(client, upstream, (TOOL_NAME, {"names": [WRITE]}))
    assert "a WRITE: calling it does not run it" in _sent(upstream, 1)[WRITE]["description"]


async def test_over_the_cap_the_index_names_every_tool_and_the_page_says_so(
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
        await _exchange_connector("beta", ("b1", "b2"))
        await _ask_turn(client, upstream)
        described = _sent(upstream, 0)[TOOL_NAME]["description"]
        assert all(
            name in described for name in ("alpha__a1", "alpha__a2", "alpha__a3", "beta__b1", "beta__b2")
        )
        await as_user(client, ADMIN)
        items = {i["name"]: i for i in (await client.get(ASK_CONNECTORS)).json()["items"]}
        assert items["alpha"]["offered_operations"] == 3 and items["alpha"]["left_out"] == []
    finally:
        config.get_settings.cache_clear()


async def test_a_runners_turn_keeps_the_list(
    client: AsyncClient,
    org: str,
    app: Any,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: Any,
    runner_http: AsyncClient,
    small_limit: None,
) -> None:
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    conversation, _ = await _ask_turn(client, upstream)
    listed = await _runner_lists(runner_http, conversation)
    assert READ in listed and TOOL_NAME not in listed
