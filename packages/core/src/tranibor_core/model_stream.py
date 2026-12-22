# SPDX-License-Identifier: Apache-2.0
"""A streamed chat completion read as one completion (S63-158).

Every model call of the platform's loop streams (`stream: true`), in the API and in the runner, so the
read timeout counts between two chunks and not over the whole generation: a non-streamed call receives
no byte until the answer is written, and a long answer (32 000 output tokens take 250 to 320 s) hit the
300 s wait. `accumulate` is the one place where the server-sent `data:` lines become the completion the
prompt loop expects (`choices[0].message` with the whole text and the assembled tool calls, the stream's
own `finish_reason`, and `usage`), so the API and the runner cannot diverge again (S63-150 found the
streamed path reporting `stop` for every answer while the other reported the real reason).

No HTTP here: it takes the lines, whoever read them.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

OnDelta = Callable[[str], Awaitable[None]]


def streaming_body(body: dict[str, Any]) -> dict[str, Any]:
    """The request as the gateway must receive it to stream, usage included."""
    return {**body, "stream": True, "stream_options": {"include_usage": True}}


async def _ignore(_: str) -> None:
    return None


async def _whole(lines: list[str], deliver: OnDelta) -> dict[str, Any] | None:
    """The completion a gateway sent whole, though asked to stream (one that ignores `stream: true`):
    read as it is, its usage and `finish_reason` included, instead of an empty answer; its text reaches
    the listener in one piece."""
    try:
        answered = json.loads("\n".join(lines))
    except json.JSONDecodeError:
        return None
    if not isinstance(answered, dict) or not isinstance(answered.get("choices"), list):
        return None
    first = answered["choices"][0] if answered["choices"] else {}
    content = (first.get("message") or {}).get("content") if isinstance(first, dict) else None
    if isinstance(content, str) and content:
        await deliver(content)
    return answered


async def accumulate(lines: AsyncIterator[str], on_delta: OnDelta | None = None) -> dict[str, Any]:
    """The completion the `data:` lines of a stream add up to; each text chunk goes to `on_delta` as read.

    The `finish_reason` is the last one a chunk carried (`stop` when none did), never a constant: an
    answer cut at the output limit says `length` (tranibor#2807)."""
    deliver = on_delta or _ignore
    text: list[str] = []
    calls: dict[int, dict[str, Any]] = {}
    usage: dict[str, Any] = {}
    finish_reason = "stop"
    whole: list[str] = []  # the lines of an answer that did not stream
    streamed = False
    async for line in lines:
        if not line.startswith("data:"):
            whole.append(line)
            continue
        streamed = True
        data = line.removeprefix("data:").strip()
        if data == "[DONE]":
            break
        try:
            event = json.loads(data)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if isinstance(event.get("usage"), dict):
            usage = event["usage"]
        for choice in event.get("choices") or []:
            if isinstance(choice.get("finish_reason"), str) and choice["finish_reason"]:
                finish_reason = choice["finish_reason"]
            delta = choice.get("delta") or {}
            if isinstance(delta.get("content"), str) and delta["content"]:
                text.append(delta["content"])
                await deliver(delta["content"])
            for part in delta.get("tool_calls") or []:
                call = calls.setdefault(
                    int(part.get("index", 0)),
                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                )
                call["id"] = part.get("id") or call["id"]
                function = part.get("function") or {}
                call["function"]["name"] += function.get("name") or ""
                call["function"]["arguments"] += function.get("arguments") or ""
    answered = None if streamed else await _whole(whole, deliver)
    if answered is not None:
        return answered
    message: dict[str, Any] = {"role": "assistant", "content": "".join(text) or None}
    if calls:
        message["tool_calls"] = [calls[index] for index in sorted(calls)]
    return {
        "object": "chat.completion",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": usage,
    }
