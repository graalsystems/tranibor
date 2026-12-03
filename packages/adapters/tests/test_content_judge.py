"""The HTTP adapter of the content judge (ADR 0257 section 7) against a scripted service."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from tranibor_adapters.content_judge import HttpContentJudge
from tranibor_adapters.fakes.content_judge import FakeContentJudge
from tranibor_core.content_guard import JudgeUnavailable


def _judge(answer: Any, status: int = 200, seen: list[Any] | None = None) -> HttpContentJudge:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(status, json=answer)

    return HttpContentJudge(
        "http://judge:8000", client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )


async def test_a_category_counts_at_the_threshold_and_a_listed_topic_counts() -> None:
    seen: list[Any] = []
    judge = _judge(
        {
            "categories": [{"name": "hate", "score": 0.9}, {"name": "violence", "score": 0.2}],
            "topics": ["pricing", "other"],
        },
        seen=seen,
    )
    verdict = await judge.judge("x", categories=["hate", "violence"], threshold=0.5, topics=["pricing"])
    assert verdict.categories == ("hate",) and verdict.topics == ("pricing",)
    assert seen[0] == {
        "text": "x",
        "categories": ["hate", "violence"],
        "threshold": 0.5,
        "topics": ["pricing"],
    }


@pytest.mark.parametrize(
    "answer", ["nope", {"categories": "x"}, {"categories": [{"name": "hate"}]}, {"topics": "x"}]
)
async def test_anything_but_a_verdict_is_unavailable(answer: Any) -> None:
    with pytest.raises(JudgeUnavailable):
        await _judge(answer).judge("x", categories=["hate"], threshold=0.5, topics=[])


async def test_a_failing_service_is_unavailable() -> None:
    with pytest.raises(JudgeUnavailable):
        await _judge({}, status=500).judge("x", categories=["hate"], threshold=0.5, topics=[])


async def test_the_fake_follows_its_script_and_can_be_down() -> None:
    fake = FakeContentJudge(categories={"boom": "violence"}, topics={"price": "pricing"})
    found = await fake.judge("BOOM, the price", categories=["violence"], threshold=0.5, topics=["pricing"])
    assert found.categories == ("violence",) and found.topics == ("pricing",)
    with pytest.raises(JudgeUnavailable):
        await FakeContentJudge(down=True).judge("x", categories=[], threshold=0.5, topics=[])
