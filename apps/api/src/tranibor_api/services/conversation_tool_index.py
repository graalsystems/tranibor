# SPDX-License-Identifier: Apache-2.0
"""The connectors' tools of a discussion turn, named in an index and loaded when needed (S63-139, ADR 0296).

Every definition offered is sent with every model call. Past a size (`ask_direct_tool_tokens`) or past the
cap, a turn is instead offered ONE tool, `load_tools`, whose description lists each tool of the connectors
opened to Ask by its name and one sentence. The model names the ones it needs; their full definitions join
the list from its next call on, after every stable tool, so the prompt cache's prefix holds (ADR 0283).

Nothing about rights moves: the index lists exactly what the turn would have been offered, a loaded tool is
called or proposed by the same code under the same name, and a tool that was not loaded is refused by the
loop as one that was not offered. What a discussion loaded stays loaded for its next turns (its journal).
"""

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool
from tranibor_core.tool_schemas import concise

from ..db.models import AgentSessionEvent, AgentSessionRecord, ConnectorOperation

TOOL_NAME = "load_tools"
#: The journal's line for what a discussion loaded; its next turns read it back.
LOADED = "prompt.tools_loaded"
#: After every other tier (ADR 0283: 0 shared, 1 stable for the discussion, 2 volatile).
LOADED_TIER = 3
#: The most tools one call loads: a model that asks for everything has not chosen.
MAX_PER_CALL = 15
#: The longest sentence the index keeps of a description.
LINE_CHARS = 100
_INTRO = (
    "Loads tools of the organisation's connected services. They are listed below by name, with what each "
    "does, and cannot be called until they are loaded. Name every tool you may need for the request in one "
    "call: they join your tools for your next step and stay for this discussion. A tool marked (write) only "
    "proposes: the person confirms. If nothing below fits, say so rather than guess.\n"
)


def definition_tokens(connector: str, operation: ConnectorOperation) -> int:
    """What one definition weighs in a request, estimated as elsewhere (`characters / 4`)."""
    return (
        len(
            json.dumps(
                {
                    "name": f"{connector}__{operation.name}",
                    "description": operation.description or operation.name,
                    "parameters": concise(operation.input_schema) or {"type": "object"},
                }
            )
        )
        // 4
    )


def indexed(tokens: int, count: int, *, limit: int, cap: int) -> bool:
    """Whether the tools are named in an index instead of sent whole: they weigh more than `limit`, or there
    are more of them than the cap, which would leave some out without the model knowing. `limit` 0: never."""
    return limit > 0 and (tokens > limit or count > cap)


def index_line(name: str, description: str | None, *, write: bool = False) -> str:
    """`name: first sentence`, the sentence cut at a word: a server's description is text, never a layout."""
    text = " ".join(inspect.cleandoc(description or "").split())
    sentence = re.split(r"(?<=[.;:])\s", text, maxsplit=1)[0]
    if len(sentence) > LINE_CHARS:
        sentence = f"{sentence[:LINE_CHARS].rsplit(' ', 1)[0]}…"
    return f"{name}{' (write)' if write else ''}{f': {sentence}' if sentence else ''}"


@dataclass
class ToolIndex:
    """The tools of a turn that are named and not sent: their definitions, their lines, what is loaded.
    `lines` is by connector, under the name a discussion knows it by (`announced_name`, ADR 0292)."""

    tools: dict[str, LoopTool]
    lines: dict[str, list[str]]
    loaded: set[str] = field(default_factory=set)

    def loader(self) -> LoopTool:
        """`load_tools`, in the same bytes from one turn to the next while the connectors do not change."""
        return LoopTool(
            TOOL_NAME,
            _INTRO
            + "\n".join(
                f"[{service}]\n" + "\n".join(sorted(self.lines[service])) for service in sorted(self.lines)
            ),
            {
                "type": "object",
                "properties": {
                    "names": {
                        "type": "array",
                        "items": {"type": "string"},
                        "minItems": 1,
                        "maxItems": MAX_PER_CALL,
                        "description": "Exact names from the list.",
                    }
                },
                "required": ["names"],
                "additionalProperties": False,
            },
            tier=1,
        )

    def in_force(self) -> list[LoopTool]:
        """The definitions already loaded."""
        return [replace(self.tools[name], tier=LOADED_TIER) for name in sorted(self.loaded)]

    def load(self, arguments: dict[str, Any]) -> tuple[str, list[LoopTool]]:
        """What the model is answered, and the definitions that join its tools."""
        asked = arguments.get("names")
        if not isinstance(asked, list) or not asked or not all(isinstance(n, str) for n in asked):
            return "`names` must be a list of names from the list in this tool's description", []
        names = list(dict.fromkeys(asked))
        if len(names) > MAX_PER_CALL:
            return f"at most {MAX_PER_CALL} tools a call: name the ones this request needs", []
        unknown = [n[:100] for n in names if n not in self.tools]
        added = [n for n in names if n in self.tools and n not in self.loaded]
        self.loaded.update(added)
        ready = [n for n in names if n in self.tools]
        said = [f"Loaded, call them now: {', '.join(ready)}."] if ready else []
        if unknown:
            said.append(f"No such tool: {', '.join(unknown)}. Use the exact names of the list.")
        return " ".join(said), [replace(self.tools[n], tier=LOADED_TIER) for n in added]


async def loaded_before(session: AsyncSession, record: AgentSessionRecord, known: Iterable[str]) -> set[str]:
    """What the discussion loaded in its turns so far, among the tools it may still use."""
    rows: Sequence[dict[str, Any]] = (
        (
            await session.execute(
                select(AgentSessionEvent.payload).where(
                    AgentSessionEvent.session_id == record.id, AgentSessionEvent.type == LOADED
                )
            )
        )
        .scalars()
        .all()
    )
    return {str(name) for payload in rows for name in payload.get("tools") or []} & set(known)
