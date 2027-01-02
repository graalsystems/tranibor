# SPDX-License-Identifier: Apache-2.0
"""A step that resolves a refused merge starts with the base branch merged in (ADR 0315).

The work branch and `main` both changed `src/orders.py`; `main` also changed `src/billing.py`, which the
work item may not touch. The runner merges `main` into the work branch before the agent starts and records
the merge, conflict markers included, so that the run's scope is the resolution alone: `main`'s change to
`src/billing.py` is pushed with the merge and charged to nobody. Real git, a local bare origin.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageStatus
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner

from .conftest import FakeInternalClient, agent_script, git, valid_result

pytestmark = pytest.mark.asyncio

WORK = "tranibor/1-total"
RESOLVED = "def total(lines):\n    return sum(lines) - credits(lines)\n"


def _diverge(origin: Path, tmp_path: Path) -> None:
    """The work branch changes `total`; then `main` changes it too, and `src/billing.py`."""
    clone = tmp_path / "diverge"
    git("clone", str(origin), str(clone), cwd=tmp_path)
    git("config", "user.email", "dev@test", cwd=clone)
    git("config", "user.name", "dev", cwd=clone)
    git("checkout", "-b", WORK, cwd=clone)
    (clone / "src" / "orders.py").write_text(
        "def total(lines):\n    return sum(lines) - 1\n", encoding="utf-8"
    )
    git("commit", "-am", "work: credits", cwd=clone)
    git("push", "origin", WORK, cwd=clone)
    git("checkout", "main", cwd=clone)
    (clone / "src" / "orders.py").write_text(
        "def total(lines):\n    return round(sum(lines), 2)\n", encoding="utf-8"
    )
    (clone / "src" / "billing.py").write_text("RATE = 0.21\n", encoding="utf-8")
    git("commit", "-am", "main: rounding and rate", cwd=clone)
    git("push", "origin", "main", cwd=clone)


def _git_out(origin: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "--git-dir", str(origin), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def _on_the_branch(stage_input: StageInput) -> StageInput:
    assert stage_input.delivery is not None and stage_input.delivery.repo is not None
    stage_input.delivery.repo.work_branch = WORK
    return stage_input


def _resolving(stage_input: StageInput) -> StageInput:
    stage_input.transition.inputs = ["merge_conflict"]
    return _on_the_branch(stage_input)


async def _run(stage_input: StageInput, settings: Any, script: dict[str, Any]) -> tuple[Any, Any]:
    agent_script(script, stage_input, settings.workspace)
    client = FakeInternalClient(stage_input)
    outcome = await Runner(settings, client).execute(stage_input, client)  # type: ignore[arg-type]
    return outcome, client


async def test_the_base_branch_is_merged_and_only_the_resolution_is_the_run_s(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path, tmp_path: Path
) -> None:
    _diverge(toy_repo, tmp_path)
    main = _git_out(toy_repo, "rev-parse", "refs/heads/main")
    outcome, client = await _run(
        _resolving(stage_input),
        runner_settings,
        {"turns": [{"writes": [{"path": "src/orders.py", "content": RESOLVED}], "result": valid_result()}]},
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert outcome.result is not None and outcome.result.status is StageStatus.DONE
    [merged] = [e["payload"] for e in client.events if e["type"] == "run.base_merged"]
    assert merged["merged"] is True and merged["conflicts"] == ["src/orders.py"]
    task = (Path(runner_settings.workspace) / ".tranibor" / "task.md").read_text(encoding="utf-8")
    assert "## Conflicts to resolve" in task and "- `src/orders.py`" in task

    head = f"refs/heads/{WORK}"
    assert _git_out(toy_repo, "merge-base", "--is-ancestor", main, head) == "", "main is in the branch"
    assert _git_out(toy_repo, "show", f"{head}:src/orders.py") + "\n" == RESOLVED
    assert _git_out(toy_repo, "show", f"{head}:src/billing.py") == "RATE = 0.21", "main's change came in"
    assert not [e for e in client.events if e["type"] == "scope.reverted"], "main's files are nobody's"
    start = outcome.result.artifacts.reports["start_commit"]
    assert len(_git_out(toy_repo, "rev-list", "--parents", "-n", "1", start).split()) == 3, (
        "the run starts at the merge commit"
    )
    for commit in (start, head):
        carried = _git_out(toy_repo, "ls-tree", "-r", "--name-only", commit).splitlines()
        assert not [path for path in carried if path.startswith(".tranibor/")], "the runner's files stay out"


async def test_a_file_one_side_deleted_is_recorded_as_a_conflict_too(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path, tmp_path: Path
) -> None:
    """A conflict without markers: `main` removed the file the work item changed. The merge is recorded and
    the step decides what becomes of the file."""
    _diverge(toy_repo, tmp_path)
    clone = tmp_path / "diverge"
    git("rm", "-q", "src/orders.py", cwd=clone)
    git("commit", "-m", "main: orders is gone", cwd=clone)
    git("push", "origin", "main", cwd=clone)
    outcome, client = await _run(
        _resolving(stage_input),
        runner_settings,
        {"turns": [{"writes": [{"path": "src/orders.py", "content": RESOLVED}], "result": valid_result()}]},
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    [merged] = [e["payload"] for e in client.events if e["type"] == "run.base_merged"]
    assert merged["merged"] is True and merged["conflicts"] == ["src/orders.py"]
    assert _git_out(toy_repo, "show", f"refs/heads/{WORK}:src/orders.py") + "\n" == RESOLVED


async def test_a_conflict_marker_left_is_a_red_check_handed_back_to_the_agent(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path, tmp_path: Path
) -> None:
    _diverge(toy_repo, tmp_path)
    outcome, client = await _run(
        _resolving(stage_input),
        runner_settings,
        {
            "turns": [
                {"result": valid_result("left as it is")},
                {"writes": [{"path": "src/orders.py", "content": RESOLVED}], "result": valid_result()},
            ]
        },
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    retries = [e["payload"] for e in client.events if e["type"] == "dod.retry"]
    assert retries and "conflicts" in retries[0]["failures"]
    assert "<<<<<<<" not in _git_out(toy_repo, "show", f"refs/heads/{WORK}:src/orders.py")


async def test_a_step_that_reads_no_conflict_merges_nothing(
    stage_input: StageInput, runner_settings: Any, toy_repo: Path, tmp_path: Path
) -> None:
    _diverge(toy_repo, tmp_path)
    main = _git_out(toy_repo, "rev-parse", "refs/heads/main")
    outcome, client = await _run(
        _on_the_branch(stage_input), runner_settings, {"turns": [{"result": valid_result()}]}
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert not [e for e in client.events if e["type"] == "run.base_merged"]
    done = subprocess.run(
        ["git", "--git-dir", str(toy_repo), "merge-base", "--is-ancestor", main, f"refs/heads/{WORK}"],
        capture_output=True,
        check=False,
    )
    assert done.returncode == 1, "main was not merged into the branch"
