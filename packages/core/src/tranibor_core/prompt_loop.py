# SPDX-License-Identifier: Apache-2.0
"""A prompt agent's tool loop (ADR 0080): the model, the tools it was offered, and nothing else.

The loop owns no transport. The caller hands it `complete` (one chat-completions call, request body in,
response body out) and `call_tool` (one offered tool, arguments in, text out), so a workflow step and a
session run the same loop, and a test scripts both. Every model call is a turn; past `max_turns` the
loop stops on its own. A tool the model names that it was not offered is never called: the refusal goes
back to the model as the tool's answer, and to `on_event`.

An answer cut at the output limit (`finish_reason: length`) never has its tool calls run: a cut call
keeps only the keys completed before the cut and can still be valid JSON, so running it would hand a
tool half an answer. Each call is answered with the cut instead (tranibor#2807). A request that sets no
output limit asks for `DEFAULT_MAX_OUTPUT_TOKENS`, so the limit never depends on a gateway adapter's own
default (4096 through LiteLLM's Anthropic adapter).

An answer cut at the limit with neither a tool call nor text said nothing: what the model wrote was a
tool's input the gateway never sent (Anthropic sends a tool's input by whole key-value pairs, so a long
value cut in the middle never leaves). It is not an answer: the model is told it was cut, as a cut call is.
After `MAX_CUTS_IN_A_ROW` cut answers in a row the loop stops (`output_cut`): the model was told and was cut
again, and each cut answer costs the whole output limit. Found in production on 2026-12-21: three cut
answers of 16 000 tokens each, two minutes apiece, then a turn that ended with no answer and no reason.

Each call's `prompt_tokens` is kept (`LoopOutcome.prompt_tokens`), and `on_call` hears every call with
the request it sent and the usage it got back: what a caller measures the context with (ADR 0141 §3).
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from .prompt_cache import anthropic_family, with_prompt_cache

Complete = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
CallTool = Callable[[str, dict[str, Any]], Awaitable[str]]
OnEvent = Callable[[str, dict[str, Any]], Awaitable[None]]
#: Told of every model call: the request body sent, and the `usage` the answer carried (`{}` if none).
OnCall = Callable[[dict[str, Any], dict[str, Any]], Awaitable[None]]
#: Asked when the model ends its turn with text: a message that sends it back to work, or `None`.
OnFinal = Callable[[str], Awaitable[str | None]]

#: What the journal keeps of a tool's arguments and answer.
_EXCERPT = 500

#: The output limit a request that sets none asks for (tranibor#2807): every current Claude and GPT
#: model serves at least this much, and a step that needs more sets `max_output_tokens` itself.
DEFAULT_MAX_OUTPUT_TOKENS = 16_000
#: Answers cut at the output limit in a row after which the loop stops with `output_cut`.
MAX_CUTS_IN_A_ROW = 2


@dataclass(frozen=True)
class LoopTool:
    """A tool offered to the model, in the chat-completions `function` shape."""

    name: str
    description: str
    parameters: dict[str, Any]
    #: How stable the tool is from one call to the next, 0 the most (ADR 0283): the list is sorted by
    #: (tier, name) and the prompt cache's breakpoints sit at the end of the first tiers, so a tool that
    #: changes goes in a higher tier and never invalidates the prefix before it.
    tier: int = 0

    def spec(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


@dataclass
class LoopOutcome:
    """How the loop ended: `final` (the model answered), `stopped` (`stop_when` said so), `max_turns` (the
    loop stopped the model), or `output_cut` (`MAX_CUTS_IN_A_ROW` answers in a row were cut at the output
    limit)."""

    status: Literal["final", "stopped", "max_turns", "output_cut"]
    text: str = ""
    turns: int = 0
    tool_calls: int = 0
    #: Answers cut at the output limit, and the limit they were cut at (`None` when none was cut).
    cuts: int = 0
    cut_at: int | None = None
    refused: list[str] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    #: Each call's `prompt_tokens`, in order (`None` for a call whose answer did not say).
    prompt_tokens: list[int | None] = field(default_factory=list)


@dataclass(frozen=True)
class LoopRequest:
    """What every model call of the loop asks for."""

    model: str
    max_turns: int
    max_output_tokens: int | None = None
    tool_choice: Literal["auto", "required", "none"] = "auto"
    response_format: Literal["text", "json_object"] = "text"
    #: Marks the last message of the history as a cache breakpoint: for a caller whose next call sends the
    #: same history again (a conversation's turns). Off for a one-shot call, which would pay a cache write
    #: for nothing.
    cache_history: bool = False
    #: The real model behind `model` when that is a gateway's alias, as the gateway declares it: says whether
    #: the prompt takes Anthropic's cache marks where the deployment's list of aliases is not at hand (a
    #: run's pod).
    provider_model: str | None = None

    def body(self, messages: list[dict[str, Any]], tools: list[LoopTool]) -> dict[str, Any]:
        body: dict[str, Any] = {"model": self.model, "messages": messages}
        if tools and self.tool_choice != "none":
            body["tools"] = [tool.spec() for tool in tools]
            body["tool_choice"] = self.tool_choice
        body["max_tokens"] = self.max_output_tokens or DEFAULT_MAX_OUTPUT_TOKENS
        if self.response_format == "json_object":
            body["response_format"] = {"type": "json_object"}
        return with_prompt_cache(
            body,
            {self.model} if anthropic_family(self.provider_model) else None,
            tiers={tool.name: tool.tier for tool in tools},
            cache_history=self.cache_history,
        )


async def run_loop(  # noqa: PLR0913 - the loop and its four hooks
    request: LoopRequest,
    messages: list[dict[str, Any]],
    tools: list[LoopTool],
    complete: Complete,
    call_tool: CallTool,
    *,
    on_event: OnEvent | None = None,
    on_final: OnFinal | None = None,
    stop_when: Callable[[], bool] | None = None,
    on_call: OnCall | None = None,
) -> LoopOutcome:
    """Runs the model on `messages` (extended in place) until it answers, `stop_when` holds, or it has
    used `request.max_turns` model calls. `tools` is read again before each call: `call_tool` may extend it in
    place, and what it adds is offered from the next call on (ADR 0296)."""
    outcome = LoopOutcome(status="max_turns")
    cut_in_a_row = 0

    async def emit(type_: str, payload: dict[str, Any]) -> None:
        if on_event is not None:
            await on_event(type_, payload)

    while outcome.turns < request.max_turns:
        offered = {tool.name for tool in tools}
        body = request.body(messages, tools)
        answer = await complete(body)
        outcome.turns += 1
        usage = _counted(outcome, answer)
        if on_call is not None:
            await on_call(body, usage)
        message = _message(answer)
        calls = [call for call in message.get("tool_calls") or [] if isinstance(call, dict)]
        content = message.get("content")
        text = content if isinstance(content, str) else ""
        await emit("prompt.turn", {"turn": outcome.turns, "tool_calls": len(calls), "text": text[:_EXCERPT]})
        cut = _finish_reason(answer) == "length" and (bool(calls) or not text)
        cut_in_a_row = cut_in_a_row + 1 if cut else 0
        if cut:
            outcome.cuts, outcome.cut_at = outcome.cuts + 1, body["max_tokens"]
            await emit(
                "prompt.output_cut",
                {"turn": outcome.turns, "tool_calls": len(calls), "limit": body["max_tokens"]},
            )
        if cut and not calls:
            # Nothing came back to keep: no assistant message, only what the model is told.
            if cut_in_a_row >= MAX_CUTS_IN_A_ROW:
                outcome.status = "output_cut"
                return outcome
            messages.append({"role": "user", "content": _cut_silent(body["max_tokens"])})
            continue
        messages.append(
            {"role": "assistant", "content": text or None, **({"tool_calls": calls} if calls else {})}
        )
        if not calls:
            follow_up = await on_final(text) if on_final is not None else None
            if follow_up is None:
                outcome.status, outcome.text = "final", text
                return outcome
            messages.append({"role": "user", "content": follow_up})
            continue
        if cut:
            messages.extend(_cut(call, body["max_tokens"]) for call in calls)
            if cut_in_a_row >= MAX_CUTS_IN_A_ROW:
                outcome.status = "output_cut"
                return outcome
            continue
        for call in calls:
            messages.append(await _answer(call, offered, call_tool, outcome, emit))
        if stop_when is not None and stop_when():
            outcome.status = "stopped"
            return outcome
    return outcome


def _counted(outcome: LoopOutcome, answer: dict[str, Any]) -> dict[str, Any]:
    """The call's `usage`, added to the outcome's: each integer summed, and its `prompt_tokens` kept."""
    usage = answer.get("usage")
    usage = usage if isinstance(usage, dict) else {}
    for key, value in usage.items():
        if isinstance(value, int):
            outcome.usage[key] = outcome.usage.get(key, 0) + value
    # OpenAI's (and LiteLLM's normalised) cache read sits one level down: kept flat as `cached_tokens`.
    details = usage.get("prompt_tokens_details")
    if isinstance(details, dict) and isinstance(details.get("cached_tokens"), int):
        outcome.usage["cached_tokens"] = outcome.usage.get("cached_tokens", 0) + details["cached_tokens"]
    reported = usage.get("prompt_tokens")
    outcome.prompt_tokens.append(reported if isinstance(reported, int) else None)
    return usage


async def _answer(
    call: dict[str, Any],
    offered: set[str],
    call_tool: CallTool,
    outcome: LoopOutcome,
    emit: OnEvent,
) -> dict[str, Any]:
    """The tool message that answers one call: the tool's text, or why it was not called."""
    function = call.get("function") or {}
    name = str(function.get("name") or "")
    call_id = str(call.get("id") or "")
    if name not in offered:
        outcome.refused.append(name)
        await emit("prompt.tool_refused", {"tool": name[:200], "reason": "not offered"})
        return _tool_message(call_id, f"no tool named `{name}` is offered to you: use only the tools listed")
    try:
        arguments = json.loads(function.get("arguments") or "{}")
    except json.JSONDecodeError as exc:
        return _tool_message(call_id, f"the arguments are not valid JSON ({exc.msg}): call the tool again")
    if not isinstance(arguments, dict):
        return _tool_message(call_id, "the arguments must be a JSON object: call the tool again")
    outcome.tool_calls += 1
    text = await call_tool(name, arguments)
    await emit(
        "prompt.tool_call",
        {"tool": name, "arguments": json.dumps(arguments)[:_EXCERPT], "answer": text[:_EXCERPT]},
    )
    return _tool_message(call_id, text)


