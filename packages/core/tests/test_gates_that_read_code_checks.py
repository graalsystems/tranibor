# SPDX-License-Identifier: Apache-2.0
"""ADR 0400: a gate says whether it reads what the repository's commands measured.

The orchestrator asks it of each guarantee of a step: when none does, a step that changed no file leaves
the tests, the lint and the type check out. A gate that reads them and does not say so would be refused
for a fact nobody measured, so the ones that read them are named here.
"""

from __future__ import annotations

from typing import Any

from tranibor_core.gates import (
    GateContext,
    GateOutcome,
    declaration_reads_code_checks,
    forget,
    gate,
    reads_code_checks,
)


def test_evidence_present_reads_them_and_an_output_gate_does_not() -> None:
    assert reads_code_checks("evidence_present")
    for name in ("outputs_present", "outputs_in", "evidence_facts"):
        assert not reads_code_checks(name), name


def test_a_gate_nobody_registered_is_taken_to_read_them() -> None:
    assert reads_code_checks("a_gate_of_a_plugin_not_installed")


def test_a_fact_gate_that_names_one_of_those_facts_reads_them() -> None:
    assert declaration_reads_code_checks("evidence_facts", {"must_be_true": ["tests_passed"]})
    assert declaration_reads_code_checks("evidence_facts", {"keys": ["kept"], "min": {"tests_run": 1}})
    assert not declaration_reads_code_checks("evidence_facts", {"keys": ["profiles_kept"]})
    assert not declaration_reads_code_checks("outputs_in", {"values": {"verdict": ["approve"]}})


def test_a_plugin_s_gate_says_so_when_it_registers_and_is_forgotten_with_it() -> None:
    def rule(ctx: GateContext, params: dict[str, Any]) -> GateOutcome:
        return GateOutcome("reads_the_tests", True)

    gate("reads_the_tests", plugin="code-checks-test", code_checks=True)(rule)
    gate("reads_an_output", plugin="code-checks-test")(rule)
    try:
        assert reads_code_checks("reads_the_tests")
        assert not reads_code_checks("reads_an_output")
    finally:
        forget("code-checks-test")
    gate("reads_the_tests", plugin="code-checks-test")(rule)
    try:
        assert not reads_code_checks("reads_the_tests"), "registered again without the flag"
    finally:
        forget("code-checks-test")
