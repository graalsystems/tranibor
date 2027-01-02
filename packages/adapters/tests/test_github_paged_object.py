"""`GitHubClient.paginate_object` and the `paged` route of the shared Wire: an object answer, paged."""

from __future__ import annotations

import httpx
import pytest
from tranibor_adapters.errors import UpstreamError
from tranibor_adapters.fakes.wire import Wire, paged
from tranibor_adapters.github.client import GitHubClient

API = "https://api.github.test"
PATH = "/repos/northwind/x/commits/abc/check-runs"


def _client(wire: Wire) -> GitHubClient:
    return GitHubClient(token="t", base_url=API, graphql_url=f"{API}/graphql", client=wire.client())


def _items(n: int) -> list[dict[str, int]]:
    return [{"i": i} for i in range(n)]


def _pages(wire: Wire) -> list[tuple[str, str]]:
    return [(r.url.params["page"], r.url.params["per_page"]) for r in wire.requests]


async def _get(wire: Wire, query: str = "") -> httpx.Response:
    async with wire.client() as client:
        return await client.get(f"{API}{PATH}{query}")


# --- the paged route ---------------------------------------------------------------------------------------


async def test_paged_serves_30_by_default_and_announces_the_count() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(37))})
    body = (await _get(wire)).json()
    assert len(body["check_runs"]) == 30
    assert body["total_count"] == 37


async def test_paged_honours_per_page_and_page_and_caps_at_100() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(250))})
    second = (await _get(wire, "?per_page=10&page=2")).json()["check_runs"]
    assert [i["i"] for i in second] == list(range(10, 20))
    assert len((await _get(wire, "?per_page=500")).json()["check_runs"]) == 100


async def test_paged_obeys_a_lower_max_per_page_and_is_empty_past_the_end() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(37), max_per_page=30)})
    assert len((await _get(wire, "?per_page=100")).json()["check_runs"]) == 30
    assert len((await _get(wire, "?per_page=100&page=2")).json()["check_runs"]) == 7
    assert (await _get(wire, "?per_page=100&page=3")).json()["check_runs"] == []


async def test_paged_can_force_or_omit_the_count_and_serve_a_bare_list() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(3), total_count=9)})
    assert (await _get(wire)).json()["total_count"] == 9
    wire = Wire({("GET", PATH): paged("check_runs", _items(3), announce=False)})
    assert "total_count" not in (await _get(wire)).json()
    wire = Wire({("GET", PATH): paged(None, _items(3))})
    assert (await _get(wire)).json() == _items(3)


# --- paginate_object ---------------------------------------------------------------------------------------


async def test_paginate_object_reads_every_page_and_returns_the_announced_count() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(37), max_per_page=30)})
    items, total = await _client(wire).paginate_object(PATH, "check_runs", repo="northwind/x")
    assert items == _items(37)
    assert total == 37
    assert _pages(wire) == [("1", "100"), ("2", "100")]


async def test_a_full_page_of_exactly_the_count_sends_no_second_request() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(100))})
    items, _ = await _client(wire).paginate_object(PATH, "check_runs")
    assert len(items) == 100
    assert len(wire.requests) == 1
    wire = Wire({("GET", PATH): paged("check_runs", _items(101))})
    items, _ = await _client(wire).paginate_object(PATH, "check_runs")
    assert len(items) == 101
    assert len(wire.requests) == 2


async def test_an_empty_page_stops_it_short_of_the_announced_count() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(30), total_count=37, max_per_page=30)})
    items, total = await _client(wire).paginate_object(PATH, "check_runs")
    assert (len(items), total) == (30, 37)
    assert len(wire.requests) == 2  # a short page does not stop it; the empty second does


async def test_a_short_page_stops_it_when_nothing_is_announced() -> None:
    wire = Wire({("GET", PATH): paged("check_runs", _items(37), announce=False, max_per_page=30)})
    items, total = await _client(wire).paginate_object(PATH, "check_runs")
    assert (len(items), total) == (30, None)
    assert len(wire.requests) == 1


async def test_the_page_bound_ends_an_announcement_that_cannot_be_reached() -> None:
    wire = Wire({("GET", PATH): lambda request: (200, {"check_runs": _items(100), "total_count": 10**6})})
    items, total = await _client(wire).paginate_object(PATH, "check_runs")
    assert len(items) == 5000
    assert total == 10**6
    assert len(wire.requests) == 50


async def test_a_tolerated_status_counts_on_page_one_only() -> None:
    for status in (403, 404):
        wire = Wire({("GET", PATH): (status, {"message": "no"})})
        got = await _client(wire).paginate_object(PATH, "check_runs", first_page_tolerates=(403, 404))
        assert got == ([], None)
    replies = [(200, {"check_runs": _items(100), "total_count": 150}), (403, {"message": "no"})]
    wire = Wire({("GET", PATH): replies})
    with pytest.raises(UpstreamError):
        await _client(wire).paginate_object(PATH, "check_runs", first_page_tolerates=(403, 404))
    wire = Wire({("GET", PATH): (401, {"message": "x"})})
    with pytest.raises(UpstreamError):
        await _client(wire).paginate_object(PATH, "check_runs", first_page_tolerates=(403, 404))


async def test_paginate_still_reads_a_bare_list_of_100_plus_1() -> None:
    wire = Wire({("GET", PATH): paged(None, _items(101))})
    assert len(await _client(wire).paginate(PATH)) == 101
