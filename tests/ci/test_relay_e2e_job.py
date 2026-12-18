"""The CI job that runs a phone through a relay over a certificate its edge obtained (S89-43, ADR 0244 §5).

`tests/relay/test_relay_end_to_end.py` skips where `TRANIBOR_RELAY_E2E` is not `1`: only this job runs it, and
a skip here is a failure. These checks keep the job from quietly losing what makes it a proof: building the
relay's image the agent runs from, setting the variable, failing on a skip, being waited for by the gate and
running whenever the relay, the bundle's relay door or the test change.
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
    return dict(_workflow()["jobs"]["relay-e2e"])


def _runs() -> str:
    return "\n".join(str(step.get("run", "")) for step in _job()["steps"])


def test_the_job_builds_the_relay_image_and_runs_the_test_without_letting_it_skip() -> None:
    runs = _runs()
    assert "docker build -f docker/relay.Dockerfile" in runs
    assert "uv run pytest tests/relay" in runs
    assert "! grep -qi skipped pytest.out" in runs, "a skipped end-to-end test proves nothing"
    assert _job()["env"]["TRANIBOR_RELAY_E2E"] == "1"
    assert (ROOT / "tests/relay/test_relay_end_to_end.py").exists()


def test_the_gate_waits_for_it() -> None:
    assert "relay-e2e" in _workflow()["jobs"]["ci-ok"]["needs"]


def test_it_runs_when_the_relay_or_its_door_change_and_in_every_full_run() -> None:
    condition = _job()["if"]
    assert "needs.changes.outputs.relay-e2e == 'true'" in condition
    assert "needs.changes.outputs.full == 'true'" in condition and "refs/heads/main" not in condition
    (filter_step,) = [s for s in _workflow()["jobs"]["changes"]["steps"] if s.get("id") == "filter"]
    paths = yaml.safe_load(filter_step["with"]["filters"])["relay-e2e"]
    for path in ("packages/sni-relay/**", "deploy/personal/**", "docker/relay.Dockerfile", "tests/relay/**"):
        assert path in paths, path
    assert _workflow()["jobs"]["changes"]["outputs"]["relay-e2e"]
