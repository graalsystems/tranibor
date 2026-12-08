"""An organisation without the `agent-drafter` agent (finding #2703, origin OR-1204-12).

The plugin `authoring`, which ships the agent, may be left out of a deployment's default plugins. The
draft then raised a `DraftingError` that the router answered as a 502 blaming the model gateway. It is
now a 409 with the code `draft_no_drafter` and the plugin to install; a real gateway failure stays 502.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.services import agent_drafts
from tranibor_api.services.agent_drafts import DraftingError

ORG = "/api/v1/orgs/northwind"
REQUEST = {
    "display_name": "Release notes writer",
    "description": "Writes release notes from the pull requests merged since the last tag.",
}


@pytest.fixture(autouse=True)
def _fresh_window() -> None:
    agent_drafts.limiter._windows.clear()


def _no_drafter(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.services import agent_catalogue

    async def nothing(*_: object) -> None:
        return None

    monkeypatch.setattr(agent_catalogue, "catalogue_instructions", nothing)


async def test_drafting_without_a_drafter_is_a_409_naming_the_plugin(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_drafter(monkeypatch)
    refused = await client.post(f"{ORG}/agent-drafts", json=REQUEST)
    assert refused.status_code == 409, refused.text
    problem = refused.json()
    assert problem["code"] == "draft_no_drafter"
    assert "agent-drafter" in problem["detail"] and "authoring" in problem["detail"]
    assert "upstream" not in problem.get("type", ""), "the gateway is not blamed"


async def test_a_gateway_failure_is_still_a_502_with_no_code(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down:
        model = "down"

        async def draft(self, *args: Any) -> dict[str, Any]:
            raise DraftingError("the gateway answered 500: boom")

    monkeypatch.setattr(agent_drafts, "get_drafter", lambda settings=None: Down())
    failed = await client.post(f"{ORG}/agent-drafts", json=REQUEST)
    assert failed.status_code == 502, failed.text
    assert failed.json().get("code") is None


def test_the_error_carries_its_code() -> None:
    assert DraftingError("down").code == agent_drafts.GATEWAY
    assert DraftingError("none", agent_drafts.NO_DRAFTER).code == "no_drafter"
