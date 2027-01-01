# SPDX-License-Identifier: Apache-2.0
"""What a person reads before approving what agents judged (S101-06, ADR 0331 §5, amended 2027-01-01).

On 2026-12-17 the longest wait of a production work item was its maintainer's pull request approval, 60
minutes of 157. Its card said "Approve the move to Pull request approved?" and nothing of what the agents
had found: the reader opened the triage, the review and the security review one by one. The request of an
approval that follows the opening of a pull request now carries, under `change_brief`, what its work item's
steps already answered: the risk and the size, the verdict of each step that gave one, and the
`## Suggestions` of each review. Read from the work item's artifacts, at the moment the request is made; no
agent is asked for a new output, and a work item whose steps wrote none of them gets no brief.

On 2027-01-01 nine decisions waited for one person, who asked an assistant what to answer. Four were
specifications a reviewer had read and approved: their cards said "Approve the specification" and nothing of
it. So the approval of any work that a step judged carries the brief too, and the brief says what its
judges recommend, with their reason: a recommendation is never shown without one.
"""

from __future__ import annotations

import re
from typing import Any

from tranibor_api.db.models import Run
from tranibor_contracts import HumanActor, Transition, Workflow
from tranibor_contracts.workflow import transition_effect

from ..request_wording import gives_up
from .base import work_item_workflow
from .interpretation import step_values, step_writings

#: The payload key of the brief, beside `summary`.
BRIEF_KEY = "change_brief"
#: The section of a review that holds what it suggests without blocking, as the reviewer agents title it.
SUGGESTIONS = frozenset({"suggestions", "non-blocking", "non-blocking remarks", "non-blocking suggestions"})
#: The longest suggestions text carried for one review: past it, the card points to the review itself.
MAX_SUGGESTIONS = 4000
#: The longest verdict carried: a verdict is a word (`approve`, `changes_requested`), never a document.
MAX_VERDICT = 64
#: The longest reason carried: a run's summary is a sentence or two.
MAX_REASON = 600
#: The verdicts a recommendation is read from. Any other word recommends nothing.
LETS_THROUGH = frozenset({"approve", "approved", "pass", "passed", "ok", "lgtm"})
HOLDS_BACK = frozenset(
    {"changes_requested", "request_changes", "reject", "rejected", "fail", "failed", "blocked"}
)

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
#: A line in bold alone, which a reviewer writes for a title: below every heading.
_BOLD_TITLE = re.compile(r"^\*\*([^*]+)\*\*:?\s*$")
_BOLD_LEVEL = 7
#: A fence opens a line, or a list item's first line.
_FENCE = re.compile(r"^\s*(?:(?:[-*+]|\d+[.)])\s+)?(```|~~~)")


def is_a_verdict(name: str) -> bool:
    return name == "verdict" or name.endswith("_verdict")


def is_a_review(name: str) -> bool:
    return name == "review_markdown" or name.endswith("_review_markdown")


def _title(line: str) -> tuple[int, str] | None:
    """The level and the words of a title: a heading, a line in bold alone, the section's name and a colon."""
    if heading := _HEADING.match(line):
        return len(heading.group(1)), heading.group(2)
    if bold := _BOLD_TITLE.match(line):
        return _BOLD_LEVEL, bold.group(1)
    if line.rstrip().endswith(":") and _names_suggestions(line):
        return _BOLD_LEVEL, line
    return None


def _names_suggestions(title: str) -> bool:
    return title.strip().rstrip(":").casefold() in SUGGESTIONS


def suggestions_of(markdown: str) -> str | None:
    """The body of a review's `Suggestions` section, up to the next title of its level or above; `None`
    when the review has none, or an empty one. A title inside a fenced block is text, not a section."""
    body: list[str] | None = None
    level = 0
    fenced = False
    for line in markdown.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        title = None if fenced else _title(line)
        if body is None:
            if title and _names_suggestions(title[1]):
                body, level = [], title[0]
            continue
        if title and title[0] <= level:
            break
        body.append(line)
    return _cut("\n".join(body or []).strip(), MAX_SUGGESTIONS) or None


def _cut(text: str, longest: int) -> str:
    return text if len(text) <= longest else text[: longest - 1].rstrip() + "…"


def _step(workflow: Workflow, transition_id: str | None) -> Transition | None:
    return next((t for t in workflow.transitions if t.key == transition_id), None) if transition_id else None


def approves_a_pull_request(workflow: Workflow, transition_id: str | None) -> bool:
    """The step leaves a state a pull request was opened into (`does: open_pr`, or a stored workflow's `pr_`
    state): its person approves the change, not another move."""
    step = _step(workflow, transition_id)
    if step is None:
        return False
    return any(t.to == step.from_ and transition_effect(t) == "open_pr" for t in workflow.transitions)


