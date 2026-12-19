# SPDX-License-Identifier: Apache-2.0
"""The guarantees a step is told, and the ones that refused its last run (#3252).

A docs writer reported "nothing to document" twice and was refused twice by `docs_updated`, which never
takes the writer's word: the rule was in the gate, not in the agent's task, and a retry gave the agent the
same context. A step's task now lists its gates with their rule (the gate's own `summary` and `detail`,
the sentences the process view reads), and a retry carries the `detail` of each verdict that refused the
previous run. Neither changes a command of a workflow history: both are read by `prepare_stage`.
"""

from __future__ import annotations

from typing import Any

import structlog
from sqlalchemy import select
from tranibor_api.db.models import RunEvent
from tranibor_contracts import GateFailure, GateRule, Workflow
from tranibor_core.gates import gate_detail_of, gate_summary_of
from tranibor_core.run_journal import GATE_OUTCOME

from .base import work_item_workflow
from .plan import StagePlan

logger = structlog.get_logger(__name__)

#: The most `detail` characters of one refusal handed to the next attempt.
DETAIL_MAX_CHARS = 1_000


def gate_rules_of(workflow: Workflow, transition_id: str) -> list[GateRule]:
    """The gates declared on a transition that say what they check, in declaration order, once each (a
    gate declared twice is told once, with its first declaration's parameters). A gate that says nothing
    of itself (no registered summary) is left out: a name alone teaches the agent nothing."""
    rules: list[GateRule] = []
    seen: set[str] = set()
    for transition in workflow.transitions:
        if transition.id != transition_id:
            continue
        for gate in transition.gates:
            summary = gate_summary_of(gate.name, gate.params)
            if gate.name in seen or not summary:
                continue
            seen.add(gate.name)
            rules.append(
                GateRule(name=gate.name, summary=summary, detail=gate_detail_of(gate.name, gate.params))
            )
    return rules


async def gate_rules(session: Any, item: Any, plan: StagePlan) -> list[GateRule]:
    """The gates the step is told. A workflow that cannot be read costs the step nothing: it is told none."""
    try:
        workflow = await work_item_workflow(session, item)
    except Exception:
        logger.exception("gates not told: the workflow could not be read", work_item=item.tracker_key)
        return []
    return gate_rules_of(workflow, plan.transition_id)


async def gate_failures_of(session: Any, run_id: str) -> list[GateFailure]:
    """The guarantees whose last verdict on the run was a refusal, with the verdict's detail.

    The journal holds each evaluation of a gate (`gate.outcome`): a guarantee judged again once a pending
    one resolved is read at its last line. A pending verdict is no refusal."""
    rows = await session.execute(
        select(RunEvent.payload)
        .where(RunEvent.run_id == run_id, RunEvent.type == GATE_OUTCOME)
        .order_by(RunEvent.seq)
    )
    last: dict[str, dict[str, Any]] = {}
    for payload in rows.scalars():
        if isinstance(payload, dict) and payload.get("name"):
            last[str(payload["name"])] = payload
    return [
        GateFailure(
            name=name,
            detail=str(payload.get("detail") or "")[:DETAIL_MAX_CHARS],
            annotations=[str(a) for a in (payload.get("annotations") or [])][:20],
        )
        for name, payload in last.items()
        if not payload.get("passed") and not payload.get("pending")
    ]


__all__ = ["gate_failures_of", "gate_rules", "gate_rules_of"]
