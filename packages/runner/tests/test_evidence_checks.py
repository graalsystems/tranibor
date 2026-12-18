"""What a step checked (S98-02, ADR 0316): `evidence.checks`, written by an agent or a job for what it
verified, and by the runner for the repository's commands, only when the work item's code changed.

A work item's journey map showed "✓ 39 tests pass" under a triager, a spec writer and a planner that
changed nothing (#3242): the count was the base branch's tests, measured after every step.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from tranibor_contracts import Evidence, EvidenceCheck, StageInput
from tranibor_runner.dod import merge_evidence, with_code_checks
from tranibor_runner.exits import Exit
from tranibor_runner.job import JobRun, job_result
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import _task_markdown

from .conftest import FakeInternalClient, agent_script, valid_result

MEASURED_TESTS = [
    "facts.diff_files",
    "facts.lint",
    "facts.tests_failed",
    "facts.tests_passed",
    "facts.tests_run",
]


def _measured(diff_files: int, **facts: Any) -> Evidence:
    values = {
        "diff_files": diff_files,
        "tests_run": 37,
        "tests_failed": 0,
        "tests_passed": True,
        "lint": "ok",
    }
    return Evidence(facts={**values, **facts}, measured=MEASURED_TESTS)


def test_a_step_that_changed_code_shows_the_tests_it_passed() -> None:
    evidence = with_code_checks(_measured(3))
    tests = evidence.check("tests")
    assert tests is not None
    assert (tests.outcome, tests.passed, tests.total) == ("passed", 37, 37)
    assert evidence.check("lint") is not None
    assert evidence.is_measured("tests_run"), "the facts stay measured, for the guarantees"
    assert {"checks.tests", "checks.lint"} <= set(evidence.measured or [])


def test_a_step_that_changed_nothing_shows_no_test_it_did_not_run() -> None:
    """#3242: the base branch's tests are not the triager's. The facts stay: green tests on an unchanged
    tree are the "already fixed" proof."""
    evidence = with_code_checks(_measured(0))
    assert evidence.checks is None
    assert evidence.value("tests_run") == 37


def test_red_tests_say_how_many_failed() -> None:
    tests = with_code_checks(_measured(2, tests_failed=4, tests_passed=False)).check("tests")
    assert tests is not None
    assert (tests.outcome, tests.passed, tests.total) == ("failed", 33, 37)


def test_a_diff_an_agent_declared_measures_nothing() -> None:
    declared = Evidence(facts={"diff_files": 5, "tests_run": 12, "tests_passed": True})
    assert with_code_checks(declared).checks is None


def test_the_runner_s_check_replaces_the_agent_s_and_keeps_its_others() -> None:
    agent = Evidence(
        checks=[
            EvidenceCheck(name="tests", label="Tests", outcome="passed", passed=99, total=99),
            EvidenceCheck(
                name="cve", label="Critical vulnerabilities", outcome="passed", detail="0 critical"
            ),
        ]
    )
    merged = merge_evidence(
        agent, Evidence(checks=[EvidenceCheck(name="tests", label="Tests", outcome="failed")])
    )
    assert [(c.name, c.outcome) for c in merged.checks or []] == [("cve", "passed"), ("tests", "failed")]
    assert merged.measured == ["checks.tests"], "the agent's own check stays declared"


def test_a_check_is_refused_when_it_counts_more_passes_than_checks() -> None:
    with pytest.raises(ValidationError, match="exceeds total"):
        EvidenceCheck(name="rows", label="Rows in range", outcome="passed", passed=5, total=3)
    with pytest.raises(ValidationError, match="unique"):
        Evidence(
            checks=[
                {"name": "a", "label": "A", "outcome": "info"},
                {"name": "a", "label": "B", "outcome": "info"},
            ]
        )
    with pytest.raises(ValidationError):
        EvidenceCheck(name="Tests!", label="x", outcome="passed")


def _job(stage_input: StageInput, workspace: Path, written: dict[str, Any]) -> tuple[Any, Evidence]:
    (workspace / ".tranibor").mkdir(exist_ok=True)
    (workspace / ".tranibor" / "job.json").write_text(json.dumps(written), encoding="utf-8")
    return job_result(stage_input, workspace, JobRun(0, 0.1, "", ""))


def test_a_job_reports_what_it_checked(stage_input: StageInput, tmp_path: Path) -> None:
    """A data-quality job: its checks come back with its evidence, which the runner records as measured."""
    check = {"name": "null_rate", "label": "Null rate", "outcome": "warning", "detail": "2.1 % on `amount`"}
    result, evidence = _job(stage_input, tmp_path, {"summary": "checked", "checks": [check]})
    assert result.status == "done", result.summary
    assert evidence.checks is not None and evidence.checks[0].detail == "2.1 % on `amount`"


def test_a_job_s_malformed_check_fails_its_step(stage_input: StageInput, tmp_path: Path) -> None:
    result, _ = _job(stage_input, tmp_path, {"summary": "checked", "checks": [{"name": "x"}]})
    assert (result.status, result.reason) == ("failed", "job_result_invalid")
    assert "checks" in result.summary


def test_the_task_tells_the_agent_how_to_report_what_it_checked(stage_input: StageInput) -> None:
    task = _task_markdown(stage_input)
    assert "## What you checked" in task
    assert "`evidence.checks`" in task


async def test_an_agent_s_checks_reach_the_result_beside_the_runner_s(
    stage_input: StageInput, runner_settings: Any
) -> None:
    """End to end: a security agent changes code and reports its scan; the runner adds the tests."""
    scan = {"name": "sast", "label": "Static analysis", "outcome": "passed", "passed": 0, "total": 0}
    agent_script(
        {
            "turns": [
                {
                    "writes": [{"path": "src/orders/discount.py", "content": "RATE = 0.1\n"}],
                    "result": valid_result("fixed", evidence={"tests_passed": True, "checks": [scan]}),
                }
            ]
        },
        stage_input,
        runner_settings.workspace,
    )
    client = FakeInternalClient(stage_input)
    outcome = await Runner(runner_settings, client).execute(stage_input, client)  # type: ignore[arg-type]

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert outcome.result is not None
    evidence = outcome.result.evidence
    assert [c.name for c in evidence.checks or []] == ["sast", "tests", "lint", "typecheck"]
    assert evidence.check("sast") is not None and "checks.sast" not in (evidence.measured or [])
    assert evidence.check("tests") is not None and "checks.tests" in (evidence.measured or [])


def test_tests_the_command_could_not_run_make_the_tests_check_a_warning() -> None:
    """ADR 0312 §1 meets ADR 0316 §2: tests found and not run here leave the step partial, not ✓."""
    evidence = Evidence(
        facts={"diff_files": 2, "tests_run": 30, "tests_failed": 0, "tests_passed": True, "tests_not_run": 4},
        measured=["facts.diff_files", "facts.tests_run", "facts.tests_failed", "facts.tests_passed",
                  "facts.tests_not_run"],
    )  # fmt: skip
    check = with_code_checks(evidence).check("tests")
    assert check is not None
    assert (check.outcome, check.passed, check.total, check.detail) == ("warning", 30, 30, "4 not run here")
