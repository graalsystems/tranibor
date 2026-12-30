"""Several search engines for one organisation (ADR 0386): the order they are asked in, what happens when one
cannot answer, and what is kept of it: one ledger line for each engine the question was sent to, none for
one refused before it was asked (finding #3952). Each engine here is a fake of its own, so that a test says
which one a question reached."""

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


NO_KEY = "CONNECTOR_TEST_SEARCH_KEY_NEVER_SET"


async def _declare(client: AsyncClient, type_name: str, *, key: str = "", **config: Any) -> None:
    if type_name == "staan":
        config.setdefault("market", "en-us")
    body = {
        "name": f"search-{type_name}",
        "kind": "web_search",
        "type": type_name,
        "config": {"data_handling": ZERO, **config},
        "secret_refs": {"api_key": f"env:{key or 'CONNECTOR_TEST_SEARCH_KEY'}"},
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


async def _lines() -> list[tuple[str, bool, float]]:
    """The ledger's tool lines, by provider: whether the line names a run, and what it cost."""
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(CostLedger).where(CostLedger.kind == "tool"))).scalars()
        return sorted((r.provider, r.run_id is not None, r.cost_usd) for r in rows)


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
    _, event = await _kept()
    assert await _lines() == [("search:brave", True, 0.005), ("search:staan", False, 0.0)], (
        "one line for each engine the question was sent to: the one that failed costs nothing and is not a "
        "second call of the run, whose cap counts the lines that name it"
    )
    assert event["provider"] == "search:brave"
    assert event["search_tried"] == [{"provider": "search:staan", "refusal": "upstream", "asked": True}], (
        "the question reached a second party: the record holds both"
    )
    assert QUERY not in json.dumps(event)

    again = await _search(client, headers)
    assert again["status_code"] == 200
    assert _asked(engines) == {"staan": 1, "brave": 2}, "an engine that just failed is not waited for again"


async def test_a_question_an_engine_failed_counts_in_its_rate(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    from tranibor_adapters.web_search import SearchError
    from tranibor_api.services import web_search

    await _declare(client, "brave")
    await _declare(client, "staan", priority=1, requests_per_minute=1)
    engines["staan"].errors[QUERY] = SearchError("staan: HTTP 503")
    headers = await _open(client, project)
    assert (await _search(client, headers))["result"]["structuredContent"]["backend"] == "brave"
    assert _asked(engines) == {"staan": 1, "brave": 1}
    web_search.forget_failures()  # another process, where staan does not rest: only its rate holds it
    again = await _search(client, headers)
    assert again["result"]["structuredContent"]["backend"] == "brave"
    assert _asked(engines) == {"staan": 1, "brave": 2}, (
        "the question staan failed was sent: it is the one its `requests_per_minute` allowed this minute"
    )
    _, event = await _kept()
    assert event["search_tried"] == [{"provider": "search:staan", "refusal": "rate_limited", "asked": False}]
    assert [line[0] for line in await _lines()] == ["search:brave", "search:brave", "search:staan"], (
        "refused before it was asked the second time: nothing was sent, no line"
    )


async def test_when_every_engine_fails_each_one_asked_has_its_line(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any]
) -> None:
    await _declare(client, "brave", price_usd_per_query=0.005)
    await _declare(client, "staan", priority=1, price_usd_per_query=0.002)
    engines["staan"].rate_limited = engines["brave"].rate_limited = True
    headers = await _open(client, project)
    answer = await _search(client, headers)
    assert answer["status_code"] == 429 and _asked(engines) == {"staan": 1, "brave": 1}
    assert await _lines() == [("search:brave", False, 0.0), ("search:staan", True, 0.0)], (
        "an engine's own 429 answers a question that was sent: both are counted, neither is spend"
    )
    _, event = await _kept()
    assert event["provider"] == "search:staan", "the refusal returned is the first engine's"
    assert event["search_tried"] == [{"provider": "search:brave", "refusal": "rate_limited", "asked": True}]


#: What stops `staan` before any request leaves, and the refusal the record names for it.
NEVER_REACHED = {"key": "upstream", "declaration": "upstream", "proxy": "proxy_unavailable"}


