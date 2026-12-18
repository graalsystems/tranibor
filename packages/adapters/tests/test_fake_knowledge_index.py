"""`FakeKnowledgeIndex` applies the contract's visibility rule and filters for real (ADR 0291, C1/C3)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from tranibor_adapters.fakes.knowledge_index import FakeKnowledgeIndex, split_sections, visible
from tranibor_adapters.knowledge_index import IndexFilters, IndexUnavailableError

GUIDE = (
    "# Guide\nintro words\n\n## Deploy\nrollback with argo\n\n### Canary\nrollback slowly\n\n## Other\nlunch"
)


async def search(fake: FakeKnowledgeIndex, query: str, principals: list[str], **kw: object) -> list[str]:
    result = await fake.search(
        project="kb",
        query=query,
        k=int(kw.pop("k", 20)),
        principals=principals,  # type: ignore[call-overload]
        filters=kw.pop("filters", IndexFilters()),  # type: ignore[arg-type]
    )
    return [f"{h.path}#{h.section}" for h in result.hits]


@pytest.mark.parametrize(
    ("acl", "principals", "expected"),
    [
        (None, [], True),
        (None, ["user:a@x.fr"], True),
        ([], [], False),
        ([], ["user:a@x.fr", "org:all"], False),
        (["user:a@x.fr"], [], False),
        (["user:a@x.fr"], ["user:a@x.fr"], True),
        (["user:a@x.fr", "group:g1"], ["group:g1"], True),
        (["user:a@x.fr"], ["user:b@x.fr", "org:all"], False),
        (["org:all"], ["org:all"], True),
        (["user:a@x.fr"], ["User:A@X.fr"], False),
    ],
)
def test_the_visibility_rule(acl: list[str] | None, principals: list[str], expected: bool) -> None:
    assert visible(acl, principals) is expected


def test_sections_are_heading_trails_in_order() -> None:
    assert [(s.ordinal, s.trail) for s in split_sections(GUIDE)] == [
        (0, "Guide"),
        (1, "Guide > Deploy"),
        (2, "Guide > Deploy > Canary"),
        (3, "Guide > Other"),
    ]
    assert [s.trail for s in split_sections("preamble\n# A\nx")] == ["", "A"]


async def test_the_acl_decides_what_a_search_returns() -> None:
    fake = FakeKnowledgeIndex()
    fake.put("kb", "open", "# Open\nrollback", acl=None)
    fake.put("kb", "alice", "# Alice\nrollback", acl=["user:alice@x.fr"])
    fake.put("kb", "devs", "# Devs\nrollback", acl=["group:devs"])
    fake.put("kb", "nobody", "# Nobody\nrollback", acl=[])
    assert await search(fake, "rollback", []) == ["open#Open"]
    assert await search(fake, "rollback", ["user:alice@x.fr"]) == ["alice#Alice", "open#Open"]
    assert await search(fake, "rollback", ["user:alice@x.fr", "group:devs", "org:all"]) == [
        "alice#Alice",
        "devs#Devs",
        "open#Open",
    ]
    assert await search(fake, "rollback", ["user:bob@x.fr"]) == ["open#Open"], (
        "a principal that matches nothing"
    )
    assert "nobody#Nobody" not in await search(
        fake, "rollback", ["user:alice@x.fr", "group:devs", "org:all", ""]
    )


async def test_a_document_the_caller_may_not_see_reads_like_an_absent_one() -> None:
    fake = FakeKnowledgeIndex()
    fake.put("kb", "secret", "# S\nbody", acl=["user:alice@x.fr"])
    assert await fake.read(project="kb", path="secret", section=None, principals=["user:bob@x.fr"]) is None
    assert await fake.read(project="kb", path="secret", section=None, principals=[]) is None
    assert await fake.read(project="kb", path="missing", section=None, principals=["user:alice@x.fr"]) is None
    document = await fake.read(project="kb", path="secret", section=None, principals=["user:alice@x.fr"])
    assert document is not None and document.markdown == "# S\nbody"


async def test_a_read_outside_the_filters_is_absent_like_an_invisible_document() -> None:
    fake = FakeKnowledgeIndex()
    fake.put("kb", "eng/1", "# E\nbody", facets={"source": "confluence", "container": "ENG"})
    fake.put("kb", "hr/1", "# H\nbody", facets={"source": "confluence", "container": "HR"})
    scope = IndexFilters(containers=("ENG",))
    assert await fake.read(project="kb", path="eng/1", section=None, principals=[], filters=scope) is not None
    assert await fake.read(project="kb", path="hr/1", section=None, principals=[], filters=scope) is None
    assert await fake.read(project="kb", path="hr/1", section=None, principals=[]) is not None


async def test_a_read_selects_a_section_and_lists_the_trails() -> None:
    fake = FakeKnowledgeIndex()
    fake.put("kb", "g", GUIDE, facets={"url": "https://u/g"})
    whole = await fake.read(project="kb", path="g", section=None, principals=[])
    assert whole is not None and whole.markdown == GUIDE and whole.url == "https://u/g"
    assert whole.title == "Guide"
    assert whole.sections == ("Guide", "Guide > Deploy", "Guide > Deploy > Canary", "Guide > Other")
    part = await fake.read(project="kb", path="g", section="Guide > Deploy > Canary", principals=[])
    assert part is not None and part.markdown == "rollback slowly"
    assert await fake.read(project="kb", path="g", section="Guide > Nope", principals=[]) is None


async def test_projects_do_not_mix_and_delete_removes() -> None:
    fake = FakeKnowledgeIndex()
    fake.put("a", "d", "# D\nword")
    assert await fake.search(project="b", query="word", k=5, principals=[], filters=IndexFilters()) == (
        await fake.search(project="b", query="nothing", k=5, principals=[], filters=IndexFilters())
    )
    fake.delete("a", "d")
    assert await fake.read(project="a", path="d", section=None, principals=[]) is None


async def test_the_facet_filters_narrow_and_combine() -> None:
    fake = FakeKnowledgeIndex()
    fake.put(
        "kb",
        "c/ENG/1",
        "# A\nrollback",
        facets={
            "source": "confluence",
            "container": "ENG",
            "lang": "fr",
            "labels": ["ops"],
            "modified_at": "2026-06-01T00:00:00Z",
        },
    )
    fake.put(
        "kb",
        "c/OPS/2",
        "# B\nrollback",
        facets={
            "source": "confluence",
            "container": "OPS",
            "lang": "en",
            "labels": ["dev"],
            "modified_at": "2026-12-01T00:00:00Z",
        },
    )
    fake.put("kb", "s/site/3", "# C\nrollback", facets={"source": "sharepoint", "container": "site"})

    def f(**kw: object) -> IndexFilters:
        return IndexFilters(**kw)  # type: ignore[arg-type]

    assert await search(fake, "rollback", [], filters=f(sources=("sharepoint",))) == ["s/site/3#C"]
    assert await search(fake, "rollback", [], filters=f(containers=("ENG", "OPS"))) == [
        "c/ENG/1#A",
        "c/OPS/2#B",
    ]
    assert await search(fake, "rollback", [], filters=f(langs=("en",))) == ["c/OPS/2#B"]
    assert await search(fake, "rollback", [], filters=f(labels=("ops", "x"))) == ["c/ENG/1#A"]
    assert await search(fake, "rollback", [], filters=f(path_prefix="c/")) == ["c/ENG/1#A", "c/OPS/2#B"]
    after = datetime(2026, 7, 1, tzinfo=UTC)
    assert await search(fake, "rollback", [], filters=f(modified_after=after)) == ["c/OPS/2#B"]
    assert await search(fake, "rollback", [], filters=f(modified_before=after)) == ["c/ENG/1#A"]
    assert await search(fake, "rollback", [], filters=f(sources=("confluence",), langs=("fr",))) == [
        "c/ENG/1#A"
    ]


async def test_filters_never_widen_what_the_acl_hides() -> None:
    fake = FakeKnowledgeIndex()
    fake.put("kb", "hid", "# H\nrollback", acl=["user:a@x.fr"], facets={"source": "confluence"})
    assert await search(fake, "rollback", [], filters=IndexFilters(sources=("confluence",))) == []


async def test_k_is_clamped_and_hits_rank_by_score_then_path() -> None:
    fake = FakeKnowledgeIndex()
    for n in range(25):
        fake.put("kb", f"d{n:02}", f"# D{n}\nrollback")
    fake.put("kb", "best", "# Best\nrollback rollback rollback")
    assert len(await search(fake, "rollback", [], k=100)) == 20
    assert len(await search(fake, "rollback", [], k=0)) == 1
    assert (await search(fake, "rollback", [], k=3)) == ["best#Best", "d00#D0", "d01#D1"]


async def test_hit_carries_the_citation_facets_and_a_short_excerpt() -> None:
    fake = FakeKnowledgeIndex()
    fake.put(
        "kb",
        "p",
        "# T\n" + "word " * 400,
        facets={
            "url": "https://u",
            "source": "confluence",
            "container": "ENG",
            "title": "Named",
            "modified_at": "2026-11-30T10:00:00Z",
        },
    )
    result = await fake.search(project="kb", query="word", k=1, principals=[], filters=IndexFilters())
    hit = result.hits[0]
    assert (hit.title, hit.url, hit.source, hit.container) == ("Named", "https://u", "confluence", "ENG")
    assert hit.modified_at == datetime(2026, 11, 30, 10, tzinfo=UTC) and len(hit.excerpt) == 600
    assert result.mode == "lexical"


async def test_stats_count_every_document_whoever_asks() -> None:
    fake = FakeKnowledgeIndex(clock=lambda: datetime(2026, 12, 12, tzinfo=UTC))
    fake.put("kb", "a", "# A\nx\n## B\ny", facets={"source": "confluence", "container": "ENG"})
    fake.put("kb", "b", "# B\nx", acl=["user:a@x.fr"], facets={"source": "confluence", "container": "OPS"})
    fake.put("kb", "c", "# C\nx", acl=[], facets={"source": "sharepoint", "container": "site"})
    stats = await fake.stats(project="kb")
    assert (stats.documents, stats.sections, stats.restricted) == (3, 4, 2)
    assert dict(stats.by_source) == {"confluence": 2, "sharepoint": 1}
    assert dict(stats.by_container) == {"ENG": 1, "OPS": 1, "site": 1}
    assert stats.last_ingest_at == datetime(2026, 12, 12, tzinfo=UTC)
    empty = await fake.stats(project="other")
    assert (empty.documents, empty.last_ingest_at) == (0, None)


async def test_fail_next_raises_once_for_the_named_operation() -> None:
    fake = FakeKnowledgeIndex()
    fake.fail_next(operation="read")
    assert await fake.health() is True
    with pytest.raises(IndexUnavailableError):
        await fake.read(project="kb", path="p", section=None, principals=[])
    assert await fake.read(project="kb", path="p", section=None, principals=[]) is None
    boom = RuntimeError("boom")
    fake.fail_next(boom, times=2)
    for _ in range(2):
        with pytest.raises(RuntimeError, match="boom"):
            await fake.stats(project="kb")
    await fake.stats(project="kb")
    with pytest.raises(ValueError, match="unknown operation"):
        fake.fail_next(operation="nope")


async def test_calls_are_recorded_with_the_principals_asked() -> None:
    fake = FakeKnowledgeIndex()
    await fake.search(project="kb", query="q", k=1, principals=["user:a@x.fr"], filters=IndexFilters())
    await fake.read(project="kb", path="p", section=None, principals=[])
    assert fake.calls == [("search", "kb", ("user:a@x.fr",)), ("read", "kb", ())]
    await fake.aclose()
    assert fake.closed is True
