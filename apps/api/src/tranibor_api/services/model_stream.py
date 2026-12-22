# SPDX-License-Identifier: Apache-2.0
"""A streamed chat completion (S63-04b): the gateway's `stream: true`, read as it arrives.

`stream_completion` posts the request with `stream: true` and `stream_options.include_usage`, hands each
text chunk to `on_delta` the moment it is read, and returns the completion the prompt loop expects (the
same shape as a non-streamed answer: `choices[0].message` with the whole text and the assembled tool
calls, and `usage`). So the loop is unchanged: every model call of a turn streams, whether it ends in
text or in tool calls, and the tool calls stay journaled by the loop as they happen. Since S63-158 every
call streams, with or without a listener, and the accumulation lives in `tranibor_core.model_stream`
(shared with the runner); this module is the httpx wrapper over it.

The answer's `finish_reason` is the stream's own (the last one a chunk carried), never a constant: an answer
cut at the output limit says `length`, and the loop must see it to keep a cut tool call from running
(tranibor#2807). Found in production on 2026-12-21: Anthropic sends a tool's input by whole key-value
pairs, so a long script cut at 16 000 tokens arrived as `{"task": "make"` alone, the loop read a plain
`stop`, and the turn ended with no answer and nothing said.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from tranibor_core.model_stream import accumulate, streaming_body

OnDelta = Callable[[str], Awaitable[None]]


class StreamRefused(Exception):  # noqa: N818 - the model's refusal, with the status the gateway gave
    def __init__(self, status: int, text: str) -> None:
        super().__init__(f"model answered {status}: {text[:500]}")
        self.status, self.text = status, text


async def stream_completion(
    http: httpx.AsyncClient,
    url: str,
    body: dict[str, Any],
    headers: dict[str, str],
    on_delta: OnDelta | None = None,
) -> dict[str, Any]:
    async with http.stream("POST", url, json=streaming_body(body), headers=headers) as answer:
        if answer.status_code != 200:
            raise StreamRefused(answer.status_code, (await answer.aread()).decode("utf-8", "replace"))
        return await accumulate(answer.aiter_lines(), on_delta)
