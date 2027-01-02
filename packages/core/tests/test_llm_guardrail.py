"""The gateway's LLM guard masks secrets for a marked key: in the request and in the answer (S40-21).

ADR 0084.
"""

from __future__ import annotations

import itertools
import json
import pathlib
import random
import re
import sys
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from tranibor_core import llm_guardrail, redaction
from tranibor_core.gates import SECRET_PATTERNS
from tranibor_core.llm_guardrail import (
    GUARD_METADATA_KEY,
    GUARD_REDACT,
    REDACTED,
    ChoregosGuardrail,
    guard_request,
    mask,
)

# Fake secrets are assembled at run time: gitleaks reads every branch (see `test_redaction.py`).
_AWS = "AKIA" + "ABCDEFGHIJKLMNOP"
_GH = "ghs_" + "x1" * 15
_ANT = "sk-ant-" + "api03-" + "a" * 26
_BEARER_VALUE = "abc.def.ghi-123456"
_PASSWORD = "hunter2-hunter2"


class _Key:
    """What LiteLLM hands the hook: the caller's key, with the metadata it was minted with."""

    def __init__(self, metadata: dict[str, Any] | None) -> None:
        self.metadata = metadata


async def _hook(data: dict[str, Any], metadata: dict[str, Any] | None) -> dict[str, Any]:
    guard = ChoregosGuardrail(guardrail_name="choregos-secrets", event_hook="pre_call", default_on=True)
    result: dict[str, Any] = await guard.async_pre_call_hook(_Key(metadata), None, data, "acompletion")
    return result


def _anthropic_request() -> dict[str, Any]:
    return {
        "model": "platform/standard",
        "system": [{"type": "text", "text": f"Deploy with {_ANT}."}],
        "messages": [
            {"role": "user", "content": f"The config holds {_AWS}; fix it."},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "t1",
                        "content": f"curl -H 'Authorization: Bearer {_BEARER_VALUE}'",
                    },
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _AWS}},
                ],
            },
        ],
    }


def _openai_request() -> dict[str, Any]:
    return {
        "model": "platform/standard",
        "messages": [
            {"role": "system", "content": "You are a coder."},
            {
                "role": "user",
                "content": [{"type": "text", "text": f"git clone https://bot:{_PASSWORD}@git.example/a.git"}],
            },
            {"role": "tool", "tool_call_id": "c1", "content": f"GITHUB_TOKEN={_GH}"},
            {
                "role": "user",
                "content": [{"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_GH}"}}],
            },
        ],
    }


@pytest.mark.asyncio
async def test_a_marked_key_has_its_secrets_masked_before_the_provider_anthropic_shape() -> None:
    sent = await _hook(_anthropic_request(), {"run_id": "r1", GUARD_METADATA_KEY: GUARD_REDACT})
    assert _ANT not in repr(sent["system"]) and _BEARER_VALUE not in repr(sent["messages"])
    assert sent["messages"][0]["content"] == f"The config holds {REDACTED}; fix it."
    assert "Bearer [REDACTED]" in sent["messages"][1]["content"][0]["content"]
    assert sent["messages"][1]["content"][1]["source"]["data"] == _AWS, "media is not text: left alone"


@pytest.mark.asyncio
async def test_a_marked_key_has_its_secrets_masked_before_the_provider_openai_shape() -> None:
    sent = await _hook(_openai_request(), {GUARD_METADATA_KEY: GUARD_REDACT})
    assert sent["messages"][1]["content"][0]["text"] == f"git clone https://{REDACTED}@git.example/a.git"
    assert sent["messages"][2]["content"] == f"GITHUB_TOKEN={REDACTED}"
    assert sent["messages"][3]["content"][0]["image_url"]["url"].endswith(_GH)
    assert sent["messages"][0]["content"] == "You are a coder."


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", [None, {}, {"run_id": "r1"}, {GUARD_METADATA_KEY: "off"}])
async def test_an_unmarked_key_reaches_the_provider_unchanged(metadata: dict[str, Any] | None) -> None:
    assert await _hook(_anthropic_request(), metadata) == _anthropic_request()


@pytest.mark.asyncio
async def test_the_request_s_own_metadata_cannot_turn_the_guard_on_or_off() -> None:
    """The agent writes the request, never its key: only the key's metadata counts."""
    request = {**_openai_request(), "metadata": {GUARD_METADATA_KEY: GUARD_REDACT}}
    assert await _hook(dict(request), None) == request
    request = {**_openai_request(), "metadata": {GUARD_METADATA_KEY: "off"}}
    sent = await _hook(request, {GUARD_METADATA_KEY: GUARD_REDACT})
    assert sent["messages"][2]["content"] == f"GITHUB_TOKEN={REDACTED}"


@pytest.mark.parametrize(
    "text",
    [
        "password = getpass()",
        "Use a basic example, then bearer tokens for the API.",
        "postgresql://{user}:{password}@{host}/db",
        "url = f'https://{user}:$(TOKEN)@host'",
        "tokens_in: 1200, tokens_out: 300",
    ],
)
def test_code_and_prose_that_hold_no_secret_reach_the_model_intact(text: str) -> None:
    assert mask(text) == (text, 0)


def test_the_count_is_what_was_masked_and_the_responses_shape_is_covered() -> None:
    request: dict[str, Any] = {
        "input": [{"role": "user", "content": f"{_AWS} and {_GH}"}],
        "instructions": _ANT,
    }
    assert guard_request(request) == 3
    assert request["instructions"] == REDACTED


def test_the_known_shapes_are_the_no_secrets_gate_s() -> None:
    """The guard is stdlib-only (LiteLLM's image has no Tranibor package), so it copies the shapes."""
    assert tuple(pattern for _, pattern in SECRET_PATTERNS) == llm_guardrail.KNOWN_SHAPES
    assert [p.pattern for p in redaction._KNOWN_SHAPES] == list(llm_guardrail.KNOWN_SHAPES)


