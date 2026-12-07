"""S88-09 (ADR 0246 §4-9): the audit judges a base's pairs of passages and fills its conflict register, only
with quotes that occur in their passages; answers are kept by digest; a budget is checked before each call.

On the seeded corpus (S88-04) with its labelled judge, the 20 planted contradictions land in the register and
none of the 10 traps does: the pipeline's mechanisms, not a model's judgement."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_testkit.knowledge_seeded import SeededJudge, load

BASE = "/api/v1/orgs/northwind/knowledge"


class Labelled:
    """The seeded judge behind the audit's protocol, counting its calls."""

    model = "fake/seeded"

    def __init__(self) -> None:
        self.inner = SeededJudge(load())

    @property
    def calls(self) -> int:
        return len(self.inner.calls)

    async def judge(self, a: Any, b: Any) -> dict[str, Any]:
        return asdict(self.inner.judge(a.body, b.body))


async def _seeded_base(client: AsyncClient, files: dict[str, bytes] | None = None) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions

    corpus = load()
    created = await client.post(BASE, json={"slug": "seeded", "name": "Seeded", "serving_mode": "index"})
    assert created.status_code == 201, created.text
    for name, data in (files or {d.file: d.text.encode() for d in corpus.documents.values()}).items():
        sent = await client.post(f"{BASE}/seeded/documents", files={"file": (name, data)})
        assert sent.status_code == 202, sent.text
    await conversions.drain()
    async with session_scope() as session:
        return (await session.execute(select(KnowledgeBase.id))).scalar_one()


def _pairs_in(page: dict[str, Any]) -> set[frozenset[str]]:
    return {frozenset((c["a"]["quote"], c["b"]["quote"])) for c in page["items"]}