async def _never_reached(
    client: AsyncClient,
    why: str,
    engines: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    *,
    alone: bool,
    **config: Any,
) -> Any:
    """Declares `staan`, asked first, so that the question cannot leave for it: its key cannot be read, the
    adapter refuses to build its declaration, or the outbound proxy cannot be used. Returns what repairs it.
    The proxy is the organisation's: with a second engine that must answer, the refusal is raised for
    `staan` alone, from its fake."""
    import tranibor_adapters
    from tranibor_adapters.web_search import SearchError
    from tranibor_api.services import web_search
    from tranibor_core.outbound_proxy import OutboundProxyError

    await _declare(client, "staan", priority=1, key=NO_KEY if why == "key" else "", **config)
    if why == "key":
        return lambda: monkeypatch.setenv(NO_KEY, "search-key-from-the-vault")
    if why == "declaration":
        built = tranibor_adapters.build
        refused = {"staan"}

        def build(kind: str, type_name: str, given: dict[str, Any]) -> Any:
            if kind == "web_search" and type_name in refused:
                raise SearchError("staan: `market` is not one this engine serves")
            return built(kind, type_name, given)

        monkeypatch.setattr(tranibor_adapters, "build", build)
        return refused.clear
    unusable = OutboundProxyError("the outbound proxy http://proxy.example.org:3128 cannot be used")
    if not alone:
        engines["staan"].errors[QUERY] = unusable
        return engines["staan"].errors.clear
    scope = web_search.proxy_scope

    def no_proxy(*_: Any) -> Any:
        raise unusable

    monkeypatch.setattr(web_search, "proxy_scope", no_proxy)
    return lambda: monkeypatch.setattr(web_search, "proxy_scope", scope)


@pytest.mark.parametrize("why", sorted(NEVER_REACHED))
async def test_an_engine_the_question_never_left_for_has_no_line_and_keeps_its_rate(
    client: AsyncClient,
    project: dict[str, Any],
    engines: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    why: str,
) -> None:
    from tranibor_api.services import web_search

    await _never_reached(client, why, engines, monkeypatch, alone=True, requests_per_minute=1)
    headers = await _open(client, project)
    for attempt in ("the first time", "again, where it does not rest"):
        answer = await _search(client, headers)
        assert (answer["status_code"], answer["result"]["type"]) == (502, NEVER_REACHED[why]), (
            f"{attempt}: nothing was sent, so its one question a minute is still to be asked"
        )
        web_search.forget_failures()
    providers, event = await _kept()
    assert providers == [], "nothing left for the engine: no line"
    assert event["provider"] == "search:staan" and "search_tried" not in event


@pytest.mark.parametrize("why", sorted(NEVER_REACHED))
async def test_the_next_engine_answers_for_one_the_question_never_left_for(
    client: AsyncClient,
    project: dict[str, Any],
    engines: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    why: str,
) -> None:
    from tranibor_api.services import web_search

    await _declare(client, "brave", price_usd_per_query=0.005)
    repair = await _never_reached(client, why, engines, monkeypatch, alone=False, requests_per_minute=1)
    headers = await _open(client, project)
    assert (await _search(client, headers))["result"]["structuredContent"]["backend"] == "brave"
    _, event = await _kept()
    assert event["search_tried"] == [
        {"provider": "search:staan", "refusal": NEVER_REACHED[why], "asked": False}
    ]
    assert await _lines() == [("search:brave", True, 0.005)], "the engine that answered, and it alone"
    repair()
    web_search.forget_failures()
    assert (await _search(client, headers))["result"]["structuredContent"]["backend"] == "staan", (
        "its one question a minute was not spent on a question that never left"
    )


async def test_an_engine_the_question_never_left_for_is_not_one_of_the_two_asked(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.web_search import SearchError

    await _never_reached(client, "key", engines, monkeypatch, alone=False)
    await _declare(client, "brave", priority=2)
    await _declare(client, "tavily", priority=3)
    engines["brave"].errors[QUERY] = SearchError("brave: HTTP 503")
    headers = await _open(client, project)
    answer = await _search(client, headers)
    assert answer["status_code"] == 200 and answer["result"]["structuredContent"]["backend"] == "tavily", (
        "the question reached brave alone before: tavily is the second party, not the third"
    )
    _, event = await _kept()
    assert event["search_tried"] == [
        {"provider": "search:staan", "refusal": "upstream", "asked": False},
        {"provider": "search:brave", "refusal": "upstream", "asked": True},
    ]
    assert await _lines() == [("search:brave", False, 0.0), ("search:tavily", True, 0.0)]


async def test_the_refusal_is_booked_to_the_first_engine_the_question_left_for(
    client: AsyncClient, project: dict[str, Any], engines: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _never_reached(client, "key", engines, monkeypatch, alone=False)
    await _declare(client, "brave", priority=2)
    engines["brave"].rate_limited = True
    headers = await _open(client, project)
    assert (await _search(client, headers))["status_code"] == 429
    _, event = await _kept()
    assert event["provider"] == "search:brave", "staan comes first and was never asked"
    assert event["search_tried"] == [{"provider": "search:staan", "refusal": "upstream", "asked": False}]
    assert await _lines() == [("search:brave", True, 0.0)]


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
    providers, event = await _kept()
    assert event["search_tried"] == [
        {"provider": "search:staan", "refusal": "network_policy", "asked": False}
    ]
    assert providers == ["search:brave"], "an engine refused before it was asked keeps no line"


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