def test_the_guard_imports_nothing_but_the_standard_library() -> None:
    source = pathlib.Path(llm_guardrail.__file__).read_text(encoding="utf-8")
    imported = set(re.findall(r"^(?:from|import) ([a-z_.]+)", source, flags=re.MULTILINE))
    assert imported <= {
        "__future__",
        "contextvars",
        "copy",
        "dataclasses",
        "importlib",
        "json",
        "logging",
        "re",
        "collections.abc",
        "typing",
    }, imported


# The answer, on the way back (S40-21b). LiteLLM's objects are stood in for by namespaces: the
# hook reads attributes, and the gateway image is where the real ones are (`tests/live/`).
_ANSWER = f"Here is the key {_AWS}\nand a clone https://bot:{_PASSWORD}@git.example/a.git\nbye"
_MASKED_ANSWER = mask(_ANSWER)[0]
_ARGUMENTS = json.dumps({"path": "k.txt", "content": _GH})


def _chat_answer() -> SimpleNamespace:
    call = SimpleNamespace(id="c1", function=SimpleNamespace(name="write_file", arguments=_ARGUMENTS))
    message = SimpleNamespace(role="assistant", content=_ANSWER, tool_calls=[call])
    return SimpleNamespace(choices=[SimpleNamespace(index=0, message=message, finish_reason="tool_calls")])


def _anthropic_answer() -> dict[str, Any]:
    return {
        "type": "message",
        "content": [
            {"type": "text", "text": _ANSWER},
            {
                "type": "tool_use",
                "id": "t1",
                "name": "write_file",
                "input": {"path": "k.txt", "content": _GH},
            },
        ],
    }


async def _answer(response: Any, metadata: dict[str, Any] | None) -> Any:
    guard = ChoregosGuardrail(guardrail_name="choregos-secrets", event_hook="post_call", default_on=True)
    return await guard.async_post_call_success_hook({}, _Key(metadata), response)


def _pieces(text: str, size: int) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def _chat_stream() -> list[SimpleNamespace]:
    """The answer cut every 5 characters, so that every secret straddles chunks, then a tool call."""

    def chunk(finish: str | None = None, **delta: Any) -> SimpleNamespace:
        choice = SimpleNamespace(index=0, delta=SimpleNamespace(**delta), finish_reason=finish)
        return SimpleNamespace(choices=[choice])

    def call(arguments: str) -> SimpleNamespace:
        return SimpleNamespace(index=0, function=SimpleNamespace(arguments=arguments))

    chunks = [chunk(role="assistant", content="")]
    chunks += [chunk(content=piece) for piece in _pieces(_ANSWER, 5)]
    chunks += [chunk(content=None, tool_calls=[call(piece)]) for piece in _pieces(_ARGUMENTS, 4)]
    return [*chunks, chunk(finish="tool_calls", content=None)]


def _sse(data: dict[str, Any]) -> bytes:
    return f"event: {data['type']}\ndata: {json.dumps(data)}\n\n".encode()


def _anthropic_stream() -> list[bytes]:
    def delta(index: int, kind: str, field: str, text: str) -> bytes:
        return _sse({"type": "content_block_delta", "index": index, "delta": {"type": kind, field: text}})

    events = [_sse({"type": "message_start", "message": {"content": []}})]
    events += [
        _sse({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})
    ]
    events += [delta(0, "text_delta", "text", piece) for piece in _pieces(_ANSWER, 5)]
    events += [_sse({"type": "content_block_stop", "index": 0})]
    events += [_sse({"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use"}})]
    events += [delta(1, "input_json_delta", "partial_json", piece) for piece in _pieces(_ARGUMENTS, 4)]
    events += [_sse({"type": "content_block_stop", "index": 1}), _sse({"type": "message_stop"})]
    return events


async def _streamed(chunks: list[Any], metadata: dict[str, Any] | None) -> list[Any]:
    async def upstream() -> AsyncIterator[Any]:
        for chunk in chunks:
            yield chunk

    guard = ChoregosGuardrail(guardrail_name="choregos-secrets", event_hook="post_call", default_on=True)
    hook = guard.async_post_call_streaming_iterator_hook(_Key(metadata), upstream(), {})
    return [chunk async for chunk in hook]


def _chat_text(chunks: list[Any]) -> tuple[str, str]:
    deltas = [chunk.choices[0].delta for chunk in chunks]
    content = "".join(getattr(delta, "content", None) or "" for delta in deltas)
    calls = [call for delta in deltas for call in getattr(delta, "tool_calls", [])]
    return content, "".join(call.function.arguments for call in calls)


def _anthropic_text(chunks: list[bytes]) -> tuple[str, str]:
    deltas = [
        json.loads(line[5:])["delta"]
        for chunk in chunks
        for line in chunk.split(b"\n")
        if line.startswith(b"data:") and b"content_block_delta" in line
    ]
    return "".join(d.get("text", "") for d in deltas), "".join(d.get("partial_json", "") for d in deltas)


@pytest.mark.asyncio
async def test_a_marked_key_has_the_secrets_in_the_model_s_answer_masked_chat_shape() -> None:
    message = (await _answer(_chat_answer(), {GUARD_METADATA_KEY: GUARD_REDACT})).choices[0].message
    assert message.content == _MASKED_ANSWER
    assert _AWS not in message.content and _PASSWORD not in message.content
    assert json.loads(message.tool_calls[0].function.arguments) == {"path": "k.txt", "content": REDACTED}


@pytest.mark.asyncio
async def test_a_marked_key_has_the_secrets_in_the_model_s_answer_masked_anthropic_shape() -> None:
    answer = await _answer(_anthropic_answer(), {GUARD_METADATA_KEY: GUARD_REDACT})
    assert answer["content"][0]["text"] == _MASKED_ANSWER
    assert answer["content"][1]["input"] == {"path": "k.txt", "content": REDACTED}


@pytest.mark.asyncio
@pytest.mark.parametrize("metadata", [None, {"run_id": "r1"}, {GUARD_METADATA_KEY: "off"}])
async def test_an_unmarked_key_gets_the_answer_unchanged(metadata: dict[str, Any] | None) -> None:
    assert await _answer(_anthropic_answer(), metadata) == _anthropic_answer()
    assert _chat_text(await _streamed(_chat_stream(), metadata)) == (_ANSWER, _ARGUMENTS)
    assert await _streamed(_anthropic_stream(), metadata) == _anthropic_stream()


