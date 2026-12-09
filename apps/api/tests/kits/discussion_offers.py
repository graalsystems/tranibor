# SPDX-License-Identifier: Apache-2.0
"""What a discussion of the house assistant is offered: the plugin supply, the fake MCP source, the readers.

Shared by `test_discussion_tools` and `test_ask_sources` (ADR 0277), so neither imports the other.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient

from ..agent_scopes_kit import add_member, as_user
from ..test_agent_sessions import Upstream
from ..test_conversation_runner_tokens import INTERNAL, _turn_state, _turn_token
from .assistant_genericity import AUDIENCE, TOOLS, _served
from .assistant_install import FIXTURE as INVESTMENT
from .assistant_install import ORG, _bind, _install, _member, _plugin

ASK = Path(__file__).resolve().parents[4] / "plugins" / "ask"
ADMIN = "admin@northwind.dev"
MEMBER = "member@northwind.dev"
READER = "reader@northwind.dev"
ISIN = "FR0000120271"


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


def _offered(upstream: Upstream, request: int = 0) -> set[str]:
    (_, sent) = upstream.model.requests[request]
    return {tool["function"]["name"] for tool in sent.get("tools") or []}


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


async def _house(client: AsyncClient) -> None:
    from tranibor_api.services import ask_install

    assert await ask_install.reconcile_all() == [("northwind", "installed")]
    await as_user(client, ADMIN)
    await add_member(client, MEMBER, "contributor")
    await as_user(client, ADMIN)


async def _runner_lists(runner_http: AsyncClient, conversation: str) -> set[str]:
    """What the conversation's owner's runner is offered at its next turn (`sandbox.personal_runner`,
    placement `personal_runner`): the internal tools route, under the turn's token."""
    await _turn_state(conversation, placement="personal_runner", turns=2)
    listed = await runner_http.get(f"{INTERNAL}/{conversation}/tools", headers=_turn_token(conversation, 2))
    assert listed.status_code == 200, listed.text
    return {tool["name"] for tool in listed.json()["tools"]}
