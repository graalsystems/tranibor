"""A prompt agent's tool loop (ADR 0080), against a scripted model."""

from __future__ import annotations

import json
from typing import Any

import pytest
from tranibor_core.prompt_loop import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    LoopOutcome,
    LoopRequest,
    LoopTool,
    run_loop,
)

pytestmark = pytest.mark.asyncio

LOOKUP = LoopTool(
    "lookup", "Look a ticket up.", {"type": "object", "properties": {"key": {"type": "string"}}}
)


def _model(*replies: dict[str, Any]) -> tuple[Any, list[dict[str, Any]]]:
    script, bodies = list(replies), []

    async def complete(body: dict[str, Any]) -> dict[str, Any]:
        bodies.append(json.loads(json.dumps(body)))
        message = dict(script.pop(0)) if script else {"role": "assistant", "content": ""}
        finish = message.pop("finish_reason", "stop")
        return {
            "choices": [{"message": message, "finish_reason": finish}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2},
        }

    return complete, bodies


async def _loop(
    complete: Any,
    call_tool: Any,
    *,
    messages: list[dict[str, Any]] | None = None,
    max_turns: int = 5,
    tool_choice: Any = "auto",
    max_output_tokens: int | None = None,
    response_format: Any = "text",
    **hooks: Any,
) -> LoopOutcome:
    request = LoopRequest("m", max_turns, max_output_tokens, tool_choice, response_format)
    return await run_loop(
        request, [] if messages is None else messages, [LOOKUP], complete, call_tool, **hooks
    )


def _call(name: str, arguments: dict[str, Any] | str = "{}", call_id: str = "c1") -> dict[str, Any]:
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{"id": call_id, "type": "function", "function": {"name": name, "arguments": raw}}],
    }


def _say(text: str) -> dict[str, Any]:
    return {"role": "assistant", "content": text}


async def test_the_tool_answer_reaches_the_model_and_its_text_ends_the_loop() -> None:
    complete, bodies = _model(_call("lookup", {"key": "A-1"}), _say("A-1 is open."))
    called: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        called.append((name, arguments))
        return "A-1: open"

    outcome = await _loop(
        complete,
        call_tool,
        messages=[{"role": "user", "content": "Is A-1 open?"}],
        max_turns=5,
    )
    assert (outcome.status, outcome.text, outcome.turns, outcome.tool_calls) == (
        "final",
        "A-1 is open.",
        2,
        1,
    )
    assert called == [("lookup", {"key": "A-1"})]
    assert bodies[1]["messages"][-1] == {"role": "tool", "tool_call_id": "c1", "content": "A-1: open"}
    assert bodies[0]["tools"][0]["function"]["name"] == "lookup"
    assert outcome.usage == {"prompt_tokens": 6, "completion_tokens": 4}


async def test_the_loop_stops_at_max_turns() -> None:
    complete, bodies = _model(*[_call("lookup", {"key": "A-1"}, f"c{n}") for n in range(10)])

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        return "again"

    outcome = await _loop(complete, call_tool, messages=[], max_turns=3)
    assert outcome.status == "max_turns"
    assert outcome.turns == 3 and len(bodies) == 3, "no fourth model call"


async def test_a_tool_the_model_invents_is_never_called() -> None:
    complete, bodies = _model(_call("delete_everything", {"all": True}), _say("Done."))
    called: list[str] = []
    events: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        called.append(name)
        return ""

    async def on_event(type_: str, payload: dict[str, Any]) -> None:
        events.append((type_, payload))

    outcome = await _loop(
        complete,
        call_tool,
        messages=[],
        max_turns=5,
        on_event=on_event,
    )
    assert called == [] and outcome.refused == ["delete_everything"] and outcome.tool_calls == 0
    assert "no tool named `delete_everything`" in bodies[1]["messages"][-1]["content"]
    assert ("prompt.tool_refused", {"tool": "delete_everything", "reason": "not offered"}) in events