def _cut(call: dict[str, Any], limit: object) -> dict[str, Any]:
    """The answer to a call the output limit cut: not run, and why, so the model can shorten it."""
    name = str((call.get("function") or {}).get("name") or "")
    return _tool_message(
        str(call.get("id") or ""),
        f"`{name[:200]}` was NOT called: your answer was cut at the output limit ({limit} tokens), so its "
        "arguments are incomplete. Call it again with a shorter answer, or write the long part first "
        "with `write_output` if it is offered to you.",
    )


def _cut_silent(limit: object) -> str:
    """What the model is told when its answer was cut before anything of it came back."""
    return (
        f"Your previous answer was cut at the output limit ({limit} tokens) before any of it arrived: "
        "nothing was called and nothing was said. A tool's arguments were probably too long. Make the "
        "call again with much shorter arguments (split the work into several smaller calls), or answer "
        "in text."
    )


def _tool_message(call_id: str, text: str) -> dict[str, Any]:
    return {"role": "tool", "tool_call_id": call_id, "content": text}


def _choice(answer: dict[str, Any]) -> dict[str, Any]:
    choices = answer.get("choices") or []
    return choices[0] if choices and isinstance(choices[0], dict) else {}


def _message(answer: dict[str, Any]) -> dict[str, Any]:
    message = _choice(answer).get("message")
    return message if isinstance(message, dict) else {}


def _finish_reason(answer: dict[str, Any]) -> str | None:
    reason = _choice(answer).get("finish_reason")
    return reason if isinstance(reason, str) else None
