# SPDX-License-Identifier: Apache-2.0
"""Prompt caching for the platform's own model calls (S4-08, ADR 0189).

The platform calls models through the LiteLLM gateway on `/chat/completions`. A system prompt, an
instruction text and a tool list repeat on every call; unmarked, they are billed at full input price
each time. This module makes the request body cache-friendly in two steps:

1. **A stable prefix** (every provider): the tools sorted by name, the leading `system` messages
   first, volatile data (the question, run ids, timestamps, per-item content) after them. OpenAI and
   the other automatic caches need nothing more than a prefix that does not move.
2. **Breakpoints** (Anthropic family only): `cache_control: {"type": "ephemeral"}` on the last leading
   system block, at the end of the first two tiers of tools (ADR 0283: a tool's `tier` orders the list,
   the most stable first, so a tool that changes sits last and never moves the prefix before it) and,
   for a caller's own turns, on the last message of the history. Anthropic reads the prefix in the order
   tools, system, messages, allows 4 breakpoints at most (this module uses up to 4) and caches a prefix
   only above a per-model minimum (1024 to 4096 tokens: below it the marker is harmless and does nothing). The
   cache lives 5 minutes, refreshed on each read.

LiteLLM (the gateway image, `charts/tranibor/charts/litellm/values.yaml`, v1.108.12; ADR 0189 §5 verified
v1.105.5) accepts `cache_control` on a message content block and on a tool, and strips it for providers
that do not know it; the body still carries it for an Anthropic model only, so a gateway that is not
LiteLLM, or another version, never sees a field it may refuse.

The gateway's answer says what was cached: `usage.cache_read_input_tokens` /
`cache_creation_input_tokens` (Anthropic) or `usage.prompt_tokens_details.cached_tokens` (OpenAI);
`cache_counters` reads them. Persisting them is the ledger's business (S4-07), not this module's.
"""

from __future__ import annotations

import copy
import os
from collections.abc import Iterable, Mapping
from typing import Any, Final

EPHEMERAL: Final = {"type": "ephemeral"}
#: Anthropic refuses a request with more than four breakpoints. This module never goes over it, whatever
#: the caller had already marked (a marker already present is kept and counted).
MAX_BREAKPOINTS: Final = 4
#: Gateway aliases (`platform/standard`) that name an Anthropic upstream, comma separated: an alias
#: says nothing about its provider, so the deployment says it.
ALIASES_ENV: Final = "TRANIBOR_PROMPT_CACHE_MODELS"
_FAMILY_MARKERS: Final = ("anthropic/", "claude", "anthropic.")


def configured_aliases(environ: Mapping[str, str] | None = None) -> frozenset[str]:
    raw = (environ if environ is not None else os.environ).get(ALIASES_ENV, "")
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def anthropic_family(model: object, aliases: Iterable[str] | None = None) -> bool:
    """Whether `model` is an Anthropic-family model: `anthropic/...`, `bedrock/anthropic....`,
    `vertex_ai/claude-...`, a bare `claude-...`, or an alias the deployment lists."""
    if not isinstance(model, str) or not model:
        return False
    listed = set(aliases) if aliases is not None else configured_aliases()
    if model in listed:
        return True
    lowered = model.lower()
    return any(marker in lowered for marker in _FAMILY_MARKERS)


def _tool_name(tool: Any) -> str:
    function = tool.get("function") if isinstance(tool, dict) else None
    return str(function.get("name", "")) if isinstance(function, dict) else ""


def _count_breakpoints(body: Mapping[str, Any]) -> int:
    count = sum(1 for tool in body.get("tools") or [] if isinstance(tool, dict) and "cache_control" in tool)
    for message in body.get("messages") or []:
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            count += sum(1 for block in content if isinstance(block, dict) and "cache_control" in block)
    return count


def _leading_system(messages: list[Any]) -> int:
    """How many `system` messages open the conversation (system messages met later are volatile)."""
    end = 0
    while end < len(messages) and isinstance(messages[end], dict) and messages[end].get("role") == "system":
        end += 1
    return end


def _mark_message(message: dict[str, Any]) -> None:
    content = message.get("content")
    if isinstance(content, str):
        if content:
            message["content"] = [{"type": "text", "text": content, "cache_control": dict(EPHEMERAL)}]
    elif isinstance(content, list) and content and isinstance(content[-1], dict):
        content[-1].setdefault("cache_control", dict(EPHEMERAL))


def _sort_tools(tools: list[Any], tiers: Mapping[str, int] | None) -> list[Any]:
    given = tiers or {}
    return sorted(tools, key=lambda tool: (given.get(_tool_name(tool), 0), _tool_name(tool)))


