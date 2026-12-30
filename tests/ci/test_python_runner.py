# SPDX-License-Identifier: Apache-2.0
"""Where the two long Python jobs run: our own runner when one is named, GitHub's for anybody else's code."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
LONG = ("python", "python-postgres")
#: The short jobs that need neither a Docker daemon nor root: on our light runners when one is named.
SHORT = ("contracts", "core-without-plugins", "charts", "vscode")
#: The first and the last job, which no output of `changes` can place: the same choice, written in place.
ENDS = ("changes", "ci-ok")


def _jobs() -> dict[str, Any]:
    return dict(yaml.safe_load(WORKFLOW.read_text("utf-8"))["jobs"])


def _step() -> dict[str, Any]:
    return next(s for s in _jobs()["changes"]["steps"] if s.get("id") == "python-runner")


@pytest.mark.parametrize(
    ("trusted", "ours", "light", "label", "workers", "short"),
    [
        ("true", "ours-heavy", "ours-light", "ours-heavy", "10", "ours-light"),
        ("true", "", "", "ubuntu-latest", "4", "ubuntu-latest"),
        ("true", "ours-heavy", "", "ours-heavy", "10", "ubuntu-latest"),
        ("false", "ours-heavy", "ours-light", "ubuntu-latest", "4", "ubuntu-latest"),
    ],
)
def test_the_step_names_the_runner(
    tmp_path: Path, trusted: str, ours: str, light: str, label: str, workers: str, short: str
) -> None:
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", _step()["run"]],
        env={
            "PATH": os.environ["PATH"],
            "TRUSTED": trusted,
            "OURS": ours,
            "LIGHT": light,
            "GITHUB_OUTPUT": str(output),
        },
        check=True,
    )
    assert output.read_text("utf-8").split() == [f"label={label}", f"workers={workers}", f"light={short}"]


def test_a_forks_pull_request_and_a_dependency_bump_are_not_trusted() -> None:
    trusted = _step()["env"]["TRUSTED"]
    assert "github.event.pull_request.head.repo.full_name == github.repository" in trusted
    assert "github.event.pull_request.user.login != 'dependabot[bot]'" in trusted


def test_only_the_two_long_jobs_may_leave_github_and_only_through_that_choice() -> None:
    choice = "${{ needs.changes.outputs.python-runner }}"
    chosen = {name for name, job in _jobs().items() if "python-runner" in str(job.get("runs-on"))}
    assert chosen == set(LONG)
    for name in LONG:
        job = _jobs()[name]
        assert job["runs-on"] == choice
        assert "== 'ubuntu-latest' && 'pgvector/pgvector:" in job["services"]["postgres"]["image"]


def test_the_tests_that_need_a_docker_daemon_run_at_github_without_a_skip() -> None:
    """Our runner has none: they skip in `python` there."""
    job = _jobs()["conformance-backends"]
    assert job["runs-on"] == "ubuntu-latest"
    run = next(str(s["run"]) for s in job["steps"] if "Docker daemon" in str(s.get("name")))
    for path in (
        "packages/outpost/tests/test_runhost_docker.py",
        "tests/deploy/test_personal_edge_networks.py",
    ):
        assert path in run and (WORKFLOW.parents[2] / path).is_file()
    assert "! grep -qi skipped" in run


def test_the_short_jobs_leave_github_only_through_the_light_choice() -> None:
    chosen = {name for name, job in _jobs().items() if "light-runner" in str(job.get("runs-on"))}
    assert chosen == set(SHORT)
    for name in SHORT:
        job = _jobs()[name]
        assert job["runs-on"] == "${{ needs.changes.outputs.light-runner }}"
        assert "services" not in job and "container" not in job


def test_the_first_and_last_jobs_run_on_ours_only_for_trusted_code() -> None:
    """`changes` decides for the others and has no output yet: its own `runs-on` holds the same rule."""
    for name in ENDS:
        runs_on = str(_jobs()[name]["runs-on"])
        assert runs_on.startswith("${{ vars.LIGHT_RUNNER != '' && ")
        assert "github.event.pull_request.head.repo.full_name == github.repository" in runs_on
        assert "github.event.pull_request.user.login != 'dependabot[bot]'" in runs_on
        assert runs_on.endswith("&& vars.LIGHT_RUNNER || 'ubuntu-latest' }}")


def test_a_release_branch_and_the_scheduled_run_stay_at_github_whatever_the_variables_say() -> None:
    """A tag waits for the first (ADR 0375), and the second tells main's health: neither queues behind the
    day's work on our own machine."""
    away = "!startsWith(github.ref, 'refs/heads/release/') && github.event_name != 'schedule' && "
    env = _step()["env"]
    assert env["OURS"] == "${{ " + away + "vars.PYTHON_RUNNER || '' }}"
    assert env["LIGHT"] == "${{ " + away + "vars.LIGHT_RUNNER || '' }}"
    for name in ENDS:
        assert away in str(_jobs()[name]["runs-on"])


def test_a_push_to_main_leaves_the_long_suites_to_the_full_run() -> None:
    """About two hours of a runner for each merge, after the pull request already ran them: main's runs filled
    the queue. A pull request and the full run play them; what a push skips, the schedule must still start."""
    workflow = yaml.safe_load(WORKFLOW.read_text("utf-8"))
    for name in LONG:
        condition = str(workflow["jobs"][name]["if"])
        guard, _, paths = condition.partition(" && ")
        assert guard == "github.event_name != 'push'", name
        assert paths.startswith("(") and paths.endswith(")"), f"{name}: the guard must hold for every path"
        assert "needs.changes.outputs.python == 'true'" in paths, name
        assert "needs.changes.outputs.full == 'true'" in paths, name
    # YAML reads the key `on` as true.
    assert workflow[True]["schedule"], "without the schedule nothing plays the long suites on main"
    assert '"schedule"' in str(workflow["jobs"]["changes"]["outputs"]["full"])
