"""Every signature of the release outlasts a Sigstore log that refuses writes for a while.

On 2026-12-11 Rekor v1 answered writes with intermittent HTTP 500s for hours; cosign tries twice, and one
refused file stopped the v0.31.9 release. `tools/sigstore_retry.sh` runs the cosign command again, never
skipping the signature. These tests run the script against a command that fails a given number of times,
and read release.yml: a cosign signature that does not go through the script turns them red.
"""

from __future__ import annotations

import os
import pathlib
import subprocess

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "sigstore_retry.sh"
RELEASE = ROOT / ".github" / "workflows" / "release.yml"
WRAPPED = '"$GITHUB_WORKSPACE/tools/sigstore_retry.sh" cosign '


def _run(
    tmp_path: pathlib.Path, failures: int, attempts: int = 4
) -> tuple[subprocess.CompletedProcess[str], int]:
    """The script around a command that exits 3 `failures` times, then 0; returns how often it ran."""
    counter = tmp_path / "count"
    counter.write_text("0")
    command = tmp_path / "flaky.sh"
    command.write_text(
        "#!/usr/bin/env bash\n"
        f'n=$(( $(cat "{counter}") + 1 )); echo "$n" > "{counter}"\n'
        f'[ "$n" -gt {failures} ] && exit 0 || exit 3\n'
    )
    command.chmod(0o755)
    env = {
        **os.environ,
        "SIGSTORE_ATTEMPTS": str(attempts),
        "SIGSTORE_RETRY_STEP_S": "0",
        "SIGSTORE_RETRY_MAX_S": "0",
    }
    done = subprocess.run([str(SCRIPT), str(command)], capture_output=True, text=True, env=env, check=False)
    return done, int(counter.read_text())


def test_a_refused_write_is_tried_again_until_it_is_logged(tmp_path: pathlib.Path) -> None:
    done, calls = _run(tmp_path, failures=2)
    assert done.returncode == 0
    assert calls == 3, "two refusals, then the write that went through"
    assert "attempt 1 of 4 failed (exit 3)" in done.stderr


def test_a_command_that_succeeds_runs_once(tmp_path: pathlib.Path) -> None:
    done, calls = _run(tmp_path, failures=0)
    assert (done.returncode, calls) == (0, 1)
    assert "attempt" not in done.stderr


def test_the_signature_is_never_skipped_it_fails_with_cosigns_code_after_the_last_attempt(
    tmp_path: pathlib.Path,
) -> None:
    done, calls = _run(tmp_path, failures=10, attempts=4)
    assert (done.returncode, calls) == (3, 4)
    assert "failed 4 times, last exit code 3" in done.stderr


def test_no_command_is_a_usage_error() -> None:
    done = subprocess.run([str(SCRIPT)], capture_output=True, text=True, check=False)
    assert done.returncode == 2 and "usage" in done.stderr


def test_every_cosign_signature_of_the_release_goes_through_the_script() -> None:
    jobs = yaml.safe_load(RELEASE.read_text())["jobs"]
    signing = []
    for name, job in jobs.items():
        for step in job.get("steps", []):
            for line in str(step.get("run", "")).splitlines():
                stripped = line.strip()
                if stripped.startswith(("cosign sign", WRAPPED)) and "verify" not in stripped:
                    signing.append((name, stripped))
    # The API's manifest is signed in a job of its own (ADR 0377), by the steps of the others'.
    assert len(signing) == 9, signing
    unwrapped = [(name, line) for name, line in signing if not line.startswith(WRAPPED)]
    assert unwrapped == [], f"a signature cosign gives up on after two attempts: {unwrapped}"
    assert os.access(SCRIPT, os.X_OK), "the script must be executable on the runner"


def test_every_job_that_signs_checks_the_script_out() -> None:
    """A sparse checkout that leaves the script out fails the signature with exit 127 (v0.31.10's three
    image manifests, run 48777327058)."""
    jobs = yaml.safe_load(RELEASE.read_text())["jobs"]
    for name, job in jobs.items():
        steps = job.get("steps", [])
        if not any(WRAPPED in str(step.get("run", "")) for step in steps):
            continue
        checkouts = [step for step in steps if "actions/checkout" in str(step.get("uses", ""))]
        assert checkouts, f"{name} signs without checking the repository out"
        sparse = str((checkouts[0].get("with") or {}).get("sparse-checkout", ""))
        if sparse:
            assert "tools/sigstore_retry.sh" in sparse.split(), (
                f"{name}'s sparse checkout leaves the script out"
            )
