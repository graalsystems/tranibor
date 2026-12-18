"""What the runner measures and tells for a review round (S101-04, ADR 0329).

1. Which kinds of file THIS run's commits changed — code, tests, docs — are measured facts, from git, from
   the commit where the run started: an agent's word under those names is overwritten.
2. The head the run left is reported (`end_commit`): the commit its next run diffs from.
3. A step run again finds its previous run, and the commit it judged, at the end of its task.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import PreviousRun, StageInput, StageStatus
from tranibor_contracts.delivery import change_kind, changed_kinds, repository_of
from tranibor_runner.exits import Exit
from tranibor_runner.previous_run import previous_run_markdown
from tranibor_runner.runner import Runner

from .conftest import FakeInternalClient, agent_script, valid_result


async def _run(stage_input: StageInput, settings: Any, script: dict[str, Any]) -> tuple[Any, Any]:
    agent_script(script, stage_input, settings.workspace)
    client = FakeInternalClient(stage_input)
    outcome = await Runner(settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    return outcome, client


def _git_head(repo: Path, branch: str) -> str:
    import subprocess

    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


@pytest.mark.parametrize(
    ("writes", "expected"),
    [
        (["src/orders.py"], {"changed_code": True, "changed_tests": False, "changed_docs": False}),
        (["tests/test_orders.py"], {"changed_code": False, "changed_tests": True, "changed_docs": False}),
        (["src/orders/README.md"], {"changed_code": False, "changed_tests": False, "changed_docs": True}),
    ],
)
async def test_the_kinds_of_file_a_run_changed_are_measured(
    stage_input: StageInput, runner_settings: Any, writes: list[str], expected: dict[str, bool]
) -> None:
    # The agent claims the opposite of what it did: the runner's measure wins.
    claimed = valid_result(evidence={"facts": {name: not value for name, value in expected.items()}})
    outcome, _ = await _run(
        stage_input,
        runner_settings,
        {"turns": [{"writes": [{"path": path, "content": "x = 1\n"} for path in writes], "result": claimed}]},
    )
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert outcome.result is not None and outcome.result.status is StageStatus.DONE
    facts = outcome.result.evidence.facts or {}
    assert {name: facts[name] for name in expected} == expected
    assert {f"facts.{name}" for name in expected} <= set(outcome.result.evidence.measured or [])


async def test_a_run_that_changed_nothing_measures_no_kind_and_reports_the_head_it_judged(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path
) -> None:
    outcome, _ = await _run(stage_input, runner_settings, {"turns": [{"result": valid_result("looks good")}]})
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert outcome.result is not None
    facts = outcome.result.evidence.facts or {}
    assert (facts["changed_code"], facts["changed_tests"], facts["changed_docs"]) == (False, False, False)
    reports = outcome.result.artifacts.reports
    assert reports["end_commit"] == reports["start_commit"], "nothing committed: it judged where it started"


async def test_the_head_reported_is_the_one_the_run_pushed(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path
) -> None:
    outcome, _ = await _run(
        stage_input,
        runner_settings,
        {"turns": [{"writes": [{"path": "src/orders.py", "content": "x = 2\n"}], "result": valid_result()}]},
    )
    assert outcome.result is not None
    reports = outcome.result.artifacts.reports
    assert reports["end_commit"] != reports["start_commit"]
    branch = repository_of(stage_input)
    assert branch is not None
    assert reports["end_commit"] == _git_head(toy_repo, branch.work_branch)


async def test_a_step_run_again_reads_its_previous_run_in_its_task(
    stage_input: StageInput, runner_settings: Any
) -> None:
    stage_input.previous_run = PreviousRun(
        run_id="run-review-1",
        attempt=1,
        transition="t-review",
        ended_at="2026-12-17T10:00:00+00:00",
        outputs={"verdict": "request_changes", "review_markdown": "1. Name the null case.\n2. Test it."},
    )
    assert stage_input.delivery is not None
    stage_input.delivery.previous_run_head = "c0ffee01"
    outcome, _ = await _run(stage_input, runner_settings, {"turns": [{"result": valid_result("approved")}]})
    assert outcome.exit_code is Exit.OK, outcome.detail
    task = (Path(runner_settings.workspace) / ".tranibor" / "task.md").read_text(encoding="utf-8")
    assert "## Your previous run on this work item" in task
    assert "`git diff c0ffee01..HEAD`" in task
    assert "- `verdict`: request_changes" in task
    assert "1. Name the null case.\n2. Test it." in task


def test_a_first_run_is_told_nothing_of_a_previous_one(stage_input: StageInput) -> None:
    assert previous_run_markdown(stage_input) == ""
    dumped = stage_input.model_dump(mode="json", by_alias=True)
    assert "previous_run" not in dumped and "previous_run_head" not in dumped["delivery"], (
        "a first run's stage input is written as before: a runner older than ADR 0329 still reads it"
    )


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("src/billing/orders.py", "code"),
        ("src/security.py", "code"),
        ("requirements.txt", "code"),
        ("pyproject.toml", "code"),
        (".github/workflows/ci.yml", "code"),
        ("tests/test_orders.py", "tests"),
        ("apps/api/tests/conftest.py", "tests"),
        ("web/src/cart.test.tsx", "tests"),
        ("pkg/cart/cart_test.go", "tests"),
        ("src/test/java/CartTest.java", "tests"),
        ("spec/models/cart_spec.rb", "tests"),
        ("docs/usage.md", "docs"),
        ("docs/conf.py", "docs"),
        ("README", "docs"),
        ("CHANGELOG.md", "docs"),
        ("LICENSE.txt", "docs"),
        ("tests/README.md", "docs"),
    ],
)
def test_a_changed_file_s_kind_follows_the_documented_rules(path: str, kind: str) -> None:
    assert change_kind(path) == kind


def test_no_file_changed_is_no_kind() -> None:
    assert changed_kinds([]) == {"changed_code": False, "changed_tests": False, "changed_docs": False}
