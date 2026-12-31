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
from tranibor_contracts import GateRule, Workflow
from tranibor_core.gates import declaration_reads_code_checks, gate_detail_of, gate_summary_of

from .base import work_item_workflow
from .plan import StagePlan

logger = structlog.get_logger(__name__)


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


def checks_unread_of(workflow: Workflow, transition_id: str) -> bool:
    """Whether no guarantee of the step reads what the repository's commands measure (ADR 0400): the
    step's transition is found and none of its gates reads the tests, the lint or the type check
    (`evidence_present`, `already_fixed_proven`, a fact gate that names one). The runner then leaves the
    commands out for a step that changed no file. A transition that is not found reads them."""
    found = [transition for transition in workflow.transitions if transition.id == transition_id]
    return bool(found) and not any(
        declaration_reads_code_checks(gate.name, gate.params)
        for transition in found
        for gate in transition.gates
    )


async def checks_unread(session: Any, item: Any, plan: StagePlan) -> bool:
    """`checks_unread_of` the step's transition. A workflow that cannot be read keeps the commands."""
    try:
        workflow = await work_item_workflow(session, item)
    except Exception:
        logger.exception("checks kept: the workflow could not be read", work_item=item.tracker_key)
        return False
    return checks_unread_of(workflow, plan.transition_id)


__all__ = ["checks_unread", "checks_unread_of", "gate_rules", "gate_rules_of"]
