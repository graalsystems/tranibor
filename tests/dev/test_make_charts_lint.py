"""`make charts-lint` without helm refuses in its own words, before any `helm` runs (#1054).

The target's guard was `command -v helm || { echo ...; exit 0; }` on a recipe line of its own. Make runs
each recipe line in its own shell, so `exit 0` ended only that line: make went on to `helm lint`, which
failed with 127 (`helm: command not found`) under a message saying the step was skipped. `make ci`
includes the target. Like `charts-test`, it now refuses to run rather than give a verdict: a non-zero
exit with an install hint, and no `helm` command attempted.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_charts_lint_refuses_without_helm_instead_of_running_it(tmp_path: pathlib.Path) -> None:
    make = shutil.which("make")
    if make is None:
        pytest.skip("make is not installed")
    # An empty PATH: `helm` cannot be found, whatever this machine holds. Make and its shell are named
    # by their absolute paths, so they still run.
    result = subprocess.run(
        [make, "--no-print-directory", "-C", str(ROOT), "charts-lint"],
        env={"PATH": str(tmp_path), "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0, f"a missing helm is not a green charts-lint:\n{output}"
    assert "helm is missing — install Helm" in output, output
    assert "helm lint" not in output and "command not found" not in output, (
        f"the guard did not stop the recipe: make went on to run helm:\n{output}"
    )
