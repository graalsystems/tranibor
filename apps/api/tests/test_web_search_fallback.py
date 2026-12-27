"""Several search engines for one organisation (ADR 0386): the order they are asked in, what happens when one
cannot answer, and what is kept of it. Each engine here is a fake of its own, so that a test says which one
a question reached."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

from .test_network_policy_api import CEILING_URL, _policy, _run

ORG = "/api/v1/orgs/northwind"
QUERY = "python asyncio taskgroup cancellation"
ZERO = {"query_retention_days": 0, "query_reuse": False, "terms_ref": "contract 2026-07"}
BASE = "/api/v1/internal/runs/run-search-many/tools"
MINE = {"engine": "mine", "url": "https://search.example.org/api"}


@pytest.fixture
def engines(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    """One fake per connector type, built in place of the real one."""
    import tranibor_adapters
    from tranibor_adapters.fakes.web_search import FakeSearchBackend
    from tranibor_api.services import web_search

    fakes = {name: FakeSearchBackend() for name in ("brave", "tavily", "staan", "http")}
    real = tranibor_adapters.build

    def build(kind: str, type_name: str, config: dict[str, Any]) -> Any:
        return fakes[type_name] if kind == "web_search" else real(kind, type_name, config)

    monkeypatch.setattr(tranibor_adapters, "build", build)
    monkeypatch.setenv("CONNECTOR_TEST_SEARCH_KEY", "search-key-from-the-vault")
    web_search.forget_failures()
    yield fakes
    web_search.forget_failures()


async def _declare(client: AsyncClient, type_name: str, **config: Any) -> None:
    if type_name == "staan":
        config.setdefault("market", "en-us")
    body = {
        "name": f"search-{type_name}",
        "kind": "web_search",
        "type": type_name,
        "config": {"data_handling": ZERO, **config},
        "secret_refs": {"api_key": "env:CONNECTOR_TEST_SEARCH_KEY"},
    }
    made = await client.post(f"{ORG}/connectors", json=body)
    assert made.status_code == 201, made.text


async def _open(client: AsyncClient, project: dict[str, Any], **ceiling: Any) -> dict[str, str]:
    saved = await client.put(
        f"/api/v1/projects/{project['id']}/policy", json={"yaml": _policy(["docs.example.org"])}
    )
    assert saved.status_code == 200, saved.text
    network = ceiling.pop("network", None)
    body = {"web_search": {"mode": "allow", **ceiling}, **({"network": network} if network else {})}
    stored = await client.put(CEILING_URL, json={"ceiling": body})
    assert stored.status_code == 200, stored.text
    return await _run(project, "run-search-many")


async def _search(client: AsyncClient, headers: dict[str, str], **args: Any) -> dict[str, Any]:
    answer = await client.post(f"{BASE}/web_search", headers=headers, json={"query": QUERY, **args})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def _kept() -> tuple[list[str], dict[str, Any]]:
    """The providers of the ledger's lines, and the last event's payload."""
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger, Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(CostLedger).where(CostLedger.kind == "tool"))).scalars()
        events = (await session.execute(select(Event).where(Event.type == "tranibor.tool.called"))).scalars()
        return [r.provider for r in rows], dict(list(events)[-1].payload)


def _asked(engines: dict[str, Any]) -> dict[str, int]:
    return {name: len(fake.calls) for name, fake in engines.items() if fake.calls}


async def test_the_organisation_says_which_engine_is_asked_first(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    await _declare(client, "brave")
    await _declare(client, "staan", priority=1)
    headers = await _open(client, project)
    answer = await _search(client, headers)
    assert answer["result"]["structuredContent"]["backend"] == "staan", "not the first by name"
    assert _asked(engines) == {"staan": 1}, "a question goes to one engine when it answers"
    providers, event = await _kept()
    assert providers == ["search:staan"] and "search_tried" not in event


async def test_the_next_engine_answers_when_the_first_cannot_and_the_event_says_so(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    from tranibor_adapters.web_search import SearchError

    await _declare(client, "brave", price_usd_per_query=0.005)
    await _declare(client, "staan", priority=1, price_usd_per_query=0.002)
    engines["staan"].errors[QUERY] = SearchError("staan: HTTP 503")
    headers = await _open(client, project)
    answer = await _search(client, headers)
    assert answer["status_code"] == 200
    assert answer["result"]["structuredContent"]["backend"] == "brave"
    providers, event = await _kept()
    assert providers == ["search:brave"], "one search is one line, and one call of the run's cap"
    assert event["provider"] == "search:brave"
    assert event["search_tried"] == [{"provider": "search:staan", "refusal": "upstream"}], (
        "the question reached a second party: the record holds both"
    )
    assert QUERY not in json.dumps(event)

    again = await _search(client, headers)
    assert again["status_code"] == 200
    assert _asked(engines) == {"staan": 1, "brave": 2}, "an engine that just failed is not waited for again"


async def test_an_engine_that_failed_is_still_asked_when_the_other_fails_too(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    await _declare(client, "brave")
    await _declare(client, "staan", priority=1)
    engines["staan"].rate_limited = True
    headers = await _open(client, project)
    assert (await _search(client, headers))["status_code"] == 200
    engines["staan"].rate_limited, engines["brave"].rate_limited = False, True
    answer = await _search(client, headers)
    assert answer["status_code"] == 200, "resting is an order, never a refusal"
    assert answer["result"]["structuredContent"]["backend"] == "staan"


async def test_one_question_reaches_two_engines_at_most(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    for rank, name in enumerate(("staan", "brave", "tavily"), start=1):
        await _declare(client, name, priority=rank)
        engines[name].rate_limited = True
    headers = await _open(client, project)
    answer = await _search(client, headers)
    assert answer["status_code"] == 429 and answer["result"]["retry_after_s"] == 7
    assert _asked(engines) == {"staan": 1, "brave": 1}, "each engine asked is one more party that read it"


async def test_an_engine_outside_the_ceiling_is_never_the_fallback(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    await _declare(client, "staan", priority=1)
    await _declare(client, "brave", data_handling={**ZERO, "query_retention_days": 30})
    await _declare(client, "tavily")
    engines["staan"].rate_limited = True
    headers = await _open(client, project, max_query_retention_days=0, backends=["staan", "brave"])
    assert (await _search(client, headers))["status_code"] == 429
    assert _asked(engines) == {"staan": 1}, "brave keeps too long, tavily is not listed"


async def test_an_engine_the_network_policy_refuses_is_passed_over(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    await _declare(client, "staan", priority=1)
    await _declare(client, "brave")
    headers = await _open(client, project, network={"deny_domains": ["api.staan.ai"]})
    answer = await _search(client, headers)
    assert answer["status_code"] == 200 and _asked(engines) == {"brave": 1}
    _, event = await _kept()
    assert event["search_tried"] == [{"provider": "search:staan", "refusal": "network_policy"}]


async def test_a_query_that_holds_a_secret_reaches_no_engine(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    from tranibor_core.redaction import forget_secrets, remember_secret

    await _declare(client, "staan")
    await _declare(client, "brave")
    headers = await _open(client, project)
    remember_secret("tenant-db-passphrase-77")  # gitleaks:allow
    try:
        answer = await client.post(
            f"{BASE}/web_search", headers=headers, json={"query": "tenant-db-passphrase-77 login"}
        )
    finally:
        forget_secrets()
    assert answer.json()["result"]["type"] == "query_redacted" and _asked(engines) == {}


async def test_an_engine_the_organisation_declares_is_used_once_the_ceiling_names_it(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    await _declare(client, "http", **MINE)
    headers = await _open(client, project)
    closed = await client.post(f"{BASE}/web_search", headers=headers, json={"query": QUERY})
    assert closed.status_code == 404, "an open ceiling that names no backend opens the shipped ones"
    stored = await client.put(
        CEILING_URL, json={"ceiling": {"web_search": {"mode": "allow", "backends": ["http/mine"]}}}
    )
    assert stored.status_code == 200, stored.text
    answer = await _search(client, headers)
    assert answer["result"]["structuredContent"]["backend"] == "http/mine"
    assert (await _kept())[0] == ["search:http/mine"]


async def test_a_bad_declaration_is_refused_when_saved(client: AsyncClient, project: dict[str, Any]) -> None:
    body = {"name": "bad", "kind": "web_search", "type": "http"}
    refused = await client.post(
        f"{ORG}/connectors", json={**body, "config": {**MINE, "url": "https://search.example.org/?key=abc"}}
    )
    assert refused.status_code == 422 and "query string" in refused.text


async def test_a_date_filter_the_engine_does_not_have_is_said_to_the_agent(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    await _declare(client, "staan")
    engines["staan"].dates = False
    headers = await _open(client, project)
    found = (await _search(client, headers, recency="week"))["result"]
    assert "was not applied" in found["structuredContent"]["note"]
    assert "was not applied" in found["content"][0]["text"], "the text block is what the model reads"
    assert "note" not in (await _search(client, headers))["result"]["structuredContent"]
