# SPDX-License-Identifier: Apache-2.0
"""The one accumulation of a streamed completion (S63-158), shared by the API and the runner."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from tranibor_core.model_stream import accumulate, streaming_body

pytestmark = pytest.mark.asyncio


async def _lines(*events: Any) -> AsyncIterator[str]:
    for event in events:
        yield event if isinstance(event, str) else f"data: {json.dumps(event)}"
        yield ""


def _chunk(delta: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


async def test_text_chunks_add_up_and_each_reaches_the_listener() -> None:
    heard: list[str] = []

    async def listen(part: str) -> None:
        heard.append(part)

    done = await accumulate(
        _lines(
            _chunk({"role": "assistant"}),
            _chunk({"content": "Hel"}),
            _chunk({"content": "lo"}, "stop"),
            "data: [DONE]",
        ),
        listen,
    )
    assert done["choices"][0]["message"] == {"role": "assistant", "content": "Hello"}
    assert done["choices"][0]["finish_reason"] == "stop" and heard == ["Hel", "lo"]


async def test_a_tool_call_split_across_chunks_is_one_call_and_calls_keep_their_order() -> None:
    head = {"index": 0, "id": "call_1", "type": "function"}
    done = await accumulate(
        _lines(
            _chunk({"tool_calls": [{**head, "function": {"name": "look", "arguments": ""}}]}),
            _chunk(
                {
                    "tool_calls": [
                        {"index": 1, "id": "call_2", "function": {"name": "other", "arguments": "{}"}}
                    ]
                }
            ),
            _chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"order"'}}]}),
            _chunk({"tool_calls": [{"index": 0, "function": {"arguments": ": 42}"}}]}, "tool_calls"),
        )
    )
    message = done["choices"][0]["message"]
    assert message["content"] is None
    assert [(c["id"], c["function"]["name"], c["function"]["arguments"]) for c in message["tool_calls"]] == [
        ("call_1", "look", '{"order": 42}'),
        ("call_2", "other", "{}"),
    ]
    assert done["choices"][0]["finish_reason"] == "tool_calls"


async def test_the_streams_own_finish_reason_and_usage_are_reported_without_a_listener() -> None:
    done = await accumulate(
        _lines(
            _chunk({"content": "cut"}, "length"),
            {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 7}},
            "data: not json",
            ": keep-alive",
        )
    )
    assert done["choices"][0]["finish_reason"] == "length"
    assert done["usage"] == {"prompt_tokens": 3, "completion_tokens": 7}


async def test_the_request_asks_for_a_stream_with_usage_and_leaves_the_rest_alone() -> None:
    body = {"model": "m", "stream": False}
    assert streaming_body(body) == {"model": "m", "stream": True, "stream_options": {"include_usage": True}}
    assert body == {"model": "m", "stream": False}


async def test_a_gateway_that_answers_whole_is_read_as_its_answer_not_as_an_empty_one() -> None:
    # Found by the pool test on postgres (S63-158): a gateway or a fake that ignores `stream: true` answers
    # one JSON completion; read as a stream it was an empty answer with no usage, so no context was metered.
    heard: list[str] = []

    async def listen(part: str) -> None:
        heard.append(part)

    whole = {
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "Order 42 shipped."},
                "finish_reason": "length",
            }
        ],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3},
    }
    body = json.dumps(whole, indent=2)

    async def lines() -> AsyncIterator[str]:
        for line in body.splitlines():
            yield line

    done = await accumulate(lines(), listen)
    assert done["choices"][0]["message"]["content"] == "Order 42 shipped."
    assert done["choices"][0]["finish_reason"] == "length"
    assert done["usage"] == {"prompt_tokens": 10, "completion_tokens": 3}
    assert heard == ["Order 42 shipped."]


async def test_lines_that_are_neither_a_stream_nor_a_completion_are_an_empty_answer() -> None:
    done = await accumulate(_lines(": keep-alive", "event: ping"))
    assert done["choices"][0]["message"]["content"] is None
    assert done["usage"] == {}