async def test_unreadable_arguments_go_back_to_the_model() -> None:
    complete, bodies = _model(_call("lookup", "{not json"), _say("Sorry."))

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        raise AssertionError("never called")

    await _loop(complete, call_tool, messages=[], max_turns=5)
    assert "not valid JSON" in bodies[1]["messages"][-1]["content"]


async def test_stop_when_ends_the_loop_after_the_tool_answer() -> None:
    complete, bodies = _model(_call("lookup", {"key": "A-1"}), _say("never asked"))
    done: list[bool] = []

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        done.append(True)
        return "ok"

    outcome = await _loop(
        complete,
        call_tool,
        messages=[],
        max_turns=5,
        stop_when=lambda: bool(done),
    )
    assert outcome.status == "stopped" and len(bodies) == 1


async def test_on_final_sends_the_model_back_and_its_turns_count() -> None:
    complete, bodies = _model(_say("I think so."), _say("Still text."))
    reminded: list[str] = []

    async def on_final(text: str) -> str | None:
        reminded.append(text)
        return "Submit your result." if len(reminded) == 1 else None

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        return ""

    outcome = await _loop(
        complete,
        call_tool,
        messages=[],
        max_turns=5,
        on_final=on_final,
        tool_choice="required",
        max_output_tokens=50,
        response_format="json_object",
    )
    assert outcome.status == "final" and outcome.turns == 2
    assert bodies[1]["messages"][-1] == {"role": "user", "content": "Submit your result."}
    assert bodies[0]["tool_choice"] == "required" and bodies[0]["max_tokens"] == 50
    assert bodies[0]["response_format"] == {"type": "json_object"}


async def test_tool_choice_none_offers_no_tool() -> None:
    complete, bodies = _model(_say("Hello."))

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        return ""

    await _loop(
        complete,
        call_tool,
        messages=[],
        max_turns=1,
        tool_choice="none",
    )
    assert "tools" not in bodies[0]


async def test_a_tool_call_cut_at_the_output_limit_is_not_run_and_the_model_is_told() -> None:
    # tranibor#2807: the cut call kept only the keys finished before the cut, as valid JSON.
    cut = {**_call("lookup", {"key": "A-"}), "finish_reason": "length"}
    complete, bodies = _model(cut, _call("lookup", {"key": "A-1"}, call_id="c2"), _say("done"))
    called: list[dict[str, Any]] = []
    events: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        called.append(arguments)
        return "open"

    async def on_event(type_: str, payload: dict[str, Any]) -> None:
        events.append((type_, payload))

    messages: list[dict[str, Any]] = []
    outcome = await _loop(complete, call_tool, messages=messages, max_output_tokens=300, on_event=on_event)

    assert called == [{"key": "A-1"}]
    assert outcome.status == "final" and outcome.tool_calls == 1
    told = next(m for m in messages if m.get("tool_call_id") == "c1")
    assert "NOT called" in told["content"] and "300 tokens" in told["content"]
    assert ("prompt.output_cut", {"turn": 1, "tool_calls": 1, "limit": 300}) in events
    assert len(bodies) == 3


async def test_an_answer_cut_before_anything_came_back_is_not_the_answer() -> None:
    """Found in production on 2026-12-21: a tool's input held by the gateway until the cut never arrives, and
    the answer reads as empty. It is not a final answer: the model is told, and its next answer counts."""
    cut = {"role": "assistant", "content": None, "finish_reason": "length"}
    complete, bodies = _model(cut, _say("A shorter answer."))
    events: list[tuple[str, dict[str, Any]]] = []

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        raise AssertionError("nothing is called")

    async def on_event(type_: str, payload: dict[str, Any]) -> None:
        events.append((type_, payload))

    messages: list[dict[str, Any]] = [{"role": "user", "content": "Write the script."}]
    outcome = await _loop(complete, call_tool, messages=messages, max_output_tokens=300, on_event=on_event)

    assert outcome.status == "final" and outcome.text == "A shorter answer."
    assert outcome.cuts == 1 and outcome.cut_at == 300
    assert ("prompt.output_cut", {"turn": 1, "tool_calls": 0, "limit": 300}) in events
    told = bodies[1]["messages"][-1]
    assert told["role"] == "user" and "cut at the output limit (300 tokens)" in told["content"]
    assert not any(m.get("role") == "assistant" and not m.get("content") for m in bodies[1]["messages"]), (
        "the empty cut answer is not sent back as an assistant message"
    )


