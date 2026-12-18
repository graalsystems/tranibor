# SPDX-License-Identifier: Apache-2.0
"""How a request for a person is worded: after the move it decides, never a raw state id (#2401).

Pure functions of the workflow, imported by the interpreter (inside the Temporal sandbox) and by the
local mode, so both write the same sentence. The summary is an activity input: changing it changes
no command of a history."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tranibor_contracts import Question, StageResult, Transition, Workflow


def state_name(wf: Workflow, state: str) -> str:
    """What a person reads for a state: its `display` name; its id in backquotes only if undeclared."""
    found = wf.states.get(state)
    return found.display if found else f"`{state}`"


def approval_summary(wf: Workflow, transition: Transition) -> str:
    """The summary of an approval request, worded after the move Approve makes.

    It used to be "Approval needed to move to `abandoned`": the raw id of the target state, which a
    buyer read as the platform asking to abandon the consultation."""
    return f"Approve the move to {state_name(wf, transition.to)}?"


def gives_up(wf: Workflow, state: str) -> bool:
    """Whether reaching `state` ends the work item without its result: a terminal state whose outcome
    is not `success` (`declined`, `cancelled`), or the state `needs_human` abandons to."""
    found = wf.states.get(state)
    if found is None or not found.terminal:
        return False
    abandon = wf.defaults.needs_human.on_abandon if wf.defaults and wf.defaults.needs_human else None
    return found.outcome.value != "success" or state == abandon


def approval_payload(wf: Workflow, transition: Transition) -> dict[str, object]:
    """The payload of an approval request: its summary, and `gives_up` when Approve abandons the work
    item (#2401), so a screen puts that gesture behind the others instead of first."""
    payload: dict[str, object] = {"summary": approval_summary(wf, transition)}
    if gives_up(wf, transition.to):
        payload["gives_up"] = True
    return payload


#: The `reason` of a request asked after a review that requested changes too often (#3306, ADR 0329 §3).
CHANGES_REQUESTED_SPENT = "changes_requested_spent"


def send_back_payload(
    wf: Workflow, transition: Transition, review: Transition, times: int
) -> dict[str, object]:
    """The payload of the request a work item waits on after `review` asked for changes `times` times and
    escalated (#3306, ADR 0329 §3). It says why the work item waits and what each gesture does: sending
    back goes to the review's retry state with the person's words; approving makes `transition`'s move.

    It used to read "Approve the move to Abandoned?" alone, and sending back left the work item where it
    was: a maintainer who agreed with the review could not say "go and fix it"."""
    retry = review.on_changes_requested
    assert retry is not None, "a review without `on_changes_requested`"
    payload = approval_payload(wf, transition)
    payload.update(
        {
            "summary": (
                f"`{review.key}` asked for changes {times} time{'s' if times != 1 else ''}. Send the work "
                f"item back to {state_name(wf, retry.to)} with what to fix, or approve the move to "
                f"{state_name(wf, transition.to)}."
            ),
            "reason": CHANGES_REQUESTED_SPENT,
            "send_back_to": retry.to,
            "review": review.key,
        }
    )
    return payload


def task_summary(wf: Workflow, transition: Transition) -> str:
    """The summary of a task with no title: the state it leads to, by its `display` name."""
    return f"Task before {state_name(wf, transition.to)}"


def question_payload(result: StageResult) -> dict[str, object]:
    """What a step that ended `needs_human` asks the person.

    One question keeps its options beside it. Several are asked together, numbered, each with its options
    under it: the request carried the first alone, the person answered that one, and the agent resumed
    without the others (FON-346's asked three)."""
    questions = result.questions
    if len(questions) < 2:
        payload: dict[str, object] = {
            "question": questions[0].text if questions else result.summary,
            "options": list(questions[0].options) if questions else [],
        }
        # The option the agent would pick and why, beside the options: a screen marks it and shows the
        # reason, so the person weighs a recommendation instead of redoing the analysis.
        if questions and questions[0].recommended is not None:
            payload["recommended"] = questions[0].recommended
            payload["reason"] = questions[0].reason
        return payload
    asked = [
        "\n".join(
            [
                f"{number}. {question.text}",
                *(f"   - {_option_line(question, option)}" for option in question.options),
                *([f"   Why: {question.reason}"] if question.recommended is not None else []),
            ]
        )
        for number, question in enumerate(questions, 1)
    ]
    return {"question": "\n\n".join(asked), "options": []}


def _option_line(question: Question, option: str) -> str:
    """An option as listed under its question, the recommended one marked."""
    return f"{option} **(recommended)**" if option == question.recommended else option