@pytest.mark.asyncio
async def test_a_streamed_answer_is_masked_though_each_secret_straddles_chunks_chat_shape() -> None:
    chunks = await _streamed(_chat_stream(), {GUARD_METADATA_KEY: GUARD_REDACT})
    assert len(chunks) == len(_chat_stream()), "chunks are emptied, never dropped or merged"
    content, arguments = _chat_text(chunks)
    assert content == _MASKED_ANSWER
    assert json.loads(arguments) == {"path": "k.txt", "content": REDACTED}


@pytest.mark.asyncio
async def test_a_streamed_answer_is_masked_though_each_secret_straddles_chunks_anthropic_shape() -> None:
    chunks = await _streamed(_anthropic_stream(), {GUARD_METADATA_KEY: GUARD_REDACT})
    assert len(chunks) == len(_anthropic_stream())
    text, partial_json = _anthropic_text(chunks)
    assert text == _MASKED_ANSWER
    assert json.loads(partial_json) == {"path": "k.txt", "content": REDACTED}
    assert chunks[0] == _anthropic_stream()[0], "an event no secret touched goes out byte for byte"


def test_a_streamed_answer_is_released_line_by_line_not_at_the_end() -> None:
    """Holding back is per line: the agent still sees its answer stream."""
    guard = llm_guardrail.StreamGuard()
    out: list[Any] = []
    for chunk in _chat_stream()[:12]:
        guard.feed(chunk)
        out += guard.ready()
    assert _chat_text(out)[0] == mask(_ANSWER.split("\n", maxsplit=1)[0] + "\n")[0]


def test_a_long_line_is_released_at_a_space_after_hold_max(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_guardrail, "HOLD_MAX", 20)
    guard = llm_guardrail.StreamGuard()
    out: list[Any] = []
    for piece in _pieces("one two three four five six seven eight nine", 4):
        delta = SimpleNamespace(content=piece)
        guard.feed(SimpleNamespace(choices=[SimpleNamespace(index=0, delta=delta, finish_reason=None)]))
        out += guard.ready()
    assert _chat_text(out)[0].startswith("one two three four")


# The model's reasoning, `/v1/responses`, and a guard that fails (S40-21c).
_REASONING = f"The file holds {_AWS}\nso I clone https://bot:{_PASSWORD}@git.example/a.git\n"
_MASKED_REASONING = mask(_REASONING)[0]
#: What the provider signs or encrypts; shaped like a secret on purpose: it must still go out as is.
_OPAQUE = "sk-" + "Z" * 40
_MARKED = {GUARD_METADATA_KEY: GUARD_REDACT}


def _responses_answer() -> SimpleNamespace:
    """LiteLLM's `ResponsesAPIResponse`: a reasoning item, a message, a function call."""
    summary = SimpleNamespace(type="summary_text", text=_REASONING)
    reasoning = SimpleNamespace(type="reasoning", id="rs_1", summary=[summary], encrypted_content=_OPAQUE)
    text = SimpleNamespace(type="output_text", text=_ANSWER, annotations=[])
    message = SimpleNamespace(type="message", id="msg_1", role="assistant", content=[text])
    call = SimpleNamespace(type="function_call", id="fc_1", name="write_file", arguments=_ARGUMENTS)
    return SimpleNamespace(id="resp_1", object="response", output=[reasoning, message, call])


@pytest.mark.asyncio
async def test_a_responses_answer_is_masked_its_reasoning_too_its_encrypted_content_left() -> None:
    reasoning, message, call = (await _answer(_responses_answer(), _MARKED)).output
    assert message.content[0].text == _MASKED_ANSWER
    assert json.loads(call.arguments) == {"path": "k.txt", "content": REDACTED}
    assert reasoning.summary[0].text == _MASKED_REASONING
    assert reasoning.encrypted_content == _OPAQUE


@pytest.mark.asyncio
async def test_a_chat_answer_s_reasoning_and_thinking_are_masked_the_masked_block_unsigned() -> None:
    answer = _chat_answer()
    message = answer.choices[0].message
    message.reasoning_content = _REASONING
    message.thinking_blocks = [{"type": "thinking", "thinking": _REASONING, "signature": _OPAQUE}]
    message.refusal = f"I will not print {_GH}"
    masked = (await _answer(answer, _MARKED)).choices[0].message
    assert masked.reasoning_content == _MASKED_REASONING
    assert masked.thinking_blocks == [{"type": "thinking", "thinking": _MASKED_REASONING}], (
        "S40-21d: a masked thinking block is no longer the one the provider signed"
    )
    assert masked.refusal == f"I will not print {REDACTED}", "a field with no rule of its own is read too"


@pytest.mark.asyncio
async def test_an_anthropic_answer_s_thinking_is_masked_what_is_signed_or_encrypted_left() -> None:
    answer = _anthropic_answer()
    answer["content"][:0] = [
        {"type": "thinking", "thinking": _REASONING, "signature": _OPAQUE},
        {"type": "redacted_thinking", "data": _OPAQUE},
    ]
    answer["content"][3]["input"]["signature"] = _GH
    thinking, redacted, text, tool = (await _answer(answer, _MARKED))["content"]
    assert thinking == {"type": "thinking", "thinking": _MASKED_REASONING}, "unsigned once masked (S40-21d)"
    assert redacted == {"type": "redacted_thinking", "data": _OPAQUE}
    assert text["text"] == _MASKED_ANSWER
    assert tool["input"] == {"path": "k.txt", "content": REDACTED, "signature": REDACTED}, (
        "a tool's `signature` argument is the model's text: opaque is a block's type, never a key name"
    )


def _chat_reasoning_stream() -> list[SimpleNamespace]:
    """Reasoning first, cut every 5 characters, both as `reasoning_content` and a thinking block."""

    def chunk(**delta: Any) -> SimpleNamespace:
        return SimpleNamespace(
            choices=[SimpleNamespace(index=0, delta=SimpleNamespace(**delta), finish_reason=None)]
        )

    chunks = [
        chunk(reasoning_content=piece, thinking_blocks=[{"type": "thinking", "thinking": piece}])
        for piece in _pieces(_REASONING, 5)
    ]
    chunks.append(chunk(thinking_blocks=[{"type": "thinking", "thinking": "", "signature": _OPAQUE}]))
    return chunks + _chat_stream()


