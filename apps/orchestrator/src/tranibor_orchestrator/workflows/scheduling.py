# SPDX-License-Identifier: Apache-2.0
"""Schedule an activity **on its own queue** (docs/plan/02 §2.1).

`workflow.execute_activity` without `task_queue` schedules on the *workflow's* queue. Every
workflow runs on `orchestrator`, so every activity ran there too, whatever queue `queues` gave it.
This wrapper reads the table and sets the `task_queue` the call leaves out: a caller that names
one keeps the last word.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from temporalio import workflow

with workflow.unsafe.imports_passed_through():
    from ..queues import WAITS_ON, queue_of

#: Sentinel: `execute_activity` tells "no argument" from "the argument `None`", and an activity
#: without a parameter exists (`list_fixtures`).
_ABSENT = object()


def execute_on_its_queue(activity: Any, arg: Any = _ABSENT, **options: Any) -> Any:
    """Like `workflow.execute_activity`, but on the activity's declared queue.

    Returns what Temporal returns, an awaitable, so it is used with `await`, exactly like the
    call it replaces.
    """
    if "task_queue" not in options:
        queue = queue_of(activity)
        if queue is not None:
            options["task_queue"] = queue
    if arg is _ABSENT:
        return workflow.execute_activity(activity, **options)
    return workflow.execute_activity(activity, arg, **options)


def where_it_waits(started: Mapping[str, Any]) -> dict[str, Any]:
    """The queue `await_run` is scheduled on: the one the run's start answered (ADR 0371), its declared one
    when the start says nothing.

    Read from an activity's recorded answer, so no marker is asked: a history whose start said nothing
    schedules as it did, and Temporal compares an activity's type and id at a replay, not its queue. A worker
    of the release before replays a history of this one, which a marker would have refused it."""
    queue = started.get(WAITS_ON)
    return {"task_queue": str(queue)} if queue else {}


def start_on_its_queue(activity: Any, arg: Any = _ABSENT, **options: Any) -> Any:
    """Like `workflow.start_activity`, on the activity's declared queue.

    Returns the activity's handle, which can be awaited, polled (`done()`) or cancelled: what a
    workflow needs to stop waiting for an activity in favour of a signal.
    """
    if "task_queue" not in options:
        queue = queue_of(activity)
        if queue is not None:
            options["task_queue"] = queue
    if arg is _ABSENT:
        return workflow.start_activity(activity, **options)
    return workflow.start_activity(activity, arg, **options)
