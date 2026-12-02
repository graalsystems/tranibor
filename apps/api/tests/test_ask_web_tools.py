# SPDX-License-Identifier: Apache-2.0
# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them
"""The installed house assistant is offered the page reader with the search (S63-81, ADR 0238).

`plugins/ask` names `tools.web: [search, fetch]`. These tests install the REAL bundled plugin (not a row made
by hand, not a patched manifest) and read what its model is offered on the first turn: both web tools under an
open ceiling and a network that allows a host, neither under a closed or a regulated ceiling. Without the
manifest's `fetch` the page reader is not offered (`test_web_in_conversation` pins the gate on a synthetic
version; this file pins the manifest)."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.conversations import _record
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_web_in_conversation import (
    PAGE_HOST,
    THIRTY,
    ZERO,
    _allow_hosts,
    _ceiling,
    _offered,
    _search_connector,
    _turn,
    backend,  # noqa: F401
    pages,  # noqa: F401
)

ASK = Path(__file__).resolve().parents[3] / "plugins" / "ask"
OPEN = "/api/v1/me/conversations"


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    shutil.copytree(ASK, root / "ask" / "0.1.0")
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


async def _ask_conversation(
    client: AsyncClient, ceiling: dict[str, Any] | None, handling: dict[str, Any]
) -> str:
    from tranibor_api.services import ask_install

    assert await ask_install.reconcile_all() == [("northwind", "installed")]
    await _search_connector(client, handling)
    await _ceiling(client, ceiling)
    opened = await client.post(OPEN, json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"
    conversation: str = opened.json()["id"]
    await _allow_hosts(conversation, client, [PAGE_HOST])
    return conversation


async def test_the_installed_ask_is_offered_the_search_and_the_page_reader_under_an_open_ceiling(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any,
    offline: Path,
) -> None:  # fmt: skip
    conversation = await _ask_conversation(client, {"mode": "allow"}, ZERO)
    assert (await _record(conversation)).kind == "conversation"
    upstream.model.say("Done.")
    await _turn(client, conversation)
    assert {"web_search", "web_fetch"} <= await _offered(upstream)


@pytest.mark.parametrize(
    ("ceiling", "handling"),
    [
        pytest.param(None, ZERO, id="closed-ceiling-the-organisation-never-opened-it"),
        pytest.param({"mode": "deny"}, ZERO, id="ceiling-denies-it"),
        pytest.param({"mode": "allow", "max_query_retention_days": 0}, THIRTY, id="regulated-bar"),
    ],
)
async def test_the_installed_ask_is_offered_no_web_tool_under_a_closed_or_regulated_ceiling(
    client: AsyncClient, admin: str, project: dict[str, Any], upstream: Upstream, backend: Any, pages: Any,
    offline: Path, ceiling: dict[str, Any] | None, handling: dict[str, Any],
) -> None:  # fmt: skip
    conversation = await _ask_conversation(client, ceiling, handling)
    upstream.model.say("Done.")
    await _turn(client, conversation)
    offered = await _offered(upstream)
    assert "web_search" not in offered and "web_fetch" not in offered
