"""A step says how many of the project's tests it could not run here (ADR 0312 §1, issue #3246).

On a real project the implement, test and review steps all said "43 tests run, 0 failed": the
repository's unit tests. Its 66 PostgreSQL tests were skipped in the sandbox, for want of a database,
and nothing in the evidence said so: the map read "✓ 43 tests pass" and the reviewers approved on that.
The runner now reads what the declared command reports as skipped or deselected, and the step's
evidence carries it as `tests_skipped` and `tests_not_run`, measured like `tests_run`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tranibor_contracts import StageInput
from tranibor_contracts.delivery import Commands
from tranibor_runner.dod import CheckOutcome, DodReport, _parse_test_counts, run_checks


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        # pytest, a database fixture that skips: the issue's case.
        ("==== 43 passed, 66 skipped in 4.20s ====", {"run": 43, "failed": 0, "skipped": 66, "not_run": 66}),
        # pytest, integration tests left out by a marker.
        (
            "== 40 passed, 1 failed, 2 skipped, 5 deselected in 1s ==",
            {"run": 41, "failed": 1, "skipped": 2, "not_run": 7},
        ),
        # unittest.
        ("Ran 12 tests in 0.1s\n\nOK (skipped=3)", {"run": 12, "failed": 0, "skipped": 3, "not_run": 3}),
        # jest: the suites' line is not tests.
        (
            "Test Suites: 1 skipped, 3 passed, 4 total\nTests:       4 skipped, 40 passed, 44 total",
            {"run": 40, "failed": 0, "skipped": 4, "not_run": 4},
        ),
        # go -v.
        (
            "=== RUN   TestA\n--- SKIP: TestA (0.00s)\n--- SKIP: TestB (0.00s)\nok  \tpkg\t0.1s",
            {"skipped": 2, "not_run": 2},
        ),
        # JUnit (Maven, Gradle): the last summary is the total.
        (
            "Tests run: 3, Failures: 0, Errors: 0, Skipped: 1\n"
            "Tests run: 9, Failures: 0, Errors: 0, Skipped: 6",
            {"skipped": 6, "not_run": 6},
        ),
    ],
)
def test_the_tests_not_run_are_read_from_the_common_outputs(output: str, expected: dict[str, int]) -> None:
    counts = _parse_test_counts(output)
    assert {key: counts[key] for key in expected if key in counts} == expected, counts


def test_a_suite_that_ran_whole_says_nothing_more() -> None:
    assert _parse_test_counts("==== 43 passed in 1.00s ====") == {"run": 43, "failed": 0}


def test_two_invocations_count_the_ones_the_second_skipped() -> None:
    """`make test` running the unit tests, then the integration tests that skip without a database."""
    output = "==== 43 passed in 1.00s ====\n...\n==== 66 skipped in 0.30s ===="
    counts = _parse_test_counts(output)
    assert counts["run"] == 43 and counts["not_run"] == 66


def test_the_evidence_says_what_was_not_run_here() -> None:
    report = DodReport(
        checks=[
            CheckOutcome(name="tests", command="make test", ok=True, output="43 passed, 66 skipped in 4s")
        ]
    )
    facts = report.evidence().facts or {}
    assert facts["tests_run"] == 43 and facts["tests_failed"] == 0
    assert facts["tests_skipped"] == 66 and facts["tests_not_run"] == 66
    assert facts["tests_passed"] is True, "a skipped test fails nothing: the map says partial, not failed"


def test_a_whole_run_carries_no_not_run_fact() -> None:
    report = DodReport(
        checks=[CheckOutcome(name="tests", command="make test", ok=True, output="43 passed in 1s")]
    )
    facts = report.evidence().facts or {}
    assert "tests_skipped" not in facts and "tests_not_run" not in facts


async def test_the_runner_measures_what_the_declared_command_skipped(
    stage_input: StageInput, tmp_path: Path
) -> None:
    """Through `run_checks`, as a step runs: the counts are the runner's, measured."""
    assert stage_input.delivery is not None
    stage_input.delivery.commands = Commands(
        test="echo '== 43 passed, 66 skipped, 2 deselected in 4s =='", lint="-", typecheck="-"
    )
    project = stage_input.project.model_copy(update={"fact_commands": {}})
    report = await run_checks(stage_input.model_copy(update={"project": project}), tmp_path, timeout=30)
    facts = report.evidence().facts or {}
    assert (facts["tests_run"], facts["tests_skipped"], facts["tests_not_run"]) == (43, 66, 68)


async def test_the_members_of_a_scope_add_up_what_they_did_not_run(
    stage_input: StageInput, tmp_path: Path
) -> None:
    for folder in ("api", "web"):
        (tmp_path / folder).mkdir()
    assert stage_input.delivery is not None
    stage_input.delivery.commands = Commands(
        test="echo '== 10 passed, 3 skipped in 1s =='", lint="-", typecheck="-"
    )
    project = stage_input.project.model_copy(update={"fact_commands": {}})
    report = await run_checks(
        stage_input.model_copy(update={"project": project}), tmp_path, timeout=30, members=("api", "web")
    )
    facts = report.evidence().facts or {}
    assert (facts["tests_run"], facts["tests_not_run"]) == (20, 6)
