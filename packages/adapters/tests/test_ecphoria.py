"""Ecphoria: reads with a short timeout that never block, governed writes, circuit breaker."""

from __future__ import annotations

import httpx
import pytest
from tranibor_adapters.memory.ecphoria import (
    INGEST_BATCH_SIZE,
    EcphoriaMemory,
    MemoryReadError,
    _memory,
)
from tranibor_core.domain import Fact, Provenance

from ._transport import Wire

URL = "http://ecphoria.test"


def memory_for(fil: Wire, **kw: object) -> EcphoriaMemory:
    return EcphoriaMemory(URL, token="tok", client=fil.client(), **kw)  # type: ignore[arg-type]


async def test_the_context_pack_carries_the_tenant_and_translates_the_answer() -> None:
    fil = Wire(
        {
            ("POST", "/api/v1/context-pack"): (
                200,
                {
                    "tokens_estimated": 120,
                    "truncated": True,
                    "memories": [
                        {"id": "m1", "kind": "convention", "subject": "s", "content": "c", "score": 0.9}
                    ],
                    "related_items": [{"key": "K-1", "title": "t"}],
                },
            )
        }
    )
    pack = await memory_for(fil).context_pack("billing", "credit notes", ["src/"], 2000, kinds=["convention"])
    assert pack.tokens_estimated == 120 and pack.truncated and pack.memories[0].id == "m1"
    assert pack.related_items[0].key == "K-1"
    assert fil.requests[0].headers["X-Ecphoria-Tenant"] == "billing"
    assert fil.requests[0].headers["Authorization"] == "Bearer tok"
    assert fil.body(0)["budget_tokens"] == 2000 and fil.body(0)["kinds"] == ["convention"]


async def test_an_outage_returns_an_empty_pack_and_three_open_the_breaker() -> None:
    fil = Wire({("POST", "/api/v1/context-pack"): httpx.ReadTimeout("slow")})
    m = memory_for(fil)
    for _ in range(3):
        pack = await m.context_pack("billing", "q", [], 500)
        assert pack.memories == [] and pack.query == "q"
    assert len(fil.requests) == 3
    await m.context_pack("billing", "q", [], 500)
    assert len(fil.requests) == 3, "breaker open: no more waiting"
    assert (await memory_for(Wire()).context_pack("billing", "q", [], 0)).memories == [], (
        "zero budget: no call"
    )


async def test_a_stage_s_bound_replaces_the_connection_s_read_timeout() -> None:
    """A stage waits longer for its memory than the connection's `read_timeout_ms` (2 s by default): the
    client must not give up first."""
    wire = Wire({("POST", "/api/v1/context-pack"): (200, {"memories": []})})
    memory = memory_for(wire)
    await memory.checked_context_pack("billing", "q", [], 500)
    await memory.checked_context_pack("billing", "q", [], 500, timeout_s=10.0)
    assert [r.extensions["timeout"]["read"] for r in wire.requests] == [2.0, 10.0]
    slow = memory_for(Wire({("POST", "/api/v1/context-pack"): httpx.ReadTimeout("")}))
    with pytest.raises(MemoryReadError, match=r"no answer within 10 s \(ReadTimeout\); the stage's bound"):
        await slow.checked_context_pack("billing", "q", [], 500, timeout_s=10.0)


async def test_a_checked_read_says_why_it_failed() -> None:
    """#3544: the stage still goes on with an empty pack, but the project's health is told why. A timeout's
    own message is empty, so the read names what it waited for."""
    slow = memory_for(Wire({("POST", "/api/v1/context-pack"): httpx.ReadTimeout("")}), read_timeout_ms=300)
    with pytest.raises(MemoryReadError, match=r"no answer within 0.3 s \(ReadTimeout\)"):
        await slow.checked_context_pack("billing", "q", [], 500)
    refused = memory_for(Wire({("POST", "/api/v1/context-pack"): (401, "bad key")}))
    with pytest.raises(MemoryReadError, match="401"):
        await refused.checked_context_pack("billing", "q", [], 500)
    for _ in range(2):
        with pytest.raises(MemoryReadError):
            await slow.checked_context_pack("billing", "q", [], 500)
    with pytest.raises(MemoryReadError, match="three reads in a row"):
        await slow.checked_context_pack("billing", "q", [], 500)
    assert (await memory_for(Wire()).checked_context_pack("billing", "q", [], 0)).memories == [], (
        "zero budget: no read, no failure"
    )


async def test_an_http_error_on_read_never_bubbles_up() -> None:
    fil = Wire({("POST", "/api/v1/context-pack"): (500, "boom")})
    assert (await memory_for(fil).context_pack("billing", "q", [], 100)).memories == []