def _provider_thinking_stream() -> list[SimpleNamespace]:
    """The shape LiteLLM streams an Anthropic model's thinking in on the chat route (1.105.5 and
    1.108.12): the masked-by-us copy in `thinking_blocks`, and the provider's raw pieces in
    `provider_specific_fields`, the signature last."""

    def chunk(piece: str, signature: str | None = None) -> SimpleNamespace:
        raw: dict[str, Any] = {"type": "thinking", "thinking": piece, "index": 0}
        if signature:
            raw["signature"] = signature
        delta = SimpleNamespace(
            reasoning_content=piece,
            thinking_blocks=[{"type": "thinking", "thinking": piece, "index": 0}],
            provider_specific_fields={"thinking_blocks": [raw]},
        )
        return SimpleNamespace(choices=[SimpleNamespace(index=0, delta=delta, finish_reason=None)])

    return [chunk(piece) for piece in _pieces(_REASONING, 6)] + [chunk("", _OPAQUE)] + _chat_stream()


@pytest.mark.asyncio
async def test_the_provider_s_own_streamed_thinking_is_masked_and_unsigned_too() -> None:
    """S40-16j: the guard masked `thinking_blocks` and let the provider's copy of the same thinking
    through, a few characters a chunk — the secret left whole, in pieces, with its signature."""
    chunks = await _streamed(_provider_thinking_stream(), _MARKED)
    assert len(chunks) == len(_provider_thinking_stream())
    extras = [getattr(chunk.choices[0].delta, "provider_specific_fields", None) or {} for chunk in chunks]
    raw = [block for extra in extras for block in extra.get("thinking_blocks") or []]
    assert "".join(block["thinking"] for block in raw) == _MASKED_REASONING
    assert not any("signature" in block for block in raw), "the provider's signature of masked thinking"


@pytest.mark.asyncio
async def test_the_provider_s_own_streamed_thinking_reaches_an_unmarked_key_signed() -> None:
    chunks = await _streamed(_provider_thinking_stream(), None)
    extras = [getattr(chunk.choices[0].delta, "provider_specific_fields", None) or {} for chunk in chunks]
    raw = [block for extra in extras for block in extra.get("thinking_blocks") or []]
    assert "".join(block["thinking"] for block in raw) == _REASONING
    assert raw[-1]["signature"] == _OPAQUE


@pytest.mark.asyncio
async def test_a_streamed_chat_reasoning_is_masked_though_each_secret_straddles_chunks() -> None:
    chunks = await _streamed(_chat_reasoning_stream(), _MARKED)
    assert len(chunks) == len(_chat_reasoning_stream())
    deltas = [chunk.choices[0].delta for chunk in chunks]
    assert "".join(getattr(d, "reasoning_content", None) or "" for d in deltas) == _MASKED_REASONING
    blocks = [block for d in deltas for block in getattr(d, "thinking_blocks", None) or []]
    assert "".join(block["thinking"] for block in blocks) == _MASKED_REASONING
    assert "signature" not in blocks[-1], "the signature of a masked thinking block is dropped (S40-21d)"
    assert _chat_text(chunks)[0] == _MASKED_ANSWER


@pytest.mark.asyncio
async def test_a_streamed_anthropic_thinking_is_masked_its_signature_dropped() -> None:
    def delta(kind: str, field: str, text: str) -> bytes:
        return _sse({"type": "content_block_delta", "index": 0, "delta": {"type": kind, field: text}})

    events = [_sse({"type": "content_block_start", "index": 0, "content_block": {"type": "thinking"}})]
    events += [delta("thinking_delta", "thinking", piece) for piece in _pieces(_REASONING, 5)]
    events += [
        delta("signature_delta", "signature", _OPAQUE),
        _sse({"type": "content_block_stop", "index": 0}),
    ]
    chunks = await _streamed(events, _MARKED)
    assert len(chunks) == len(events)
    sent = [json.loads(chunk.split(b"\ndata: ")[1]) for chunk in chunks if chunk]
    thinking = "".join(event["delta"].get("thinking", "") for event in sent if "delta" in event)
    assert thinking == _MASKED_REASONING
    assert chunks[-2] == b"", "S40-21d: the signature of a masked thinking block never goes out"
    assert b"signature" not in b"".join(chunks)


@pytest.mark.asyncio
async def test_a_thinking_block_with_nothing_to_mask_keeps_its_signature() -> None:
    """S40-21d drops a signature only where the text it signs was changed."""
    clean = "I read the file and found nothing secret.\n"
    answer = {"type": "message", "content": [{"type": "thinking", "thinking": clean, "signature": _OPAQUE}]}
    assert (await _answer(answer, _MARKED))["content"][0]["signature"] == _OPAQUE

    def delta(kind: str, field: str, text: str) -> bytes:
        return _sse({"type": "content_block_delta", "index": 0, "delta": {"type": kind, field: text}})

    events = [delta("thinking_delta", "thinking", piece) for piece in _pieces(clean, 5)]
    events += [
        delta("signature_delta", "signature", _OPAQUE),
        _sse({"type": "content_block_stop", "index": 0}),
    ]
    out = await _streamed(events, _MARKED)
    assert out[-2] == events[-2], "the signature goes out byte for byte"
    sent = [json.loads(chunk.split(b"\ndata: ")[1]) for chunk in out]
    assert "".join(event["delta"].get("thinking", "") for event in sent if "delta" in event) == clean


