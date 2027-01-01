# SPDX-License-Identifier: Apache-2.0
"""What a step's notice says beyond its references (ADR 0246, amendment of 2027-01-01).

What is asked, the work item's title and the time the answer is expected, so that a person knows what
waits without opening the console. What is asked is one sentence of a closed table, completed by words of
the workflow alone: a task's title, the name of the state an approval leads to. An agent's question is
said too, cut and with its secrets masked; its options, a failure's text and a request's reason are never
read here: they stay behind the link."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import HumanRequestKind, Workflow
from tranibor_core.redaction import redact

from ..db.models import HumanRequest, Project, WorkItem
from .definitions import work_item_workflow, workflow_model

TITLE_CHARS: Final = 120
QUESTION_CHARS: Final = 300
#: What a request asks, by its key. Each has its French in `notice_words.ASKS_FR`.
ASKS: Final = {
    "move": "To approve: the move to {state}",
    "task": "To do: {task}",
    "choice": "To choose: what comes next",
    "blocked": "To unblock: a step needs your decision",
    "question": "To answer: an agent's question",
    "scope": "To approve: changes to more files",
    "capability": "To approve: a tool an agent lacks",
}
STILL: Final = "Still waiting · {ask}"
#: The facts under the title, by their key. Each has its French in `notice_words.FACTS_FR`.
FACTS: Final = {"item": "Work item", "due": "Answer before"}
#: What only a step's notice carries, and what goes when its work item is marked.
SAID: Final = ("ask", "about", "question", "facts")

_ADDRESS: Final = re.compile(r"(?:\w+://|www\.)\S+", re.IGNORECASE)
_BY_KIND: Final = {
    HumanRequestKind.QUESTION.value: "question",
    HumanRequestKind.SCOPE_CHANGE.value: "scope",
    HumanRequestKind.CAPABILITY.value: "capability",
}


def plain(text: str, limit: int = TITLE_CHARS) -> str:
    """A text as it may travel: one line, cut, with no link, mention or tag a chat would render. The only
    link of a notice is the platform's own."""
    words = " ".join(_ADDRESS.sub("…", text).split())
    for sign, harmless in (("<", "‹"), (">", "›"), ("](", "] (")):
        words = words.replace(sign, harmless)
    return words if len(words) <= limit else words[: limit - 1].rstrip() + "…"


def question_of(row: HumanRequest) -> str:
    """What an agent asks, or nothing. A step that failed or was refused also puts a `question` in its
    payload, with the error's text, but as an approval: only the request's kind tells them apart."""
    if row.kind != HumanRequestKind.QUESTION.value:
        return ""
    return plain(redact(str((row.payload or {}).get("question") or "")), QUESTION_CHARS)


def ask_of(row: HumanRequest, workflow: Workflow) -> dict[str, Any]:
    """What the request asks: the key of its sentence and the workflow's words that complete it."""
    if row.kind in _BY_KIND:
        return {"key": _BY_KIND[row.kind], "params": {}}
    payload = row.payload or {}
    if len(payload.get("choices") or []) > 1:
        return {"key": "choice", "params": {}}
    if row.kind == HumanRequestKind.TASK.value and payload.get("title"):
        return {"key": "task", "params": {"task": plain(str(payload["title"]))}}
    step = next((each for each in workflow.transitions if each.key == row.transition_id), None)
    state = workflow.states.get(step.to) if step is not None else None
    # An approval also carries a step's failure, whose transition is the step that failed: only the
    # interpreter's own sentence says that approving makes the move. Giving up is a stop, not a move.
    if (
        state is not None
        and not payload.get("gives_up")
        and payload.get("summary") == f"Approve the move to {state.display}?"
    ):
        return {"key": "move", "params": {"state": plain(state.display)}}
    return {"key": "blocked", "params": {}}


def sentence(ask: dict[str, Any], *, reminder: bool) -> str:
    said = ASKS[ask["key"]].format(**ask["params"])
    return STILL.format(ask=said) if reminder else said


async def said_of(
    session: AsyncSession, *, project: Project, item: WorkItem, row: HumanRequest, reminder: bool
) -> dict[str, Any]:
    """The title, the subject and the facts of a step's notice, for a work item that is not marked. A
    confidential project's work items keep their titles and their questions to themselves (ADR 0372)."""
    workflow = workflow_model(await work_item_workflow(session, item))
    ask = {**ask_of(row, workflow), "reminder": reminder}
    facts = {"item": f"{project.slug} · {item.tracker_key}"}
    if row.due_at is not None:
        facts["due"] = day_and_hour(row.due_at)
    return {
        "title": sentence(ask, reminder=reminder),
        "ask": ask,
        "facts": facts,
        **({} if project.confidential else {"about": plain(item.title), "question": question_of(row)}),
    }


def day_and_hour(at: datetime) -> str:
    """SQLite gives a naive UTC instant back."""
    aware = at if at.tzinfo is not None else at.replace(tzinfo=UTC)
    return f"{aware.astimezone(UTC):%Y-%m-%d %H:%M} UTC"
