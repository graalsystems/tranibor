"""The Ecphoria knowledge-index client (ADR 0291, contracts C3) against a scripted transport."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import structlog
from tranibor_adapters.knowledge_index import (
    IndexFilters,
    IndexRefusedError,
    IndexUnavailableError,
)
from tranibor_adapters.knowledge_index import ecphoria as module
from tranibor_adapters.knowledge_index.ecphoria import EcphoriaKnowledgeIndex

from ._transport import Wire

URL = "http://ecphoria.test"
HIT = {
    "path": "confluence/acme.atlassian.net/ENG/100",
    "section": "Deploy > Rollback",
    "ordinal": 2,
    "excerpt": "x" * 700,
    "score": 0.5,
    "title": "Deploy",
    "url": "https://acme.atlassian.net/wiki/100",
    "source": "confluence",
    "container": "ENG",
    "modified_at": "2026-11-30T10:00:00Z",
}


def index_for(wire: Wire, **kw: object) -> EcphoriaKnowledgeIndex:
    return EcphoriaKnowledgeIndex(URL, token="tok-SECRET", tenant="acme", client=wire.client(), **kw)  # type: ignore[arg-type]


async def test_a_search_has_the_shape_of_the_contract_and_passes_principals_verbatim() -> None:
    wire = Wire({("POST", "/api/v1/documents/search"): (200, {"mode": "hybrid", "hits": [HIT]})})
    principals = ["user:a@x.fr", "group:G-1", "org:all", "User:Mixed@X.fr"]
    result = await index_for(wire).search(
        project="kb",
        query="rollback",
        k=5,
        principals=principals,
        filters=IndexFilters(
            sources=("confluence",),
            containers=("ENG",),
            langs=("fr",),
            labels=("ops",),
            modified_after=datetime(2026, 1, 1, tzinfo=UTC),
            path_prefix="confluence/acme.atlassian.net/",
        ),
    )
    request = wire.requests[0]
    assert (request.method, request.url.path) == ("POST", "/api/v1/documents/search")
    assert request.headers["Authorization"] == "Bearer tok-SECRET"
    assert request.headers["X-Ecphoria-Tenant"] == "acme"
    assert wire.body(0) == {
        "query": "rollback",
        "k": 5,
        "project": "kb",
        "principals": principals,
        "filters": {
            "sources": ["confluence"],
            "containers": ["ENG"],
            "langs": ["fr"],
            "labels": ["ops"],
            "modified_after": "2026-01-01T00:00:00+00:00",
            "path_prefix": "confluence/acme.atlassian.net/",
        },
    }
    assert result.mode == "hybrid"
    hit = result.hits[0]
    assert (hit.path, hit.section, hit.ordinal, hit.score) == (HIT["path"], "Deploy > Rollback", 2, 0.5)
    assert (hit.title, hit.source, hit.container) == ("Deploy", "confluence", "ENG")
    assert hit.modified_at == datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    assert len(hit.excerpt) == 600


async def test_no_principals_are_sent_as_an_empty_list_never_omitted_or_invented() -> None:
    wire = Wire({("POST", "/api/v1/documents/search"): (200, {"mode": "lexical", "hits": []})})
    result = await index_for(wire).search(project="kb", query="q", k=3, principals=[], filters=IndexFilters())
    assert wire.body(0)["principals"] == [] and wire.body(0)["filters"] == {}
    assert result.hits == ()


@pytest.mark.parametrize(("asked", "sent"), [(0, 1), (-4, 1), (1, 1), (20, 20), (500, 20)])
async def test_k_is_clamped_to_one_through_twenty(asked: int, sent: int) -> None:
    wire = Wire({("POST", "/api/v1/documents/search"): (200, {"hits": []})})
    await index_for(wire).search(project="kb", query="q", k=asked, principals=[], filters=IndexFilters())
    assert wire.body(0)["k"] == sent


async def test_a_read_sends_the_section_and_the_principals_and_returns_the_document() -> None:
    wire = Wire(
        {
            ("POST", "/api/v1/documents/read"): (
                200,
                {"path": "p/1", "title": "T", "url": "https://u", "markdown": "# T\nbody", "sections": ["T"]},
            )
        }
    )
    document = await index_for(wire).read(
        project="kb", path="p/1", section="T > Sub", principals=["user:a@x.fr"]
    )
    assert wire.body(0) == {
        "project": "kb",
        "path": "p/1",
        "principals": ["user:a@x.fr"],
        "section": "T > Sub",
    }
    assert document is not None
    assert (document.path, document.title, document.markdown, document.sections) == (
        "p/1",
        "T",
        "# T\nbody",
        ("T",),
    )


async def test_a_read_without_a_section_omits_it() -> None:
    wire = Wire({("POST", "/api/v1/documents/read"): (200, {"path": "p/1", "markdown": "m"})})
    document = await index_for(wire).read(project="kb", path="p/1", section=None, principals=[])
    assert "section" not in wire.body(0) and document is not None and document.title is None


async def test_a_read_sends_the_scope_filters_only_when_there_are_some() -> None:
    wire = Wire({("POST", "/api/v1/documents/read"): (200, {"path": "p/1", "markdown": "m"})})
    index = index_for(wire)
    scoped = IndexFilters(sources=("confluence",), containers=("ENG",))
    await index.read(project="kb", path="p/1", section=None, principals=[], filters=scoped)
    assert wire.body(0)["filters"] == {"sources": ["confluence"], "containers": ["ENG"]}
    await index.read(project="kb", path="p/1", section=None, principals=[], filters=IndexFilters())
    await index.read(project="kb", path="p/1", section=None, principals=[])
    assert "filters" not in wire.body(1) and "filters" not in wire.body(2)


async def test_a_404_on_read_is_none_and_does_not_count_against_the_index() -> None:
    wire = Wire(
        {("POST", "/api/v1/documents/read"): (404, {"error": {"code": "NOT_FOUND", "message": "no"}})}
    )
    index = index_for(wire)
    for _ in range(5):
        assert await index.read(project="kb", path="p", section=None, principals=[]) is None
    assert len(wire.requests) == 5, "a 404 never opens the circuit"


async def test_stats_is_a_get_with_the_project_and_is_parsed() -> None:
    wire = Wire(
        {
            ("GET", "/api/v1/documents/stats"): (
                200,
                {
                    "documents": 3,
                    "sections": 9,
                    "restricted": 2,
                    "by_source": {"confluence": 3},
                    "by_container": {"ENG": 3},
                    "last_ingest_at": "2026-12-01T08:00:00Z",
                },
            )
        }
    )
    stats = await index_for(wire).stats(project="kb")
    assert wire.requests[0].url.params["project"] == "kb"
    assert (stats.documents, stats.sections, stats.restricted) == (3, 9, 2)
    assert dict(stats.by_source) == {"confluence": 3} and dict(stats.by_container) == {"ENG": 3}
    assert stats.last_ingest_at == datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


async def test_a_data_envelope_is_unwrapped_and_a_bare_body_is_read_as_it_is() -> None:
    wire = Wire({("GET", "/api/v1/documents/stats"): (200, {"data": {"documents": 7}})})
    assert (await index_for(wire).stats(project="kb")).documents == 7
    wire = Wire({("GET", "/api/v1/documents/stats"): (200, {"documents": 8})})
    assert (await index_for(wire).stats(project="kb")).documents == 8


async def test_a_missing_tenant_and_token_send_no_header() -> None:
    wire = Wire({("GET", "/health"): (200, {"status": "ok"})})
    index = EcphoriaKnowledgeIndex(URL, client=wire.client())
    assert await index.health() is True
    assert "Authorization" not in wire.requests[0].headers
    assert "X-Ecphoria-Tenant" not in wire.requests[0].headers


@pytest.mark.parametrize("status", [401, 403])
async def test_a_refused_credential_or_role_is_named_and_does_not_trip_the_circuit(status: int) -> None:
    wire = Wire(
        {("POST", "/api/v1/documents/search"): (status, {"error": {"code": "FORBIDDEN", "message": "role"}})}
    )
    index = index_for(wire)
    for _ in range(4):
        with pytest.raises(IndexRefusedError, match="FORBIDDEN"):
            await index.search(
                project="kb", query="q", k=1, principals=["user:a@x.fr"], filters=IndexFilters()
            )
    assert len(wire.requests) == 4


@pytest.mark.parametrize(
    "reply",
    [
        (500, "boom"),
        (503, {"error": {"code": "X", "message": "down"}}),
        httpx.ConnectError("no route"),
        httpx.ReadTimeout("slow"),
    ],
)
async def test_a_server_error_a_network_failure_or_a_timeout_is_unavailable(reply: object) -> None:
    wire = Wire({("POST", "/api/v1/documents/read"): reply})  # type: ignore[dict-item]
    with pytest.raises(IndexUnavailableError):
        await index_for(wire).read(project="kb", path="p", section=None, principals=[])


async def test_a_400_is_unavailable_but_is_not_an_outage() -> None:
    wire = Wire({("POST", "/api/v1/documents/search"): (400, {"error": {"code": "BAD", "message": "k"}})})
    index = index_for(wire)
    for _ in range(4):
        with pytest.raises(IndexUnavailableError):
            await index.search(project="kb", query="q", k=1, principals=[], filters=IndexFilters())
    assert len(wire.requests) == 4


async def test_three_failures_open_the_circuit_for_thirty_seconds_then_one_success_closes_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [1000.0]
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    wire = Wire(
        {
            ("POST", "/api/v1/documents/search"): [
                httpx.ReadTimeout("slow"),
                (500, "boom"),
                httpx.ConnectError("down"),
                (200, {"mode": "lexical", "hits": []}),
            ]
        }
    )
    index = index_for(wire)
    for _ in range(3):
        with pytest.raises(IndexUnavailableError):
            await index.search(project="kb", query="q", k=1, principals=[], filters=IndexFilters())
    assert len(wire.requests) == 3
    with pytest.raises(IndexUnavailableError, match="circuit open"):
        await index.search(project="kb", query="q", k=1, principals=[], filters=IndexFilters())
    assert len(wire.requests) == 3, "open: no call leaves"
    now[0] += 29.0
    with pytest.raises(IndexUnavailableError, match="circuit open"):
        await index.read(project="kb", path="p", section=None, principals=[])
    now[0] += 2.0
    assert (
        await index.search(project="kb", query="q", k=1, principals=[], filters=IndexFilters())
    ).hits == ()
    assert len(wire.requests) == 4
    # closed again: the failure count restarted
    wire.routes[("POST", "/api/v1/documents/search")] = (500, "boom")
    for _ in range(2):
        with pytest.raises(IndexUnavailableError, match=r"→ 500"):
            await index.search(project="kb", query="q", k=1, principals=[], filters=IndexFilters())


async def test_a_success_between_failures_resets_the_count() -> None:
    wire = Wire(
        {
            ("POST", "/api/v1/documents/search"): [
                (500, "x"),
                (500, "x"),
                (200, {"hits": []}),
                (500, "x"),
                (500, "x"),
                (200, {"hits": []}),
            ]
        }
    )
    index = index_for(wire)
    for expect_failure in (True, True, False, True, True, False):
        if expect_failure:
            with pytest.raises(IndexUnavailableError, match=r"→ 500"):
                await index.search(project="kb", query="q", k=1, principals=[], filters=IndexFilters())
        else:
            await index.search(project="kb", query="q", k=1, principals=[], filters=IndexFilters())
    assert len(wire.requests) == 6


async def test_health_is_a_boolean_and_never_raises() -> None:
    assert await index_for(Wire({("GET", "/health"): (200, {"status": "ok"})})).health() is True
    assert await index_for(Wire({("GET", "/health"): (503, None)})).health() is False
    assert await index_for(Wire({("GET", "/health"): httpx.ConnectError("x")})).health() is False


async def test_the_token_and_the_principals_are_never_logged_nor_put_in_an_error() -> None:
    wire = Wire({("POST", "/api/v1/documents/search"): httpx.ConnectError("no route")})
    with structlog.testing.capture_logs() as logs, pytest.raises(IndexUnavailableError) as raised:
        await index_for(wire).search(
            project="kb", query="q", k=1, principals=["user:secret@x.fr"], filters=IndexFilters()
        )
    rendered = repr(logs) + str(raised.value)
    assert "tok-SECRET" not in rendered and "secret@x.fr" not in rendered