async def test_answers_cut_twice_in_a_row_stop_the_loop_and_say_so() -> None:
    """Each cut answer costs the whole output limit (two minutes in production): told once and cut again, the
    loop stops with `output_cut` instead of ending as an empty `final`."""
    cut_call = {**_call("lookup", '{"key": "A-'), "finish_reason": "length"}
    silent = {"role": "assistant", "content": None, "finish_reason": "length"}
    complete, bodies = _model(cut_call, silent, _say("never asked"))

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        raise AssertionError("a cut call is never run")

    outcome = await _loop(complete, call_tool, max_output_tokens=300)

    assert outcome.status == "output_cut" and outcome.cuts == 2 and outcome.cut_at == 300
    assert outcome.text == "" and outcome.tool_calls == 0
    assert len(bodies) == 2, "the loop stopped at the second cut"


async def test_a_cut_then_a_whole_answer_resets_the_count() -> None:
    cut_call = {**_call("lookup", '{"key": "A-'), "finish_reason": "length"}
    complete, bodies = _model(
        cut_call, _call("lookup", {"key": "A-1"}, call_id="c2"), cut_call, _say("A-1 is open.")
    )

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        return "open"

    outcome = await _loop(complete, call_tool, max_output_tokens=300)

    assert outcome.status == "final" and outcome.cuts == 2 and outcome.tool_calls == 1
    assert len(bodies) == 4


async def test_a_request_that_sets_no_output_limit_asks_for_the_default() -> None:
    complete, bodies = _model(_say("ok"))

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        return ""

    await _loop(complete, call_tool)

    assert bodies[0]["max_tokens"] == DEFAULT_MAX_OUTPUT_TOKENS


async def test_the_openai_shaped_cache_read_is_summed_flat_as_cached_tokens() -> None:
    """ADR 0289: the loop's count is what a turn books when the gateway has not written its spend yet, so
    the cache read nested under `prompt_tokens_details` must reach it."""

    async def complete(body: dict[str, Any]) -> dict[str, Any]:
        return {
            "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 9,
                "completion_tokens": 1,
                "prompt_tokens_details": {"cached_tokens": 6},
            },
        }

    outcome = await _loop(complete, None)
    assert outcome.usage["cached_tokens"] == 6 and outcome.usage["prompt_tokens"] == 9


async def test_a_tool_a_call_adds_is_offered_from_the_next_call_on() -> None:
    """ADR 0296: `call_tool` extends the list in place; before that, the tool is refused as not offered."""
    late = LoopTool("late", "Comes later", {"type": "object"}, tier=3)
    tools = [LoopTool("load", "Loads", {"type": "object"})]
    called: list[str] = []

    async def call_tool(name: str, arguments: dict[str, Any]) -> str:
        called.append(name)
        if name == "load":
            tools.append(late)
        return "ok"

    complete, sent = _model(_call("late"), _call("load"), _call("late"), _say("done"))
    outcome = await run_loop(LoopRequest(model="m", max_turns=5), [], tools, complete, call_tool)

    assert outcome.status == "final" and outcome.refused == ["late"]
    assert called == ["load", "late"]
    assert [[t["function"]["name"] for t in body["tools"]] for body in sent] == [
        ["load"],
        ["load"],
        ["load", "late"],
        ["load", "late"],
    ]