async def test_writing_a_fact_stores_the_choregos_notions_in_metadata() -> None:
    fil = Wire(
        {
            ("PUT", "/api/v1/memories/by-external-id"): (200, {"id": "m-42"}),
            ("POST", "/api/v1/memories"): (201, {"memory": {"id": "m-43"}, "outcome": "added"}),
        }
    )
    fact = Fact(
        kind="convention",
        subject="tests",
        content="pytest -q",
        external_id="conv-1",
        paths=["tests/"],
        provenance=Provenance(source="orchestrator", run_id="r-1"),
    )
    m = memory_for(fil)
    assert await m.write_fact("billing", fact) == "m-42"
    body = fil.body(0)
    assert (
        body["external_id"] == "conv-1"
        and body["metadata"]["kind"] == "convention"
        and body["metadata"]["paths"] == ["tests/"]
    )
    assert "kind" not in body, "at the root, Ecphoria silently ignored it"
    assert await m.write_fact("billing", Fact(kind="run_lesson", subject="s", content="c")) == "m-43"


async def test_proposing_a_fact_puts_it_on_hold_with_its_provenance() -> None:
    fil = Wire({("POST", "/api/v1/memories"): (201, {"id": "p-1"})})
    prov = Provenance(source="agent", run_id="r-9")
    assert (
        await memory_for(fil).propose_fact("billing", Fact(kind="convention", subject="s", content="c"), prov)
        == "p-1"
    )
    assert fil.requests[0].url.params["status"] == "pending"
    assert fil.body(0)["metadata"]["provenance"]["run_id"] == "r-9"


async def test_the_search_and_the_pending_proposals_are_translated() -> None:
    fil = Wire(
        {
            ("POST", "/api/v1/memories/search"): (
                200,
                {
                    "results": [
                        {
                            "memory": {
                                "id": "m1",
                                "subject": "s",
                                "content": "c",
                                "metadata": {"kind": "incident", "provenance": {"run_id": "r-1"}},
                                "state": "expired",
                            },
                            "score": 0.4,
                        }
                    ]
                },
            ),
            ("GET", "/api/v1/pending"): (
                200,
                {"items": [{"id": "p1", "subject": "s", "content": "c", "state": "pending"}]},
            ),
            ("POST", "/api/v1/pending/p1/accept"): (200, {}),
        }
    )
    m = memory_for(fil)
    (hit,) = await m.search("billing", "q", 5)
    assert (
        hit.kind == "incident" and hit.score == 0.4 and hit.status == "rejected" and hit.proposed_by == "r-1"
    )
    (waiting,) = await m.list_pending("billing")
    assert waiting.status == "pending" and await m.accept_pending("billing", "p1") is True
    assert _memory({"id": "x"}).kind == "other"


async def test_batch_ingestion_and_the_connection_test() -> None:
    fil = Wire({("POST", "/api/v1/memories/batch"): (200, {}), ("GET", "/health"): (200, {"status": "ok"})})
    m = memory_for(fil)
    await m.ingest_events("billing", [])
    assert fil.requests == [], "nothing to ingest, nothing sent"
    await m.ingest_events(
        "billing", [{"subject": "s", "content": "c", "kind": "decision", "external_id": "e-1"}]
    )
    assert fil.body(0)["memories"][0]["metadata"]["provenance"] == {"source": "choregos", "ref": "e-1"}
    assert (await m.test())["ok"] is True
    assert (await memory_for(Wire({("GET", "/health"): (503, "down")})).test())["ok"] is False


async def test_a_large_backlog_is_ingested_in_bounded_batches() -> None:
    """One request per INGEST_BATCH_SIZE memories, in order, none lost: a whole backlog in one request
    outgrew the timeout on every cycle and the project's memory stopped learning (learning, 2026-12-20)."""
    fil = Wire({("POST", "/api/v1/memories/batch"): (200, {})})
    events = [
        {"subject": f"s{i}", "content": "c", "kind": "finding", "external_id": f"f-{i}"}
        for i in range(2 * INGEST_BATCH_SIZE + 3)
    ]
    await memory_for(fil).ingest_events("learning", events)
    sizes = [len(fil.body(i)["memories"]) for i in range(len(fil.requests))]
    assert sizes == [INGEST_BATCH_SIZE, INGEST_BATCH_SIZE, 3]
    refs = [m["metadata"]["provenance"]["ref"] for i in range(len(sizes)) for m in fil.body(i)["memories"]]
    assert refs == [e["external_id"] for e in events]


async def test_named_and_global_memories_travel_in_their_own_tenant_and_namespace() -> None:
    """S40-11: a global memory is the organisation's tenant; every namespace but the project's shared one
    is sent in full in `X-Ecphoria-Namespace`."""
    fil = Wire({("POST", "/api/v1/context-pack"): (200, {})})
    m = memory_for(fil, tenant="billing")
    for namespace in (
        "billing",
        "billing#agent:architect",
        "billing#memory:decisions",
        "org:northwind#memory:lessons",
    ):
        await m.context_pack(namespace, "q", [], 100)
    seen = [(r.headers["X-Ecphoria-Tenant"], r.headers.get("X-Ecphoria-Namespace")) for r in fil.requests]
    assert seen == [
        ("billing", None),
        ("billing", "billing#agent:architect"),
        ("billing", "billing#memory:decisions"),
        ("org:northwind", "org:northwind#memory:lessons"),
    ]


async def test_a_namespace_that_is_none_of_the_four_forms_is_refused() -> None:
    fil = Wire({("POST", "/api/v1/context-pack"): (200, {})})
    with pytest.raises(ValueError, match="malformed"):
        await memory_for(fil).context_pack("org:northwind", "q", [], 100)