def _judges(step: Transition) -> bool:
    return any(is_a_verdict(name) for name in step.outputs or [])


def judged_for(workflow: Workflow, transition_id: str | None) -> set[str]:
    """The outputs of the steps that judge what this step approves: those that lead to the state it leaves and
    declare a verdict (a specification's reviewers). Empty for a step no person takes, and for the one that
    abandons the work item: "approve" there is no answer to a review."""
    step = _step(workflow, transition_id)
    if step is None or not isinstance(workflow.actor_of(step), HumanActor) or gives_up(workflow, step.to):
        return set()
    return {
        name for t in workflow.transitions if t.to == step.from_ and _judges(t) for name in t.outputs or []
    }


def _decided_before(workflow: Workflow, judge: Transition | None, approval: Transition) -> bool:
    """Whether a person already answered this verdict at an earlier step: a specification's, at its approval,
    weighs nothing on the pull request's."""
    return judge is not None and any(
        t.from_ == judge.to and t.from_ != approval.from_ and isinstance(workflow.actor_of(t), HumanActor)
        for t in workflow.transitions
    )


def recommendation(judgements: list[dict[str, Any]]) -> dict[str, Any] | None:
    """What the judges recommend, with the reason of the one that decides: `send_back` when one holds the work
    back, `approve` when all let it through. `None` without a verdict, with a word that is neither, or without
    a reason: an unexplained pick leaves the person to redo the analysis (#3277)."""
    held = [j for j in judgements if j["value"].casefold() in HOLDS_BACK]
    if not held and not all(j["value"].casefold() in LETS_THROUGH for j in judgements):
        return None
    deciding = (held or judgements)[-1:]
    if not deciding or not deciding[0]["reason"]:
        return None
    one = deciding[0]
    return {
        "decision": "send_back" if held else "approve",
        "by": one["by"],
        "step": one["step"],
        "reason": one["reason"],
    }


async def change_brief(session: Any, item: Any, transition_id: str | None) -> dict[str, Any] | None:
    """The brief of the approval of a pull request, or of work a step judged; `None` for any other step or
    when the steps wrote nothing."""
    workflow = await work_item_workflow(session, item)
    step = _step(workflow, transition_id)
    whole_change = approves_a_pull_request(workflow, transition_id)
    judged = judged_for(workflow, transition_id)
    if step is None or not (whole_change or judged):
        return None
    steps = {t.key: t for t in workflow.transitions}
    levels = await step_values(session, item.id, ["risk", "size"], since=item.recurred_at)
    brief: dict[str, Any] = {}
    for name in ("risk", "size"):
        value = levels.get(name) or getattr(item, name, None)
        if isinstance(value, str) and value:
            brief[name] = value

    def wanted(name: str) -> bool:
        return (is_a_verdict(name) or is_a_review(name)) and (whole_change or name in judged)

    # Two steps that lead to the same state with the same output are two looks at one thing (a second review
    # after a correction): the latest one speaks.
    latest: dict[tuple[str, str | None], tuple[Any, str | None]] = {}
    for row, key in await step_writings(session, item.id, wanted, since=item.recurred_at):
        place = (row.name, steps[key].to if key in steps else key)
        if place not in latest or latest[place][0].version < row.version:
            latest[place] = (row, key)
    verdicts: list[dict[str, Any]] = []
    suggestions: list[dict[str, Any]] = []
    judgements: list[dict[str, Any]] = []
    for row, key in latest.values():
        giver = steps.get(key or "")
        who = {
            "step": key,
            "by": row.agent_slug or (giver.by if giver else None) or row.stage,
            "output": row.name,
        }
        if is_a_verdict(row.name) and isinstance(row.content, str) and 0 < len(row.content) <= MAX_VERDICT:
            verdicts.append({**who, "value": row.content.strip()})
            if not _decided_before(workflow, giver, step):
                judgements.append({**verdicts[-1], "reason": await _reason(session, row.run_id)})
        elif is_a_review(row.name) and isinstance(row.content, str):
            text = suggestions_of(row.content)
            if text is not None:
                suggestions.append({**who, "text": text})
    if advice := recommendation(judgements):
        brief["recommendation"] = advice
    if verdicts:
        brief["verdicts"] = verdicts
    if suggestions:
        brief["suggestions"] = suggestions
    return brief or None


async def _reason(session: Any, run_id: str | None) -> str:
    """Why a judge answered so: the summary of its run."""
    run = await session.get(Run, run_id) if run_id else None
    summary = (run.result or {}).get("summary") if run else None
    return _cut(summary.strip(), MAX_REASON) if isinstance(summary, str) else ""