def _tier_ends(tools: list[Any], tiers: Mapping[str, int] | None) -> list[int]:
    """The index of the last tool of each distinct tier, lowest tier first (the tools are already sorted)."""
    given = tiers or {}
    last: dict[int, int] = {}
    for index, tool in enumerate(tools):
        last[given.get(_tool_name(tool), 0)] = index
    return [last[tier] for tier in sorted(last)]


def _mark_tool(tools: list[Any], index: int) -> None:
    tool = tools[index]
    if isinstance(tool, dict):
        tool.setdefault("cache_control", dict(EPHEMERAL))


def with_prompt_cache(
    body: Mapping[str, Any],
    aliases: Iterable[str] | None = None,
    *,
    tiers: Mapping[str, int] | None = None,
    cache_history: bool = False,
) -> dict[str, Any]:
    """A copy of `body` with a stable prefix and, for an Anthropic model, its breakpoints.

    The caller's body is never changed (the prompt loop extends its `messages` in place). Tools are
    sorted by (tier, name) for every provider: `tiers` maps a tool's name to its tier (0 when absent), the
    most stable first, so a tool that changes from one call to the next (a higher tier) never sits among
    the stable ones. The breakpoints are placed only for an Anthropic-family model and at most
    `MAX_BREAKPOINTS` in all, in this order of preference: the last leading system block, the end of the
    first tier of tools, the last message of the history (`cache_history`: the caller's own turns, never a
    one-shot call), the end of the second tier. The end of the last tier is the tools' last tool, which a
    leading system block already covers (Anthropic reads tools, then system, then messages): it is marked
    only when there is no system block. Idempotent: a second pass adds nothing."""
    prepared: dict[str, Any] = copy.deepcopy(dict(body))
    tools = prepared.get("tools")
    if isinstance(tools, list) and tools:
        prepared["tools"] = _sort_tools(tools, tiers)
    if not anthropic_family(prepared.get("model"), aliases):
        return prepared
    messages = prepared.get("messages")
    leading = _leading_system(messages) if isinstance(messages, list) else 0

    def room() -> bool:
        return _count_breakpoints(prepared) < MAX_BREAKPOINTS

    if isinstance(messages, list) and leading and room():
        _mark_message(messages[leading - 1])
    listed = prepared.get("tools")
    tool_list: list[Any] = listed if isinstance(listed, list) else []
    ends = _tier_ends(tool_list, tiers)
    # The end of the last tool is covered by a leading system block (tools come first): marked without one.
    open_ends = [i for i in ends[:2] if not (leading and i == len(tool_list) - 1)]
    if ends and ends[0] in open_ends and room():
        _mark_tool(tool_list, ends[0])
    if cache_history and isinstance(messages, list) and len(messages) > leading and room():
        _mark_message(messages[-1])
    if len(ends) > 1 and ends[1] in open_ends and room():
        _mark_tool(tool_list, ends[1])
    return prepared


def content_text(content: object) -> str:
    """The text of a message `content`: the string itself, or the text blocks of a list joined by blank
    lines (what `with_prompt_cache` turns a marked message into). Anything else reads as empty."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n\n".join(
            str(block["text"])
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        )
    return ""


def append_to_system(message: Mapping[str, Any], text: str) -> dict[str, Any]:
    """`message` with `text` added after its content, a blank line between. Block-aware: a string content
    is extended as ever; a list of blocks (the body `with_prompt_cache` prepared) gets the text on its
    last text block, which keeps its `cache_control`, so a rule the platform adds to a call's body never
    loses the breakpoint nor turns the blocks into a Python repr. A list with no text block gets one at
    the end. The message given is not changed."""
    content = message.get("content")
    if not isinstance(content, list):
        return {**message, "content": f"{'' if content is None else content}\n\n{text}"}
    blocks = [dict(block) if isinstance(block, dict) else block for block in content]
    for index in range(len(blocks) - 1, -1, -1):
        block = blocks[index]
        if isinstance(block, dict) and isinstance(block.get("text"), str):
            block["text"] = f"{block['text']}\n\n{text}"
            return {**message, "content": blocks}
    return {**message, "content": [*blocks, {"type": "text", "text": text}]}


def cache_counters(usage: Mapping[str, Any] | None) -> dict[str, int]:
    """What the gateway's `usage` says was read from or written to the cache, across the providers'
    spellings (0 when absent). Read-only: the ledger's split of these is S4-07."""
    usage = usage or {}
    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, Mapping) else {}

    def number(value: Any) -> int:
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    return {
        "cache_read_tokens": number(usage.get("cache_read_input_tokens"))
        or number(details.get("cached_tokens")),
        "cache_write_tokens": number(usage.get("cache_creation_input_tokens")),
    }
