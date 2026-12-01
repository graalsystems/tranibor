# SPDX-License-Identifier: Apache-2.0
"""How a request for a person is worded: after the move it decides, never a raw state id (#2401).

Pure functions of the workflow, imported by the interpreter (inside the Temporal sandbox) and by the
local mode, so both write the same sentence. The summary is an activity input: changing it changes
no command of a history."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from tranibor_contracts import Transition, Workflow


def state_name(wf: Workflow, state: str) -> str:
    """What a person reads for a state: its `display` name; its id in backquotes only if undeclared."""
    found = wf.states.get(state)
    return found.display if found else f"`{state}`"


def approval_summary(wf: Workflow, transition: Transition) -> str:
    """The summary of an approval request, worded after the move Approve makes.

    It used to be "Approval needed to move to `abandoned`": the raw id of the target state, which a
    buyer read as the platform asking to abandon the consultation."""
    return f"Approve the move to {state_name(wf, transition.to)}?"


def task_summary(wf: Workflow, transition: Transition) -> str:
    """The summary of a task with no title: the state it leads to, by its `display` name."""
    return f"Task before {state_name(wf, transition.to)}"