@pytest.mark.asyncio
async def test_a_streamed_refusal_and_legacy_function_call_are_masked_across_chunks() -> None:
    """S40-21d: fields S40-21c left to the per-chunk pass, where a cut secret went through whole."""
    refusal = f"I will not print {_GH} or {_AWS}\n"

    def chunk(finish: str | None = None, **delta: Any) -> SimpleNamespace:
        choice = SimpleNamespace(index=0, delta=SimpleNamespace(**delta), finish_reason=finish)
        return SimpleNamespace(choices=[choice])

    chunks = [chunk(refusal=piece) for piece in _pieces(refusal, 5)]
    chunks += [
        chunk(function_call=SimpleNamespace(name=None, arguments=piece)) for piece in _pieces(_ARGUMENTS, 4)
    ]
    chunks.append(chunk(finish="function_call"))
    out = await _streamed(chunks, _MARKED)
    deltas = [c.choices[0].delta for c in out]
    assert "".join(getattr(d, "refusal", None) or "" for d in deltas) == mask(refusal)[0]
    legacy = "".join(d.function_call.arguments for d in deltas if getattr(d, "function_call", None))
    assert json.loads(legacy) == {"path": "k.txt", "content": REDACTED}


def _cut_stream(newline: bytes = b"\n", first: str = _GH, second: str = _AWS) -> bytes:
    """One Anthropic answer as the network carries it: text beyond ASCII, a ping, a tool call, secrets."""
    text = f"≥7 days → 🔑 {first}\nsecond line, nothing in it\n"
    call = json.dumps({"path": "k.txt", "content": f"≥ {second}\n| a | b |\n"}, ensure_ascii=False)

    def event(data: dict[str, Any]) -> bytes:
        return f"event: {data['type']}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()

    def delta(index: int, kind: str, field: str, piece: str) -> bytes:
        return event({"type": "content_block_delta", "index": index, "delta": {"type": kind, field: piece}})

    events = [delta(0, "text_delta", "text", piece) for piece in _pieces(text, 9)]
    events += [event({"type": "content_block_stop", "index": 0}), b": ping\n\n"]
    events += [delta(1, "input_json_delta", "partial_json", piece) for piece in _pieces(call, 9)]
    events += [event({"type": "content_block_stop", "index": 1}), event({"type": "message_stop"})]
    return b"".join(events).replace(b"\n", newline)


@pytest.mark.asyncio
@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
async def test_what_goes_out_does_not_depend_on_where_the_network_cut_the_bytes(newline: bytes) -> None:
    """An event cut between two chunks used to go out beside the channel that held its neighbours, so
    the text came out in another order and a tool call's arguments were no longer JSON."""
    raw = _cut_stream(newline)
    whole = b"".join(await _streamed([raw], _MARKED))
    text, arguments = _anthropic_text([whole.replace(b"\r", b"")])
    assert text == f"≥7 days → 🔑 {REDACTED}\nsecond line, nothing in it\n"
    assert json.loads(arguments) == {"path": "k.txt", "content": f"≥ {REDACTED}\n| a | b |\n"}
    for at in range(1, len(raw)):
        assert b"".join(await _streamed([raw[:at], raw[at:]], _MARKED)) == whole, f"cut at byte {at}"
    for size in (1, 2, 3, 7, 64, 1000):
        cut = [raw[at : at + size] for at in range(0, len(raw), size)]
        assert b"".join(await _streamed(cut, _MARKED)) == whole, f"chunks of {size} bytes"