def _proposal(memory_id: str) -> dict[str, str]:
    return {"id": memory_id, "subject": "s", "content": "c", "state": "pending"}


async def test_the_review_queue_is_read_page_after_page_by_ecphoria_s_cursor() -> None:
    """ADR 0206: one page per call, the cursor Ecphoria wrote passed back as it is; the whole queue is
    its pages in turn, so the auto-accept rule sees every proposal, not the first 100."""
    fil = Wire(
        {
            ("GET", "/api/v1/pending"): [
                (
                    200,
                    {
                        "items": [_proposal("p1"), _proposal("p2")],
                        "count": 2,
                        "has_more": True,
                        "next_cursor": "c1",
                    },
                ),
                (200, {"items": [_proposal("p3")], "count": 1, "has_more": False, "next_cursor": None}),
                (
                    200,
                    {
                        "items": [_proposal("p1"), _proposal("p2")],
                        "count": 2,
                        "has_more": True,
                        "next_cursor": "c1",
                    },
                ),
                (200, {"items": [_proposal("p3")], "count": 1, "has_more": False, "next_cursor": None}),
            ]
        }
    )
    m = memory_for(fil)
    first = await m.pending_page("billing", limit=2)
    assert ([p.id for p in first.items], first.next_cursor) == (["p1", "p2"], "c1")
    rest = await m.pending_page("billing", limit=2, cursor="c1")
    assert ([p.id for p in rest.items], rest.next_cursor) == (["p3"], None)
    assert [dict(r.url.params) for r in fil.requests] == [{"limit": "2"}, {"limit": "2", "cursor": "c1"}]
    assert [p.id for p in await m.list_pending("billing")] == ["p1", "p2", "p3"]
    assert [r.url.params.get("cursor") for r in fil.requests[2:]] == [None, "c1"]


async def test_a_cursor_ecphoria_refuses_is_an_invalid_cursor() -> None:
    from tranibor_adapters.errors import UpstreamError
    from tranibor_adapters.memory import InvalidCursorError

    fil = Wire({("GET", "/api/v1/pending"): (400, {"code": "INVALID_CURSOR"})})
    with pytest.raises(InvalidCursorError):
        await memory_for(fil).pending_page("billing", limit=2, cursor="forged")
    with pytest.raises(UpstreamError):  # without a cursor, a 400 is Ecphoria's failure, not the caller's
        await memory_for(fil).pending_page("billing", limit=2)


async def test_an_ecphoria_without_a_paged_queue_gives_its_one_page() -> None:
    fil = Wire({("GET", "/api/v1/pending"): (200, {"items": [_proposal("p1")], "count": 1})})
    page = await memory_for(fil).pending_page("billing", limit=50)
    assert ([p.id for p in page.items], page.next_cursor) == (["p1"], None)


def test_the_by_id_tools_follow_the_deployment_s_variable_and_not_its_former_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#2388: the chart writes `TRANIBOR_MEMORY_SCOPED_BY_ID`. The former name was adopted under it for
    ADR 0176's R4 window, which closed with 0.34.0: set alone, it turns nothing on."""
    from tranibor_adapters.registry import build

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.delenv("TRANIBOR_MEMORY_SCOPED_BY_ID", raising=False)
    monkeypatch.setenv("CHOREGOS_MEMORY_SCOPED_BY_ID", "1")  # compat-ok
    assert build("memory", "ecphoria").scoped_by_id is False
    monkeypatch.setenv("TRANIBOR_MEMORY_SCOPED_BY_ID", "1")
    assert build("memory", "ecphoria").scoped_by_id is True
    assert build("memory", "ecphoria", {"scoped_by_id": False}).scoped_by_id is False


async def test_a_read_that_takes_the_time_of_an_embedding_reaches_the_run() -> None:
    """Ecphoria embeds the query through the model gateway before it searches: 0.9 to 1.3 s on an operator's
    production instance (2026-12-21). The former 300 ms default gave every run an empty pack for a month."""
    import asyncio

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.9)
        memory = {"id": "m1", "kind": "run_lesson", "subject": "s", "content": "c", "score": 0.8}
        return httpx.Response(200, json={"memories": [memory]})

    memory = EcphoriaMemory(URL, token="tok", client=httpx.AsyncClient(transport=httpx.MockTransport(slow)))
    pack = await memory.context_pack("learning", "a query", [], 2000)
    assert [m.id for m in pack.memories] == ["m1"]


def test_the_deployment_sets_the_read_timeout_and_a_project_s_connection_overrides_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_adapters.registry import build

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.delenv("TRANIBOR_MEMORY_READ_TIMEOUT_MS", raising=False)
    assert build("memory", "ecphoria").read_timeout == 2.0
    monkeypatch.setenv("TRANIBOR_MEMORY_READ_TIMEOUT_MS", "3500")
    assert build("memory", "ecphoria").read_timeout == 3.5
    assert build("memory", "ecphoria", {"read_timeout_ms": 800}).read_timeout == 0.8
