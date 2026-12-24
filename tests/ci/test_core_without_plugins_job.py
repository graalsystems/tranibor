"""The core's suite runs with the first-party plugins' extensions uninstalled (ADR 0181, round D).

Two jobs carry the proof: `core-without-plugins` in `ci.yml` runs the boundary and the core's test files the
push changed on every Python PR, and the nightly job of the same name runs the core's whole suite, less the
files that still need a plugin (`tests/core_alone/need_the_plugins.txt`). Both build the environment
without the two extensions and set `TRANIBOR_TEST_CORE_ALONE=1`, which turns on `tests/core_alone`: a job
that installed them by mistake fails there instead of proving nothing.
"""

from __future__ import annotations

import json
import os
import pathlib
import shlex
import subprocess
import sys
from typing import Any

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
LEFT_OUT = ("tranibor-software-delivery", "tranibor-investment-research")


def _job(workflow: str) -> dict[str, Any]:
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))["jobs"]
    return dict(jobs["core-without-plugins"])


def _runs(job: dict[str, Any]) -> list[str]:
    return [str(step["run"]) for step in job["steps"] if "run" in step]


@pytest.mark.parametrize("workflow", ["ci.yml", "nightly.yml"])
def test_the_job_builds_the_environment_without_the_plugins_extensions(workflow: str) -> None:
    job = _job(workflow)
    [sync] = [run for run in _runs(job) if run.startswith("uv sync")]
    for distribution in LEFT_OUT:
        assert f"--no-install-package {distribution}" in sync, (workflow, distribution)
    assert job["env"]["TRANIBOR_TEST_CORE_ALONE"] == "1"
    tests = [run for run in _runs(job) if "pytest" in run]
    # `--no-sync`: a plain `uv run` would sync the workspace back, extensions included.
    assert tests and all("uv run --no-sync pytest" in run for run in tests), workflow


def test_the_pr_job_runs_the_core_alone_checks_and_the_seams() -> None:
    [tests] = [run for run in _runs(_job("ci.yml")) if "pytest" in run]
    for path in ("tests/core_alone", "tests/architecture", "tests/replay", "test_worker_seam.py"):
        assert path in tests, path


def test_the_pr_job_runs_the_core_s_test_files_the_push_changed() -> None:
    """The nightly job was red from 2026-12-12 to 2026-12-21 on tests that needed the `software-delivery`
    plugin, each merged green: the PR job ran the boundary alone. It now runs the core's test files the push
    added or changed too, less those the core's suite does not collect and those the list names."""
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    assert jobs["changes"]["outputs"]["core-tests"] == "${{ steps.core-tests.outputs.core_files }}"
    [listing] = [step for step in jobs["changes"]["steps"] if step.get("id") == "core-tests"]
    assert listing["with"]["list-files"] == "json"
    for pattern in ("packages/**", "apps/api/tests/**", "apps/orchestrator/tests/**", "tests/**"):
        assert f"added|modified: '{pattern}/test_*.py'" in listing["with"]["filters"], pattern
    [step] = [step for step in _job("ci.yml")["steps"] if "pytest" in str(step.get("run", ""))]
    assert step["env"]["CHANGED"] == (
        "${{ needs.changes.outputs.full != 'true' && needs.changes.outputs.core-tests || '[]' }}"
    )
    assert step["run"].rstrip().endswith('"${changed[@]}"')

    selection = step["run"].split("<<'EOF'\n", 1)[1].split("\nEOF\n", 1)[0]
    changed = [
        "apps/api/tests/test_run_git_token.py",
        "apps/api/tests/test_a_file_the_push_deleted.py",
        "tests/e2e/test_m1_one_ticket.py",
        "apps/web/tests/test_not_python.py",
    ]
    picked = subprocess.run(
        [sys.executable, "-c", selection],
        cwd=ROOT,
        env={**os.environ, "CHANGED": json.dumps(changed)},
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert picked == ["apps/api/tests/test_run_git_token.py"]


def test_a_full_run_takes_the_boundary_alone() -> None:
    """A full run lists every test file as changed: the job ran the core's whole suite on a light runner and
    hit its 20 minutes at 7 % (runs 51030320382 and 51056761227, 2026-12-22). The whole suite without the
    plugins is the nightly's (120 minutes, a GitHub runner); a full run passes no changed file here."""
    [step] = [step for step in _job("ci.yml")["steps"] if "pytest" in str(step.get("run", ""))]
    changed = step["env"]["CHANGED"]
    assert "needs.changes.outputs.full != 'true'" in changed and changed.endswith("|| '[]' }}")
    assert _job("ci.yml")["timeout-minutes"] == 20


def test_an_empty_list_leaves_pytest_the_boundary_and_never_no_path(tmp_path: pathlib.Path) -> None:
    """`pytest` given no path runs the whole suite. The step's own script runs here, under the shell GitHub
    gives it, with the empty list a full run passes and a `uv` that records what `pytest` was asked."""
    [step] = [step for step in _job("ci.yml")["steps"] if "pytest" in str(step.get("run", ""))]
    asked = tmp_path / "pytest.args"
    uv = tmp_path / "uv"
    uv.write_text(
        "#!/usr/bin/env bash\n"
        f'if [ "$3" = python ]; then shift 3; exec {shlex.quote(sys.executable)} "$@"; fi\n'
        f"printf '%s\\n' \"${{@:4}}\" > {shlex.quote(str(asked))}\n",
        encoding="utf-8",
    )
    uv.chmod(0o755)

    ran = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        cwd=ROOT,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}", "CHANGED": "[]"},
        capture_output=True,
        text=True,
        check=True,
    )

    assert "the core's test files this push changed: 0" in ran.stdout
    arguments = asked.read_text(encoding="utf-8").splitlines()
    assert arguments == [
        *("-n", "4", "-q", "-m", "not slow"),
        "tests/core_alone",
        "tests/architecture",
        "tests/replay",
        "packages/adapters/tests",
        "apps/orchestrator/tests/test_worker_seam.py",
        "apps/api/tests/test_extension_routes.py",
        "apps/api/tests/test_contract_conformance.py",
    ]


def test_the_pr_job_is_part_of_the_gate() -> None:
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    assert "core-without-plugins" in jobs["ci-ok"]["needs"]


def test_the_nightly_job_runs_the_whole_core_suite_less_the_listed_files() -> None:
    job = _job("nightly.yml")
    [tests] = [run for run in _runs(job) if "pytest" in run]
    assert "tests/core_alone/need_the_plugins.txt" in tests
    assert "packages apps tests" in tests and "plugins" not in tests.replace("need_the_plugins", "")
    nightly = yaml.safe_load((ROOT / ".github" / "workflows" / "nightly.yml").read_text(encoding="utf-8"))
    assert "core-without-plugins" in nightly["jobs"]["alerte"]["needs"]


def test_the_nightly_job_names_a_test_that_hangs(request: pytest.FixtureRequest) -> None:
    """#2801: the job hung at 95 % until its 120-minute timeout, and `-q` named no test. A limit per test
    (`tranibor_testkit.hang_watch`, registered by the root conftest for every suite) names it and ends its
    worker; `--durations` keeps in the log the measured times the limit is chosen from."""
    job = _job("nightly.yml")
    assert 0 < float(job["env"]["TRANIBOR_TEST_TIMEOUT_S"]) < job["timeout-minutes"] * 60
    [tests] = [run for run in _runs(job) if "pytest" in run]
    assert "--durations=" in tests
    assert request.config.pluginmanager.has_plugin("tranibor_testkit.hang_watch")
