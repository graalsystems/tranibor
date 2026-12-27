"""A search engine as a declaration (ADR 0386): Staan, and `http`, the one an organisation declares.

The declaration says where to ask and where the results are; what it cannot do is what these tests hold:
choose what is sent, put a key in clear, pass an unexpected answer for "no result", reach Firecrawl's cloud.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from tranibor_adapters import egress_hosts, validate_config
from tranibor_adapters.web_search import HttpEngineSearch, SearchError, StaanSearch, declared
from tranibor_core.web_search import DataHandling

KEY = "search-key-under-test"
HIT = {"title": "A", "url": "https://docs.example.org/a", "snippet": "about  a"}


def _wire(body: Any, seen: list[httpx.Request], status: int = 200) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)

    return httpx.MockTransport(answer)


def _http(config: dict[str, Any], body: Any, seen: list[httpx.Request], **options: Any) -> HttpEngineSearch:
    declared_ = {"engine": "mine", "url": "https://search.example.org/api", **config}
    return HttpEngineSearch(config=declared_, transport=_wire(body, seen), **options)


async def test_staan_is_asked_for_its_market_with_the_key_in_a_header() -> None:
    seen: list[httpx.Request] = []
    body = {"search_id": "x", "query": {"q": "tva"}, "web": {"results": [HIT, {**HIT, "url": "ftp://x"}]}}
    staan = StaanSearch(api_key=KEY, market="en-gb", transport=_wire(body, seen))
    found = await staan.search("vat rates", max_results=3, site="docs.example.org", recency="week")
    assert found == [{"title": "A", "url": "https://docs.example.org/a", "snippet": "about a"}]
    sent = seen[0]
    assert (sent.method, sent.url.host, sent.url.path) == ("GET", "api.staan.ai", "/v2/search/web")
    assert dict(sent.url.params) == {
        "q": "vat rates site:docs.example.org",
        "count": "10",
        "market": "en-gb",
    }, "no page content is asked for, and no filter it does not have"
    assert sent.headers["Authorization"] == f"Bearer {KEY}"
    assert not staan.filters_by_date("week"), "so the caller can say that `recency` was not applied"
    with pytest.raises(SearchError, match="no api_key"):
        await StaanSearch(market="en-us", transport=_wire(body, seen)).search("q")
    assert len(seen) == 1


async def test_two_staan_connectors_do_not_share_their_market() -> None:
    seen: list[httpx.Request] = []
    for market in ("de-de", "fr-fr"):
        await StaanSearch(api_key=KEY, market=market, transport=_wire({}, seen)).search("q")
    assert [r.url.params["market"] for r in seen] == ["de-de", "fr-fr"]


@pytest.mark.parametrize("config", [{}, {"market": ""}, {"market": "xx-xx"}])
def test_the_market_is_the_organisation_s_choice_never_the_engine_s_default(
    config: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters import build, spec_of

    monkeypatch.setattr("tranibor_adapters.registry.fakes_enabled", lambda: False)  # the real type
    with pytest.raises(SearchError, match="market"):
        build("web_search", "staan", {"api_key": KEY, **config})
    spec = spec_of("web_search", "staan")
    assert spec is not None and spec.config_schema["required"] == ["market"]


def test_what_is_not_settled_by_the_published_terms_stays_unknown() -> None:
    staan = declared("staan")
    assert (staan.query_retention_days, staan.query_reuse, staan.region) == (None, None, None)
    assert staan.terms_ref and "2026-12-27" in staan.terms_ref
    assert declared("http") == DataHandling(), "nothing is known of an engine the organisation declares"


async def test_a_declared_engine_is_asked_and_read_as_its_declaration_says() -> None:
    seen: list[httpx.Request] = []
    body = {"data": {"hits": [{"name": "A", "link": {"href": HIT["url"]}, "text": "t", "on": "2026-01-02"}]}}
    engine = _http(
        {
            "method": "POST",
            "query_param": "query",
            "count_param": "limit",
            "fixed_params": {"lang": "en"},
            "auth_header": "X-Key",
            "auth_scheme": "none",
            "results_path": "data.hits",
            "title_field": "name",
            "url_field": "link.href",
            "snippet_field": "text",
            "date_field": "on",
            "recency_param": "since",
            "recency_week": "7d",
        },
        body,
        seen,
        api_key=KEY,
    )
    found = await engine.search("asyncio", max_results=4, recency="week")
    assert found == [{"title": "A", "url": HIT["url"], "snippet": "t", "published_at": "2026-01-02"}]
    assert json.loads(seen[0].content) == {"query": "asyncio", "limit": 4, "lang": "en", "since": "7d"}
    assert seen[0].headers["X-Key"] == KEY and "Authorization" not in seen[0].headers
    assert engine.filters_by_date("week") and not engine.filters_by_date("day"), "only what it declared"
    assert engine.name == "http/mine"


async def test_the_defaults_read_a_metasearch_engine_without_a_key() -> None:
    seen: list[httpx.Request] = []
    config = {"fixed_params": {"format": "json"}, "snippet_field": "content"}
    found = await _http(config, {"results": [{**HIT, "content": "c"}]}, seen).search("q")
    assert found == [{"title": "A", "url": HIT["url"], "snippet": "c"}]
    assert dict(seen[0].url.params) == {"q": "q", "format": "json"}
    assert "Authorization" not in seen[0].headers


@pytest.mark.parametrize("body", [{}, {"results": None}, {"results": {"a": 1}}, ["x"], "x"])
async def test_an_answer_the_declaration_does_not_describe_is_an_error_not_no_result(body: Any) -> None:
    with pytest.raises(SearchError, match=r"http/mine: the answer holds no list at `results`"):
        await _http({}, body, []).search("q")


async def test_an_engine_that_found_nothing_is_no_error() -> None:
    assert await _http({}, {"results": []}, []).search("q") == []


@pytest.mark.parametrize(
    ("config", "why"),
    [
        ({"url": "http://search.example.org/api"}, "must be https"),
        ({"url": "ftp://search.example.org"}, "https address"),
        ({"url": "https:///search"}, "https address"),
        ({"url": "https://search.example.org:port/"}, "not a valid address"),
        ({"url": "https://user:pw@search.example.org/"}, "no credentials"),
        ({"url": "https://search.example.org/?key=abc"}, "no credentials"),
        ({"url": "https://api.firecrawl.dev/v1/search"}, "Firecrawl's cloud"),
        ({"url": "http://firecrawl.dev/", "internal": True}, "Firecrawl's cloud"),
        ({"engine": "My Engine"}, "engine"),
        ({"engine": ""}, "engine"),
        ({"method": "PUT"}, "method"),
        ({"query_param": "q&key=1"}, "query_param"),
        ({"fixed_params": {"q": "always this"}}, "cannot set"),
        ({"fixed_params": {"n": 3}}, "fixed_params"),
        ({"auth_header": "Host"}, "header"),
        ({"auth_header": "X-Key\r\nX-Other"}, "header"),
        ({"auth_scheme": "Bearer x"}, "auth_scheme"),
    ],
)
def test_a_declaration_that_would_mislead_or_leak_is_refused_when_saved_and_when_built(
    config: dict[str, Any], why: str
) -> None:
    full = {"engine": "mine", "url": "https://search.example.org/api", **config}
    with pytest.raises(SearchError, match=why):
        validate_config("web_search", "http", full)
    with pytest.raises(SearchError, match=why):
        HttpEngineSearch(config=full)


async def test_an_engine_of_the_own_network_may_use_http_and_does_not_leave_by_the_proxy() -> None:
    from tranibor_adapters.http.proxy import ProxyRoutingTransport

    seen: list[httpx.Request] = []
    internal = _http({"url": "http://search.internal:8080/search", "internal": True}, {"results": []}, seen)
    await internal.search("q")
    assert str(seen[0].url) == "http://search.internal:8080/search?q=q"
    assert not isinstance(internal._client._transport, ProxyRoutingTransport)
    assert isinstance(_http({}, {}, [])._client._transport, ProxyRoutingTransport), (
        "any other goes through it"
    )
    assert egress_hosts("web_search", "http", {"url": "http://search.internal:8080/search"}) == [
        ("search.internal", 8080)
    ]
