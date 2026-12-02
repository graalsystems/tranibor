"""What the web-in-a-discussion tests share (S63-72, S63-73, S63-85): a fake search backend and page reader,
the search connector, the ceiling, and the tools a turn was offered."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from ..test_agent_sessions import Upstream, _policy
from ..test_network_policy_api import CEILING_URL
from .conversations import _record, _say

ORG = "/api/v1/orgs/northwind"
KEY = "search-key-from-the-vault"
ZERO = {"query_retention_days": 0, "query_reuse": False, "terms_ref": "contract BRAVE-2026-07, §4"}
THIRTY = {"query_retention_days": 30, "query_reuse": False, "terms_ref": "contract BRAVE-2026-07, §4"}


@pytest.fixture
def backend(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.web_search import FakeSearchBackend

    fake = FakeSearchBackend()
    monkeypatch.setattr(tranibor_adapters, "FAKE_WEB_SEARCH", fake)
    monkeypatch.setenv("CONNECTOR_TEST_SEARCH_KEY", KEY)
    yield fake


async def _search_connector(client: AsyncClient, handling: dict[str, Any] | None = ZERO) -> None:
    config = {"data_handling": handling} if handling is not None else {}
    made = await client.post(
        f"{ORG}/connectors",
        json={
            "name": "search-brave",
            "kind": "web_search",
            "type": "brave",
            "config": config,
            "secret_refs": {"api_key": "env:CONNECTOR_TEST_SEARCH_KEY"},
        },
    )
    assert made.status_code == 201, made.text


async def _ceiling(client: AsyncClient, ceiling: dict[str, Any] | None) -> None:
    if ceiling is not None:
        stored = await client.put(CEILING_URL, json={"ceiling": {"web_search": ceiling}})
        assert stored.status_code == 200, stored.text


async def _offered(upstream: Upstream) -> set[str]:
    (_, last) = upstream.model.requests[-1]
    return {tool["function"]["name"] for tool in last.get("tools") or []}


async def _turn(client: AsyncClient, conversation: str, text: str = "Search for it.") -> None:
    answer = await _say(client, conversation, text)
    assert answer.status_code == 200, answer.text


PAGE_HOST = "docs.example.org"
PAGE = f"https://{PAGE_HOST}/guide"
ELSEWHERE = f"https://{PAGE_HOST}/not-in-the-results"


@pytest.fixture
def pages() -> Iterator[Any]:
    from tranibor_api.services import web_fetch

    fake = web_fetch.FakeWebClient()

    async def resolver(host: str) -> list[str]:
        return ["93.184.216.34"]

    web_fetch.set_web_client(fake)
    web_fetch.set_resolver(resolver)
    web_fetch.clear_robots()
    fake.add(f"https://{PAGE_HOST}/robots.txt", "", content_type="text/plain")
    fake.add(PAGE, "<html><title>Guide</title><body><p>Cancel a TaskGroup with care.</p></body></html>")
    fake.add(ELSEWHERE, "<html><body>never read</body></html>")
    yield fake
    web_fetch.set_web_client(None)
    web_fetch.set_resolver(None)
    web_fetch.clear_robots()


async def _allow_hosts(conversation: str, client: AsyncClient, hosts: list[str]) -> None:
    project_id = (await _record(conversation)).project_id
    await _policy(client, {"id": project_id}, sandbox={"network": {"allow_domains": hosts}})
