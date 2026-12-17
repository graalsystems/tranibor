# SPDX-License-Identifier: Apache-2.0
"""The CI job that starts the outpost's compose file against a door (OR-1210-outpost-docker, ADR 0280).

`tests/deploy/test_outpost_docker_smoke.py` skips where `TRANIBOR_OUTPOST_DOCKER_E2E` is not `1`, and the
static checks skip `docker compose config` and `systemd-analyze verify` where those are absent: only this job
is sure to run them all, and a skip there is a failure. These checks keep the job from quietly losing what
makes it a proof.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict[str, Any]:
    return dict(yaml.safe_load(CI.read_text(encoding="utf-8")))


def _job() -> dict[str, Any]:
    return dict(_workflow()["jobs"]["outpost-docker"])


def _runs() -> str:
    return "\n".join(str(step.get("run", "")) for step in _job()["steps"])


def test_the_job_builds_and_pushes_the_image_then_runs_both_tests_without_letting_them_skip() -> None:
    runs = _runs()
    assert 'docker build -f docker/outpost.Dockerfile -t "$TRANIBOR_OUTPOST_DOCKER_REF"' in runs
    assert 'docker push "$TRANIBOR_OUTPOST_DOCKER_REF"' in runs, "the compose file pins a digest"
    assert "uv run pytest tests/deploy/test_outpost_docker.py" in runs
    assert "uv run pytest tests/deploy/test_outpost_docker_smoke.py" in runs
    assert runs.count("! grep -qi skipped") == 2, "a skipped test proves nothing"
    assert _job()["env"]["TRANIBOR_OUTPOST_DOCKER_E2E"] == "1"
    assert _job()["env"]["TRANIBOR_OUTPOST_DOCKER_REF"].startswith("localhost:5000/")


def test_the_gate_waits_for_it() -> None:
    assert "outpost-docker" in _workflow()["jobs"]["ci-ok"]["needs"]


def test_it_runs_when_the_bundle_the_daemon_or_its_image_change_and_in_every_full_run() -> None:
    condition = _job()["if"]
    assert "needs.changes.outputs.outpost-docker == 'true'" in condition
    assert "needs.changes.outputs.full == 'true'" in condition and "refs/heads/main" not in condition
    (filter_step,) = [s for s in _workflow()["jobs"]["changes"]["steps"] if s.get("id") == "filter"]
    paths = yaml.safe_load(filter_step["with"]["filters"])["outpost-docker"]
    for path in ("deploy/outpost/**", "docker/outpost.Dockerfile", "packages/outpost/**"):
        assert path in paths, path
    assert _workflow()["jobs"]["changes"]["outputs"]["outpost-docker"]
