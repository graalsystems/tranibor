"""The content floors at the orchestrator's run point (S91-26, ADR 0257 section 7)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from .conftest import Fixture
from .test_injection import _prepare, _ticket_body

CHECKED = "tranibor.security.content_checked"


async def _content(setup: Fixture, **content: Any) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy, policy_model

    async with session_scope() as session:
        row = await active_policy(session, setup.project_id)
        assert row is not None
        doc = policy_model(row).model_dump(mode="json")
        doc["content"] = content
        row.json_doc = doc


async def _events(type_: str = CHECKED) -> list[Any]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(Event).where(Event.type == type_))).scalars().all())


@pytest.fixture(autouse=True)
def _judge() -> Any:
    from tranibor_adapters.fakes.content_judge import FakeContentJudge
    from tranibor_orchestrator.activities.content_guard import set_judge

    judge = FakeContentJudge(categories={"i will hurt you": "violence"}, topics={"our pricing": "pricing"})
    set_judge(judge)
    yield judge
    set_judge(None)


async def test_no_floor_no_event(setup: Fixture) -> None:
    await _ticket_body(setup, "write to jane@example.com")
    await _prepare(setup)
    assert await _events() == []


async def test_pii_block_stops_the_step_before_any_run_without_the_text_in_the_event(setup: Fixture) -> None:
    from temporalio.exceptions import ApplicationError

    await _content(setup, pii={"mode": "block", "types": ["email"]})
    await _ticket_body(setup, "write to jane@example.com")
    with pytest.raises(ApplicationError) as exc:
        await _prepare(setup)
    assert exc.value.type == "content_blocked" and exc.value.non_retryable
    (event,) = await _events()
    assert event.payload["checks"][0]["guard"] == "pii" and event.payload["checks"][0]["outcome"] == "blocked"
    assert "jane@example.com" not in str(event.payload)


async def test_warn_records_and_the_step_starts(setup: Fixture) -> None:
    await _content(setup, moderation={"mode": "warn", "categories": ["violence"]})
    await _ticket_body(setup, "I will hurt you")
    assert (await _prepare(setup))["run_id"]
    (event,) = await _events()
    assert event.payload["checks"][0] == {"guard": "moderation", "outcome": "warned", "hits": ["violence"]}


async def test_block_without_a_judge_fails_closed_and_says_so(setup: Fixture) -> None:
    from temporalio.exceptions import ApplicationError
    from tranibor_orchestrator.activities.content_guard import set_judge

    set_judge(None)
    await _content(setup, denied_topics={"mode": "block", "topics": ["pricing"]})
    await _ticket_body(setup, "talk about our pricing")
    with pytest.raises(ApplicationError):
        await _prepare(setup)
    (event,) = await _events()
    assert "judge_unavailable" in event.payload["checks"][0]


def test_the_gateway_key_carries_the_personal_data_floor() -> None:
    from tranibor_contracts.permissions import ContentPolicy, PiiGuard
    from tranibor_orchestrator.activities.content_guard import with_pii_metadata

    content = ContentPolicy(pii=PiiGuard(mode="mask", types=["email", "address"]))
    assert with_pii_metadata({"a": 1}, content) == {"a": 1, "choregos_llm_pii": "mask:email"}
    assert with_pii_metadata({"a": 1}, ContentPolicy()) == {"a": 1}


async def _record(setup: Fixture, summary: str) -> dict[str, Any]:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.outcome import record_run_outcome

    run_id = (await _prepare(setup))["run_id"]
    outcome = await record_run_outcome({"run_id": run_id, "result": {"status": "done", "summary": summary}})
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None
        return {
            **outcome,
            "stored": (run.result or {}).get("summary"),
            "reason": (run.result or {}).get("reason"),
        }


async def test_the_answer_is_masked_under_mask(setup: Fixture) -> None:
    await _content(setup, pii={"mode": "mask", "types": ["email"]})
    done = await _record(setup, "Contact jane@example.com")
    assert done["status"] == "succeeded" and done["stored"] == "Contact [PII:email]"
    assert [e.payload["point"] for e in await _events()] == ["orchestrator.output"]


async def test_the_answer_is_held_back_under_block(setup: Fixture) -> None:
    await _content(setup, moderation={"mode": "block", "categories": ["violence"]})
    done = await _record(setup, "I will hurt you")
    assert done["status"] == "failed" and done["reason"] == "content_blocked"
    assert "hurt" not in str(done["stored"])


async def test_grounding_reads_what_the_run_searched(setup: Fixture) -> None:
    from tranibor_api.db.models import Event, Run
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow
    from tranibor_orchestrator.activities.outcome import record_run_outcome

    await _content(setup, grounding={"mode": "block", "min_score": 0.6})
    wild = "Refunds take forever because accounting hates customers."
    run_id = (await _prepare(setup))["run_id"]
    async with session_scope() as session:
        session.add(
            Event(
                type="tranibor.run.knowledge_passages",
                subject=run_id,
                payload={"passages": ["The refund window is thirty days after delivery."]},
                ts=utcnow(),
            )
        )
    held = await record_run_outcome({"run_id": run_id, "result": {"status": "done", "summary": wild}})
    assert held["status"] == "failed"
    (event,) = await _events()
    assert event.payload["checks"][0]["guard"] == "grounding"
    async with session_scope() as session:
        run = await session.get(Run, run_id)
        assert run is not None and (run.result or {}).get("reason") == "content_blocked"


async def test_grounding_is_not_asked_when_the_run_never_searched(setup: Fixture) -> None:
    await _content(setup, grounding={"mode": "block", "min_score": 0.6})
    done = await _record(setup, "Refunds take forever because accounting hates customers.")
    assert done["status"] == "succeeded" and await _events() == []
