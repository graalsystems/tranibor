# SPDX-License-Identifier: Apache-2.0
"""What of an ended run's journal can go without changing what a reader reads (ADR 0358). Pure.

Three reductions, each on `session/update` lines:

- consecutive text fragments of one message (or thought) become one line, at the first fragment's place;
- a tool call keeps its opening line, and one line with the final state of its updates, at the place of the
  update that ended it (so its start, its end and its duration read as before);
- the repeated list of available commands keeps its last one.

A line that separates two messages is never removed: without it a reader would join them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

CHUNKS = frozenset({"agent_message_chunk", "agent_thought_chunk", "user_message_chunk"})
TOOL_KINDS = frozenset({"tool_call", "tool_call_update"})
FINISHED = frozenset({"completed", "failed"})
COMMANDS = "available_commands_update"


@dataclass(frozen=True)
class Line:
    id: str
    type: str
    payload: dict[str, Any]


@dataclass
class Plan:
    #: Lines whose payload changes, by id.
    rewrites: dict[str, dict[str, Any]] = field(default_factory=dict)
    deletes: list[str] = field(default_factory=list)


def _update(line: Line) -> dict[str, Any]:
    if line.type != "session/update":
        return {}
    payload = line.payload or {}
    inner = payload.get("update", payload)
    return inner if isinstance(inner, dict) else {}


def _with_update(line: Line, changed: dict[str, Any]) -> dict[str, Any]:
    return {**line.payload, "update": changed} if "update" in (line.payload or {}) else changed


def _chunk(line: Line) -> tuple[Any, str] | None:
    """A text fragment: what must be equal for two to be one message, and its text."""
    update = _update(line)
    content = update.get("content")
    if update.get("sessionUpdate") not in CHUNKS or not isinstance(content, dict):
        return None
    text = content.get("text")
    if content.get("type") != "text" or not isinstance(text, str):
        return None
    same = _with_update(line, {**update, "content": {**content, "text": ""}})
    return same, text


def _merged(into: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """`new` over `into`: an update carries only what changes; a list it carries replaces the list."""
    out = dict(into)
    for key, value in new.items():
        if value is None:
            continue
        old = out.get(key)
        out[key] = _merged(old, value) if isinstance(old, dict) and isinstance(value, dict) else value
    return out


def plan(lines: Sequence[Line]) -> Plan:
    """What to rewrite and delete among a run's lines, given in the order of `seq`. Applying it twice changes
    nothing the second time."""
    out = Plan()
    chunks = [_chunk(line) for line in lines]
    dropped: set[int] = set()
    joined: set[int] = set()  # fragments whose text went into the first one

    start = 0
    while start < len(lines):
        first = chunks[start]
        end = start + 1
        if first is not None:
            texts = [first[1]]
            while end < len(lines) and (nxt := chunks[end]) is not None and nxt[0] == first[0]:
                texts.append(nxt[1])
                end += 1
            if len(texts) > 1:
                update = _update(lines[start])
                whole = {**update, "content": {**update["content"], "text": "".join(texts)}}
                out.rewrites[lines[start].id] = _with_update(lines[start], whole)
                joined.update(range(start + 1, end))
        start = end

    calls: dict[str, list[int]] = {}
    commands: list[int] = []
    for index, line in enumerate(lines):
        update = _update(line)
        kind = update.get("sessionUpdate")
        if kind in TOOL_KINDS and isinstance(update.get("toolCallId"), str):
            calls.setdefault(update["toolCallId"], []).append(index)
        elif kind == COMMANDS:
            commands.append(index)
    dropped.update(commands[:-1])
    for indexes in calls.values():
        updates = indexes[1:]
        if len(updates) < 2:
            continue
        final = next((i for i in updates if _update(lines[i]).get("status") in FINISHED), updates[-1])
        state: dict[str, Any] = {}
        for i in updates:
            state = _merged(state, _update(lines[i]))
        out.rewrites[lines[final].id] = _with_update(lines[final], state)
        dropped.update(i for i in updates if i != final)

    # Between two text lines, one of the lines being dropped stays: the boundary between two messages.
    previous_is_text = False
    block: list[int] = []
    for index in range(len(lines) + 1):
        if index in joined:
            continue
        if index in dropped:
            block.append(index)
            continue
        is_text = index < len(lines) and chunks[index] is not None
        if block and previous_is_text and is_text:
            dropped.discard(block[0])
        block = []
        previous_is_text = is_text
    out.deletes.extend(lines[i].id for i in sorted(joined | dropped))
    return out
