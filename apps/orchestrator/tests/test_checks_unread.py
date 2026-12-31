# SPDX-License-Identifier: Apache-2.0
"""ADR 0400: the orchestrator says whether a guarantee of the step reads the repository's commands.

Not proved here: the stage input a real `prepare_stage` builds (one line, typed), nor the runner's side
(`packages/runner/tests/test_unread_checks.py`).
"""

from __future__ import annotations

from tranibor_core.dsl.parser import parse_workflow
from tranibor_orchestrator.activities.stage_gates import checks_unread_of

WORKFLOW = """\
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: unread-checks, version: 1 }
initial: inbox
actors:
  triager: { type: agent, role: triage, model: "profile:cheap" }
  tester: { type: agent, role: verify, model: "profile:standard" }
  reviewer: { type: agent, role: review, model: "profile:standard" }
  auditor: { type: agent, role: audit, model: "profile:standard" }
states:
  inbox: { display: To do }
  triaged: { display: Triaged }
  tested: { display: Tested }
  reviewed: { display: Reviewed }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-triage, from: inbox, to: triaged, by: triager, outputs: [size] }
  - { id: t-test, from: triaged, to: tested, by: tester, gates: [evidence_present] }
  - id: t-review
    from: tested
    to: reviewed
    by: reviewer
    outputs: [verdict]
    gates: [{ name: outputs_in, params: { values: { verdict: [approve] } } }]
  - id: t-audit
    from: reviewed
    to: done
    by: auditor
    gates: [{ name: evidence_facts, params: { keys: [tests_passed], must_be_true: [tests_passed] } }]
"""


def test_only_a_step_none_of_whose_guarantees_reads_them_is_told_so() -> None:
    workflow, _ = parse_workflow(WORKFLOW)
    assert checks_unread_of(workflow, "t-triage"), "no guarantee at all"
    assert checks_unread_of(workflow, "t-review"), "its guarantee reads an output"
    assert not checks_unread_of(workflow, "t-test"), "`evidence_present` reads the tests"
    assert not checks_unread_of(workflow, "t-audit"), "its fact gate names `tests_passed`"
    assert not checks_unread_of(workflow, "t-unknown"), "a transition that is not found keeps them"