def test_a_large_event_is_searched_once_not_again_at_each_chunk(monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard runs on the gateway's event loop: searching again what already arrived made an event
    of a few megabytes hold every other request for minutes."""

    class Counted:
        searched = 0

        def finditer(self, raw: bytes) -> Any:
            Counted.searched += len(raw)
            return pattern.finditer(raw)

        def split(self, raw: bytes) -> Any:
            return pattern.split(raw)

    pattern = llm_guardrail._SSE_END
    monkeypatch.setattr(llm_guardrail, "_SSE_END", Counted())
    raw = _sse({"type": "content_block_start", "index": 0, "content_block": {"data": "A" * 200_000}})
    guard = llm_guardrail.StreamGuard()
    chunks = [raw[at : at + 100] for at in range(0, len(raw), 100)]
    for chunk in chunks:
        guard.feed(chunk)
    assert guard.ready() == [raw]
    assert Counted.searched <= len(raw) + 3 * len(chunks)


@pytest.mark.asyncio
async def test_a_stream_with_nothing_to_mask_says_the_same_wherever_it_is_cut() -> None:
    clean = _cut_stream(first="no secret", second="none")
    said = _anthropic_text([clean])
    for at in range(1, len(clean)):
        cut = [clean[:at], clean[at:]]
        assert _anthropic_text([b"".join(await _streamed(cut, _MARKED))]) == said, f"cut at byte {at}"
        assert await _streamed(cut, None) == cut, "a key that asks for no mask gets its bytes untouched"


@pytest.mark.asyncio
async def test_a_secret_in_one_event_cut_between_two_chunks_is_masked_at_every_cut() -> None:
    delta = {"type": "text_delta", "text": f"key {_GH} end\n"}
    raw = _sse({"type": "content_block_delta", "index": 0, "delta": delta})
    for at in range(1, len(raw)):
        out = b"".join(await _streamed([raw[:at], raw[at:]], _MARKED))
        assert _GH.encode() not in out, f"cut at byte {at}"
        assert _anthropic_text([out])[0] == f"key {REDACTED} end\n"


@pytest.mark.asyncio
async def test_a_stream_that_stops_anywhere_lets_no_secret_out() -> None:
    raw = _cut_stream()
    whole = "".join(_anthropic_text([raw]))
    for at in range(1, len(raw)):
        out = b"".join(await _streamed([raw[:at]], _MARKED))
        assert _GH.encode() not in out and _AWS.encode() not in out, f"stopped at byte {at}"
        for block in out.split(b"\n\n"):  # a half event is discarded, never sent as it is
            for line in block.split(b"\n"):
                assert not line.startswith(b"data: {") or json.loads(line[5:]), f"stopped at byte {at}"
        said = "".join(_anthropic_text([out]))
        assert REDACTED in said or whole.startswith(said), f"stopped at byte {at}"


@pytest.mark.asyncio
async def test_a_last_event_without_its_blank_line_still_goes_out() -> None:
    last = _sse({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "end"}})
    for ending in (b"", b"\n"):
        out = await _streamed([last.rstrip(b"\n") + ending], _MARKED)
        assert _anthropic_text(out)[0] == "end"
    assert b"".join(await _streamed([b"data: [DONE]"], _MARKED)) == b"data: [DONE]"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [f": note {_GH}\n\n", f'[{{"text": "{_GH}"}}]', f"data: not json {_GH}\n\n", f"data: {_GH}"],
    ids=["comment", "no event stream", "data that is no JSON", "no end"],
)
async def test_bytes_that_are_no_json_event_are_read_too(body: str) -> None:
    raw = body.encode()
    for at in range(1, len(raw)):
        out = b"".join(await _streamed([raw[:at], raw[at:]], _MARKED))
        assert out == body.replace(_GH, REDACTED).encode(), f"cut at byte {at}"
    assert b"".join(await _streamed([b"\xff\xfe caf\xc3"], _MARKED)) == b"\xff\xfe caf\xc3"


@pytest.mark.asyncio
async def test_an_event_whose_data_spreads_over_two_lines_is_one_value() -> None:
    raw = (
        b'event: content_block_delta\ndata: {"type": "content_block_delta", "index": 0,\n'
        b'data: "delta": {"type": "text_delta", "text": "' + _GH.encode() + b'"}}\n\n'
    )
    out = b"".join(await _streamed([raw], _MARKED))
    assert out.count(b"data:") == 1 and _anthropic_text([out])[0] == REDACTED


def _responses_stream() -> list[SimpleNamespace]:
    """LiteLLM's Responses events: deltas cut every 5 characters, then `.done` events repeating the
    text whole, then the final response."""

    def event(kind: str, **fields: Any) -> SimpleNamespace:
        return SimpleNamespace(type=kind, **fields)

    events = [event("response.created", response=SimpleNamespace(output=[]))]
    events += [
        event("response.reasoning_summary_text.delta", output_index=0, summary_index=0, delta=piece)
        for piece in _pieces(_REASONING, 5)
    ]
    events.append(
        event("response.reasoning_summary_text.done", output_index=0, summary_index=0, text=_REASONING)
    )
    events += [
        event("response.output_text.delta", output_index=1, content_index=0, delta=piece)
        for piece in _pieces(_ANSWER, 5)
    ]
    events.append(event("response.output_text.done", output_index=1, content_index=0, text=_ANSWER))
    events += [
        event("response.function_call_arguments.delta", output_index=2, delta=piece)
        for piece in _pieces(_ARGUMENTS, 4)
    ]
    events.append(event("response.function_call_arguments.done", output_index=2, arguments=_ARGUMENTS))
    return [*events, event("response.completed", response=_responses_answer())]


@pytest.mark.asyncio
async def test_a_streamed_responses_answer_is_masked_its_deltas_its_done_events_its_final_response() -> None:
    chunks = await _streamed(_responses_stream(), _MARKED)
    assert len(chunks) == len(_responses_stream())

    def joined(kind: str) -> str:
        return "".join(chunk.delta for chunk in chunks if chunk.type == kind)

    assert joined("response.reasoning_summary_text.delta") == _MASKED_REASONING
    assert joined("response.output_text.delta") == _MASKED_ANSWER
    assert json.loads(joined("response.function_call_arguments.delta")) == {
        "path": "k.txt",
        "content": REDACTED,
    }
    done = {chunk.type: chunk for chunk in chunks if chunk.type.endswith(".done")}
    assert done["response.output_text.done"].text == _MASKED_ANSWER
    assert done["response.reasoning_summary_text.done"].text == _MASKED_REASONING
    reasoning, message, _call = chunks[-1].response.output
    assert message.content[0].text == _MASKED_ANSWER and reasoning.encrypted_content == _OPAQUE
    assert await _streamed(_responses_stream(), None) != chunks, "the unmarked stream is the provider's"


@pytest.mark.asyncio
async def test_a_chunk_field_no_channel_reads_is_masked_whole_on_its_way_out() -> None:
    chunk = SimpleNamespace(choices=[], provider_specific_fields={"note": f"key {_AWS}"})
    (sent,) = await _streamed([chunk], _MARKED)
    assert sent.provider_specific_fields == {"note": f"key {REDACTED}"}
    start = {
        "type": "content_block_start",
        "index": 0,
        "content_block": {"type": "text", "text": f"key {_AWS}"},
    }
    (event,) = await _streamed([_sse(start)], _MARKED)
    assert json.loads(event.split(b"\ndata: ")[1])["content_block"]["text"] == f"key {REDACTED}"


def _failing_mask(monkeypatch: pytest.MonkeyPatch) -> None:
    """The guard breaks on the first text that holds the secret, as a bug or a new shape would."""
    real = llm_guardrail.mask

    def failing(text: str) -> tuple[str, int]:
        if _AWS in text:
            raise RuntimeError("the guard fails")
        return real(text)

    monkeypatch.setattr(llm_guardrail, "mask", failing)


@pytest.mark.asyncio
async def test_a_guard_that_fails_on_an_answer_withholds_it(monkeypatch: pytest.MonkeyPatch) -> None:
    _failing_mask(monkeypatch)
    with pytest.raises(RuntimeError, match="the guard fails"):
        await _answer(_chat_answer(), _MARKED)


@pytest.mark.asyncio
async def test_a_guard_that_fails_on_a_stream_stops_it_before_the_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _failing_mask(monkeypatch)

    async def upstream() -> AsyncIterator[Any]:
        for chunk in _chat_stream():
            yield chunk

    guard = ChoregosGuardrail(guardrail_name="choregos-secrets", event_hook="post_call", default_on=True)
    sent: list[Any] = []
    with pytest.raises(RuntimeError, match="the guard fails"):
        async for chunk in guard.async_post_call_streaming_iterator_hook(_Key(_MARKED), upstream(), {}):
            sent.append(chunk)
    assert _chat_text(sent) == ("", ""), "the first line holds the secret: no text of it went out"


def test_a_key_guarded_for_personal_data_masks_it_in_the_request() -> None:
    import asyncio
    from types import SimpleNamespace

    guard = llm_guardrail.ChoregosGuardrail()
    key = SimpleNamespace(metadata={llm_guardrail.PII_METADATA_KEY: "mask:email"})
    data = {"messages": [{"role": "user", "content": "write to jane@example.com or 06 12 34 56 78"}]}
    out = asyncio.run(guard.async_pre_call_hook(key, None, data, "acompletion"))
    assert (
        "[PII:email]" in out["messages"][0]["content"] and "06 12 34 56 78" in out["messages"][0]["content"]
    )
    plain = {"messages": [{"role": "user", "content": "jane@example.com"}]}
    unguarded = SimpleNamespace(metadata={})
    assert asyncio.run(guard.async_pre_call_hook(unguarded, None, plain, "acompletion")) == plain


def test_a_key_set_to_block_stops_a_request_holding_personal_data() -> None:
    import asyncio
    from types import SimpleNamespace

    import pytest

    guard = llm_guardrail.ChoregosGuardrail()
    key = SimpleNamespace(metadata={llm_guardrail.PII_METADATA_KEY: "block:email"})
    with pytest.raises(ValueError, match="personal data"):
        asyncio.run(
            guard.async_pre_call_hook(key, None, {"messages": [{"role": "user", "content": "a@b.fr"}]}, "c")
        )
    clean = {"messages": [{"role": "user", "content": "hello"}]}
    assert asyncio.run(guard.async_pre_call_hook(key, None, clean, "c")) == clean


# ───────────────────────────── the provider's own web tools (#786) ─────────────────────────────

_SERVER_WEB_TOOLS = {
    "anthropic-search": {"tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]},
    "anthropic-fetch": {"tools": [{"type": "web_fetch_20250910", "name": "web_fetch"}]},
    "openai-responses": {"tools": [{"type": "web_search_preview"}]},
    "openai-chat": {"web_search_options": {"search_context_size": "low"}},
    "gemini-search": {"tools": [{"googleSearch": {}}]},
    "gemini-enterprise": {"tools": [{"enterpriseWebSearch": {}}]},
    "gemini-url": {"tools": [{"url_context": {}}]},
}


@pytest.mark.parametrize("asked", _SERVER_WEB_TOOLS.values(), ids=_SERVER_WEB_TOOLS.keys())
async def test_a_key_whose_policy_denies_the_web_tools_cannot_ask_the_provider_for_them(
    asked: dict[str, Any],
) -> None:
    """ADR 0083 rated the provider-side search advisory: the runner turns the CLI's tool off, the gateway
    forwarded whatever the request named. A key minted under `builtin_web_tools: deny` is now refused."""
    data = {"model": "platform/standard", "messages": [{"role": "user", "content": "news?"}], **asked}
    denied = llm_guardrail.web_tools_metadata(False)
    assert denied == {llm_guardrail.WEB_TOOLS_METADATA_KEY: llm_guardrail.WEB_TOOLS_DENY}
    with pytest.raises(ValueError, match=r"builtin_web_tools: deny"):
        await _hook(json.loads(json.dumps(data)), denied)
    with pytest.raises(ValueError, match=r"builtin_web_tools: deny"):
        await _hook(json.loads(json.dumps(data)), {**denied, GUARD_METADATA_KEY: GUARD_REDACT})
    assert await _hook(json.loads(json.dumps(data)), llm_guardrail.web_tools_metadata(True)) == data
    assert await _hook(json.loads(json.dumps(data)), None) == data


async def test_a_denied_key_keeps_its_own_tools_and_the_request_cannot_lift_the_deny() -> None:
    own = {"type": "function", "function": {"name": "web_search", "parameters": {"type": "object"}}}
    data = {"model": "m", "messages": [], "tools": [own, {"name": "read_file", "input_schema": {}}]}
    denied = llm_guardrail.web_tools_metadata(False)
    assert await _hook(json.loads(json.dumps(data)), denied) == data, (
        "a function the agent defines is its own"
    )
    lifted = {**data, "metadata": {llm_guardrail.WEB_TOOLS_METADATA_KEY: "allow"}, "web_search_options": {}}
    with pytest.raises(ValueError, match="web_search_options"):
        await _hook(lifted, denied)


@pytest.mark.asyncio
async def test_a_streamed_legacy_completion_is_masked_across_its_chunks() -> None:
    """`/completions`: the text, and the reasoning LiteLLM adds, are on the choice itself."""

    def chunk(finish: str | None = None, **fields: Any) -> SimpleNamespace:
        return SimpleNamespace(choices=[SimpleNamespace(index=0, finish_reason=finish, **fields)])

    def stream() -> list[Any]:
        chunks = [chunk(text=None, reasoning_content=piece) for piece in _pieces(_ANSWER, 5)]
        chunks += [chunk(text=piece, reasoning_content=None) for piece in _pieces(_ANSWER, 5)]
        return [*chunks, chunk(finish="stop", text="")]

    def read(chunks: list[Any], field: str) -> str:
        return "".join(getattr(c.choices[0], field, None) or "" for c in chunks)

    masked = await _streamed(stream(), {GUARD_METADATA_KEY: GUARD_REDACT})
    assert len(masked) == len(stream())
    assert read(masked, "text") == read(masked, "reasoning_content") == _MASKED_ANSWER
    assert read(await _streamed(stream(), None), "text") == _ANSWER


def _gemini(*parts: dict[str, Any], finish: str | None = None) -> dict[str, Any]:
    end = {"finishReason": finish} if finish else {}
    return {"candidates": [{"index": 0, "content": {"role": "model", "parts": list(parts)}, **end}]}


@pytest.mark.asyncio
async def test_a_gemini_request_is_masked_but_for_its_media_and_signatures() -> None:
    blob = {"inlineData": {"mimeType": "image/png", "data": _AWS}, "thoughtSignature": _AWS}
    parts = [{"text": _ANSWER}, blob, {"functionCall": {"name": "f", "args": {"inlineData": _AWS}}}]
    request = {"contents": [{"role": "user", "parts": parts}], "systemInstruction": {"parts": parts[:1]}}
    sent = await _hook(request, {GUARD_METADATA_KEY: GUARD_REDACT})
    text, media, call = sent["contents"][0]["parts"]
    assert text == {"text": _MASKED_ANSWER} == sent["systemInstruction"]["parts"][0]
    assert media == blob
    assert call["functionCall"]["args"] == {"inlineData": REDACTED}


@pytest.mark.asyncio
async def test_a_streamed_gemini_answer_is_masked_across_its_chunks() -> None:
    def stream() -> list[bytes]:
        chunks = [_gemini({"text": piece, "thought": True}) for piece in _pieces(_ANSWER, 5)]
        chunks += [_gemini({"text": piece}) for piece in _pieces(_ANSWER, 5)]
        chunks.append(_gemini({"functionCall": {"name": "f", "args": {"content": _AWS}}}, finish="STOP"))
        return [f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks]

    def read(chunks: list[bytes]) -> tuple[str, str, Any]:
        parts = [json.loads(c[5:])["candidates"][0]["content"]["parts"][0] for c in chunks]
        thought = "".join(p["text"] for p in parts if p.get("thought"))
        text = "".join(p["text"] for p in parts if "text" in p and not p.get("thought"))
        return thought, text, parts[-1]["functionCall"]["args"]["content"]

    masked = await _streamed(stream(), {GUARD_METADATA_KEY: GUARD_REDACT})
    assert read(masked) == (_MASKED_ANSWER, _MASKED_ANSWER, REDACTED)
    assert await _streamed(stream(), None) == stream()


class _Rejoining(llm_guardrail._Channel):
    """The reference: the held text is joined from the carry and every slot, and searched whole, at each
    delta. What goes out, and when, is this."""

    def __init__(self) -> None:
        self.slots = []
        self.masked = 0
        self.carry = ""

    def add(self, slot: Any) -> None:
        self.slots.append(slot)
        text = self.carry + "".join(held.text for held in self.slots)
        cut = text.rfind("\n") + 1
        if not cut and len(text) > llm_guardrail.HOLD_MAX:
            cut = max(text.rfind(" "), text.rfind("\t")) + 1
        if not cut or (cut < len(text) and len(self.slots) < 2):
            return
        self.carry = text[cut:]
        self._release(text[:cut], keep_last=bool(self.carry))

    def close(self) -> None:
        if self.slots:
            text = self.carry + "".join(held.text for held in self.slots)
            self.carry = ""
            self._release(text, keep_last=False)


def _random_deltas(seed: int) -> list[tuple[str, str, str | None]]:
    """A stream of (content, reasoning, finish_reason) cut at random, secrets included; the seed decides
    how often the text holds a line break or a blank, down to never."""
    random_ = random.Random(seed)
    words = ["ab", "x.y-z", "Bearer", "https://bot:", "@host/", _AWS, _GH, _ANT, _BEARER_VALUE, _PASSWORD]
    blanks = random_.choice([[""], [" "], ["\t"], ["\n"], ["", "", "", " ", "\t", "\n", "\r\n"]])
    often = random_.choice([0.02, 0.2, 0.7])

    def text() -> str:
        parts = []
        for _ in range(random_.randint(0, 80)):
            parts.append(random_.choice(words))
            if random_.random() < often:
                parts.append(random_.choice(blanks))
        return "".join(parts)

    def cut(whole: str) -> list[str]:
        size = random_.choice([1, 3, 12, 60])
        pieces = []
        while whole:
            at = random_.randint(1, size)
            pieces.append(whole[:at])
            whole = whole[at:]
        return pieces

    deltas = list(itertools.zip_longest(cut(text()), cut(text()), fillvalue=""))
    return [(c, r, "stop" if random_.random() < 0.01 else None) for c, r in deltas]


def _released(deltas: list[tuple[str, str, str | None]]) -> tuple[list[Any], int]:
    """What each delta lets out, step by step, then the end of the stream, and how much was masked."""
    guard = llm_guardrail.StreamGuard()
    steps = []

    def read(chunks: list[Any]) -> list[tuple[str, str]]:
        return [(c.choices[0].delta.content, c.choices[0].delta.reasoning_content) for c in chunks]

    for content, reasoning, finish in deltas:
        delta = SimpleNamespace(content=content, reasoning_content=reasoning)
        guard.feed(SimpleNamespace(choices=[SimpleNamespace(index=0, delta=delta, finish_reason=finish)]))
        steps.append(read(guard.ready()))
    steps.append(read(guard.finish()))
    return steps, guard.masked


@pytest.mark.parametrize("hold_max", [1, 16, 200, llm_guardrail.HOLD_MAX])
def test_holding_pieces_lets_out_what_joining_them_at_each_delta_did(
    monkeypatch: pytest.MonkeyPatch, hold_max: int
) -> None:
    monkeypatch.setattr(llm_guardrail, "HOLD_MAX", hold_max)
    streams = [_random_deltas(seed) for seed in range(300)]
    now = [_released(stream) for stream in streams]
    monkeypatch.setattr(llm_guardrail, "_Channel", _Rejoining)
    for seed, stream in enumerate(streams):
        assert _released(stream) == now[seed], f"seed {seed}"


def test_held_text_is_read_and_searched_once_not_again_at_each_delta(monkeypatch: pytest.MonkeyPatch) -> None:
    """A text with no space is held to its end: joining and searching all of it again at each delta cost
    seconds of CPU on the gateway's event loop for a text of a megabyte."""
    read = searched = 0

    class Counted(llm_guardrail._Slot):
        @property
        def text(self) -> str:
            nonlocal read
            read += len(self._text)
            return self._text

        @text.setter
        def text(self, new: str) -> None:
            self._text = new

    def count(frame: Any, event: str, called: Any) -> None:
        nonlocal searched
        if event == "c_call" and called.__name__ == "rfind":
            searched += len(called.__self__)

    monkeypatch.setattr(llm_guardrail, "_Slot", Counted)
    guard = llm_guardrail.StreamGuard()
    deltas, size = 2000, 16
    previous = sys.getprofile()
    sys.setprofile(count)
    try:
        for _ in range(deltas):
            delta = SimpleNamespace(content="a" * size)
            guard.feed(SimpleNamespace(choices=[SimpleNamespace(index=0, delta=delta, finish_reason=None)]))
            assert guard.ready() == []
    finally:
        sys.setprofile(previous)
    assert read <= deltas * size
    assert searched <= 3 * deltas * size  # one search each for a line break, a space, a tab
    assert "".join(c.choices[0].delta.content for c in guard.finish()) == "a" * deltas * size