async def test_the_planted_contradictions_land_in_the_register_and_the_traps_do_not(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.knowledge.audit import run_audit

    # Judged whole: this test holds the mechanisms (the judge's verdicts reach the register, checked), not
    # the pairing's recall, which the next test measures.
    monkeypatch.setattr(get_settings(), "knowledge_audit_max_pairs", 100_000)
    corpus = load()
    base_id = await _seeded_base(client)
    summary = await run_audit("northwind", base_id, "admin@northwind.dev", judge=Labelled())
    assert summary["status"] == "done", summary
    page = (await client.get(f"{BASE}/seeded/conflicts")).json()
    found = _pairs_in(page)
    planted = {frozenset((p.a.sentence, p.b.sentence)) for p in corpus.contradictions}
    traps = {frozenset((p.a.sentence, p.b.sentence)) for p in corpus.traps}
    assert len(planted) == 20
    assert planted <= found, f"missed: {planted - found}"
    assert not (traps & found)
    kinds = {c["verdict"] for c in page["items"]}
    assert kinds == {"contradiction", "outdated"}, "a version pair is `outdated`"
    assert summary["verdicts"].get("scope", 0) >= 10


async def test_the_pairing_by_neighbours_finds_most_planted_contradictions(
    client: AsyncClient, admin: str
) -> None:
    """Measured, not hoped (ADR 0246, plan risk 3): over the cap, each passage keeps its closest neighbours.
    With the fakes' embedder (hashed words, no meaning) the seeded corpus loses the pairs written in two
    languages or in other words: 16 of 20 on 2026-12-06. A floor, so the pairing cannot get worse unseen; a
    real multilingual embedder is expected to do better, which S88-12 measures."""
    from tranibor_api.knowledge.audit import run_audit

    corpus = load()
    base_id = await _seeded_base(client)
    summary = await run_audit("northwind", base_id, "admin@northwind.dev", judge=Labelled())
    assert summary["left_out"] > 0, "the corpus is over the cap: neighbours were chosen"
    found = _pairs_in((await client.get(f"{BASE}/seeded/conflicts")).json())
    planted = {frozenset((p.a.sentence, p.b.sentence)) for p in corpus.contradictions}
    assert len(planted & found) >= 16


async def test_a_quote_that_is_not_in_its_passage_is_dropped_and_counted(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.audit import run_audit

    class Inventive(Labelled):
        model = "fake/inventive"

        async def judge(self, a: Any, b: Any) -> dict[str, Any]:
            return {"verdict": "contradiction", "quote_a": "A sentence nobody wrote.", "quote_b": b.body[:20]}

    files = {
        "a.md": b"# A\n\n## Retention\n\nApplication logs are kept 30 days.\n",
        "b.md": b"# B\n\n## Retention\n\nApplication logs are kept one year.\n",
    }
    base_id = await _seeded_base(client, files)
    summary = await run_audit("northwind", base_id, "admin@northwind.dev", judge=Inventive())
    assert summary["conflicts"] == 0 and summary["dropped"] >= 1
    assert any("a quote is not in its passage" in r for r in summary["dropped_reasons"])
    assert (await client.get(f"{BASE}/seeded/conflicts")).json()["counts"]["open"] == 0


async def test_a_second_audit_makes_no_call_and_one_after_a_change_judges_only_its_pairs(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.audit import run_audit
    from tranibor_api.knowledge.conversion import conversions

    files = {
        "a.md": b"# A\n\n## Retention\n\nApplication logs are kept 30 days.\n",
        "b.md": b"# B\n\n## Retention\n\nApplication logs are kept one year.\n",
        "c.md": b"# C\n\n## Badges\n\nVisitors wear a badge at all times.\n",
    }
    base_id = await _seeded_base(client, files)
    judge = Labelled()
    first = await run_audit("northwind", base_id, "admin@northwind.dev", judge=judge)
    calls = judge.calls
    assert first["judged"] == calls and calls == first["pairs"] > 0
    again = await run_audit("northwind", base_id, "admin@northwind.dev", judge=judge)
    assert judge.calls == calls and again["reused"] == again["pairs"], "nothing changed: no call"
    sent = await client.post(
        f"{BASE}/seeded/documents", files={"file": ("d.md", b"# D\n\n## Doors\n\nDoors close at night.\n")}
    )
    assert sent.status_code == 202
    await conversions.drain()
    third = await run_audit("northwind", base_id, "admin@northwind.dev", judge=judge)
    assert third["judged"] == judge.calls - calls == 3, "only the new document's pairs are judged"


async def test_an_audit_over_its_budget_records_nothing_it_has_not_checked(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.knowledge import audit
    from tranibor_api.knowledge.audit import run_audit

    files = {
        "a.md": b"# A\n\n## Retention\n\nApplication logs are kept 30 days.\n",
        "b.md": b"# B\n\n## Retention\n\nApplication logs are kept one year.\n",
    }
    base_id = await _seeded_base(client, files)
    monkeypatch.setattr(audit, "call_estimate", lambda *args: 1.0)
    judge = Labelled()
    summary = await run_audit("northwind", base_id, "admin@northwind.dev", judge=judge, max_usd=0.5)
    assert summary["status"] == "over_budget" and judge.calls == 0
    assert (await client.get(f"{BASE}/seeded/conflicts")).json()["counts"]["open"] == 0


async def test_the_routes_estimate_start_and_refuse_a_base_that_is_not_indexed(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.conversion import conversions

    files = {
        "a.md": b"# A\n\n## Retention\n\nApplication logs are kept 30 days.\n",
        "b.md": b"# B\n\n## Retention\n\nApplication logs are kept one year.\n",
    }
    await _seeded_base(client, files)
    estimate = (await client.get(f"{BASE}/seeded/audit/estimate")).json()
    assert estimate["pairs"] >= 1 and estimate["calls"] == estimate["pairs"] and estimate["reused"] == 0
    started = await client.post(f"{BASE}/seeded/audit", json={})
    assert started.status_code == 202, started.text
    assert started.json()["audit"]["status"] == "running"
    await conversions.drain()
    base = (await client.get(f"{BASE}/seeded")).json()
    assert base["audit"]["status"] == "done" and base["audit"]["conflicts"] == 1, base["audit"]
    page = (await client.get(f"{BASE}/seeded/conflicts")).json()
    assert page["items"][0]["model"] == "fake/judge"
    await client.post(BASE, json={"slug": "plain", "name": "Plain"})
    assert (await client.post(f"{BASE}/plain/audit", json={})).status_code == 409


def test_a_base_too_big_to_judge_whole_keeps_neighbours_and_twins_within_the_cap() -> None:
    from tranibor_api.knowledge.audit import Passage, plan_pairs

    passages = [
        Passage(f"c{n}", f"d{n}", f"d{n}.md", "S", f"text {n} about topic {n % 5}") for n in range(40)
    ]
    pairs, left_out = plan_pairs(passages, {}, {frozenset(("d0", "d39"))}, max_pairs=50, neighbours=2)
    assert len(pairs) == 50 and left_out > 0
    assert pairs[0].priority == 0 and {pairs[0].a.document_id, pairs[0].b.document_id} == {"d0", "d39"}
    whole, none_left = plan_pairs(passages[:5], {}, set(), max_pairs=50, neighbours=2)
    assert len(whole) == 10 and none_left == 0, "a small base is judged whole"


async def test_a_sync_that_changed_the_base_audits_it_again_and_one_that_changed_nothing_does_not(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S88-14: a base that asks for it is audited after a sync that changed it; its stored answers are
    reused, so only the changed pairs are judged; a sync that changed nothing starts no audit."""
    from tranibor_adapters.fakes.documents import fake_source
    from tranibor_api.knowledge import audit
    from tranibor_api.knowledge.sync import sync_source

    from .kits.knowledge_sources import sharepoint as _sharepoint

    judge = Labelled()
    real = audit.run_audit
    audits: list[dict[str, Any]] = []

    async def counted(org: str, base_id: str, requested_by: str, **kwargs: Any) -> dict[str, Any]:
        audits.append(await real(org, base_id, requested_by, judge=judge))
        return audits[-1]

    monkeypatch.setattr(audit, "run_audit", counted)
    source = await _sharepoint(client, monkeypatch)
    assert (await client.patch(f"{BASE}/framework", json={"audit_after_sync": True})).json()[
        "audit_after_sync"
    ]
    site = fake_source(source["id"])
    site.put("a", "a.md", b"# A\n\n## Retention\n\nApplication logs are kept 30 days.\n")
    site.put("b", "b.md", b"# B\n\n## Retention\n\nApplication logs are kept one year.\n")
    await sync_source("northwind", source["id"])
    assert len(audits) == 1 and audits[0]["judged"] == audits[0]["pairs"] == 1
    await sync_source("northwind", source["id"])
    assert len(audits) == 1, "nothing changed: no audit"
    site.put("c", "c.md", b"# C\n\n## Doors\n\nDoors close at night.\n")
    await sync_source("northwind", source["id"])
    assert len(audits) == 2 and audits[1]["judged"] == 2 and audits[1]["reused"] == 1


async def test_a_base_that_does_not_ask_is_not_audited_after_a_sync(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.fakes.documents import fake_source
    from tranibor_api.knowledge import audit
    from tranibor_api.knowledge.sync import sync_source

    from .kits.knowledge_sources import sharepoint as _sharepoint

    called: list[str] = []

    async def counted(*args: Any, **kwargs: Any) -> dict[str, Any]:
        called.append(args[1])
        return {}

    monkeypatch.setattr(audit, "run_audit", counted)
    source = await _sharepoint(client, monkeypatch)
    fake_source(source["id"]).put("a", "a.md", b"# A\n\nText.\n")
    await sync_source("northwind", source["id"])
    assert called == []


async def test_a_batched_audit_submits_its_pairs_once_and_a_second_one_submits_nothing(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S88-09: the judgements go through the batch API (ADR 0190) when the deployment says so; the answers
    are stored by digest like the synchronous ones, so the next audit has nothing to submit."""
    from tranibor_api.config import get_settings
    from tranibor_api.knowledge import audit
    from tranibor_api.knowledge.audit import run_audit

    monkeypatch.setattr(get_settings(), "knowledge_audit_batch", True)
    batches = audit.FakeBatches(respond=audit.fake_answer)
    monkeypatch.setattr(audit, "FAKE_AUDIT_BATCHES", batches)
    files = {
        "a.md": b"# A\n\n## Retention\n\nApplication logs are kept 30 days.\n",
        "b.md": b"# B\n\n## Retention\n\nApplication logs are kept one year.\n",
    }
    base_id = await _seeded_base(client, files)
    first = await run_audit("northwind", base_id, "admin@northwind.dev")
    assert len(batches.submitted) == 1 and len(batches.submitted[0][1]) == first["pairs"] == 1
    assert first["judged"] == 0, "every pair was answered by the batch: no synchronous call"
    assert first["conflicts"] == 1 and first["batch"]["state"] == "collected"
    second = await run_audit("northwind", base_id, "admin@northwind.dev")
    assert len(batches.submitted) == 1 and second["conflicts"] == 1


def test_pgvector_text_is_read_as_floats() -> None:
    from tranibor_api.knowledge.audit import parse_vector

    assert parse_vector("[0.5,-1,2e-3]") == [0.5, -1.0, 0.002]
    assert parse_vector("[]") == []
