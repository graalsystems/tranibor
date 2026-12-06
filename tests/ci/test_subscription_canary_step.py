"""The `python` job's canary step fails when the canary test fails (S89-33).

The step pipes pytest into `tee` and then greps the output for a skip. GitHub's default shell is
`bash -e {0}` (no pipefail): pytest's exit code was lost and a red test passed the step. The step now
runs under `shell: bash` (`-eo pipefail`). Here the step's script runs for real, the way GitHub starts
the shell it names, with a stand-in `uv` that prints what pytest would.
"""

from __future__ import annotations

import pathlib
import stat
import subprocess
from typing import Any

import pytest
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
STEP_NAME = "the subscription canary (S89-33)"


def _step() -> dict[str, Any]:
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    (step,) = [s for s in jobs["python"]["steps"] if s.get("name") == STEP_NAME]
    return dict(step)


def _run(tmp_path: pathlib.Path, output: str, code: int) -> int:
    step = _step()
    # GitHub starts `bash` as `bash --noprofile --norc -eo pipefail {0}`, and no `shell:` as `bash -e {0}`.
    flags = ["-eo", "pipefail"] if step.get("shell") == "bash" else ["-e"]
    fake = tmp_path / "bin"
    fake.mkdir()
    uv = fake / "uv"
    uv.write_text(f"#!/bin/sh\ncat <<'END'\n{output}\nEND\nexit {code}\n", encoding="utf-8")
    uv.chmod(uv.stat().st_mode | stat.S_IEXEC)
    script = tmp_path / "step.sh"
    script.write_text(str(step["run"]), encoding="utf-8")
    env = {"PATH": f"{fake}:/usr/bin:/bin"}
    done = subprocess.run(
        ["/bin/bash", "--noprofile", "--norc", *flags, str(script)],
        check=False,
        cwd=tmp_path,
        env=env,
        capture_output=True,
    )
    return done.returncode


def test_the_step_runs_under_a_shell_that_keeps_the_exit_code_of_a_pipe() -> None:
    assert _step().get("shell") == "bash"


@pytest.mark.parametrize(
    ("output", "code"),
    [("1 failed, 7 passed in 3s", 1), ("7 passed, 1 skipped in 3s", 0), ("no tests ran", 5)],
    ids=["a red test", "a skip", "nothing ran"],
)
def test_the_step_fails_unless_the_canary_passes_clean(
    tmp_path: pathlib.Path, output: str, code: int
) -> None:
    assert _run(tmp_path, output, code) != 0


def test_the_step_passes_when_every_canary_test_passes(tmp_path: pathlib.Path) -> None:
    assert _run(tmp_path, "7 passed in 3s", 0) == 0


TURN_STEP = "the subscription canary of a conversation turn (S89-40)"


def test_the_conversation_canary_is_a_step_that_fails_on_a_skip_and_runs_on_postgresql_too() -> None:
    """S89-40: `tests/subscription` is named by path in the `python` job, under the shell that keeps a red
    pytest's exit code, and no skip passes; the `python-postgres` job plays it under RLS beside the API's."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"]
    (step,) = [s for s in jobs["python"]["steps"] if s.get("name") == TURN_STEP]
    assert step.get("shell") == "bash"
    assert "pytest tests/subscription" in step["run"] and "grep -qi skipped" in step["run"]
    postgres = [s for s in jobs["python-postgres"]["steps"] if "tests/subscription" in str(s.get("run", ""))]
    assert len(postgres) == 1 and postgres[0]["env"]["TRANIBOR_TEST_SUITE_ON_POSTGRES"] == "1"
