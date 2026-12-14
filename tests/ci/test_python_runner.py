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


def _jobs() -> dict[str, Any]:
    return dict(yaml.safe_load(WORKFLOW.read_text("utf-8"))["jobs"])


def _step() -> dict[str, Any]:
    return next(s for s in _jobs()["changes"]["steps"] if s.get("id") == "python-runner")


@pytest.mark.parametrize(
    ("trusted", "ours", "label", "workers"),
    [
        ("true", "ours-heavy", "ours-heavy", "10"),
        ("true", "", "ubuntu-latest", "4"),
        ("false", "ours-heavy", "ubuntu-latest", "4"),
    ],
)
def test_the_step_names_the_runner(tmp_path: Path, trusted: str, ours: str, label: str, workers: str) -> None:
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-euo", "pipefail", "-c", _step()["run"]],
        env={"PATH": os.environ["PATH"], "TRUSTED": trusted, "OURS": ours, "GITHUB_OUTPUT": str(output)},
        check=True,
    )
    assert output.read_text("utf-8").split() == [f"label={label}", f"workers={workers}"]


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
