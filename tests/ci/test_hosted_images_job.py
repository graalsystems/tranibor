"""The CI jobs that build and run every hosted example with Docker (S41-23).

The real-Docker tests skip without `TRANIBOR_TEST_HOSTED_DOCKER=1`, and a skipped test is a green
job: these checks keep the jobs setting it, covering every example, failing on a skip and behind the gate.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
EXAMPLES = ROOT / "examples" / "hosted"


def _workflow() -> dict[str, Any]:
    return dict(yaml.safe_load(CI.read_text(encoding="utf-8")))


def _runs(job: dict[str, Any]) -> str:
    return "\n".join(str(step.get("run", "")) for step in job["steps"])


def test_one_job_builds_every_example_directory() -> None:
    """One job, not a matrix of one per example: eleven jobs of a minute each took eleven of the twenty
    jobs GitHub runs at once. Nothing narrows the run, so the suite's own `ALL` (every example directory,
    its count asserted) is what the job builds."""
    job = _workflow()["jobs"]["hosted-images"]
    assert "strategy" not in job, "a matrix again spends one job per example"
    assert "TRANIBOR_TEST_HOSTED_EXAMPLES" not in job["env"], "the job must build every example"
    on_disk = [
        p.name
        for p in EXAMPLES.iterdir()
        if p.is_dir() and ((p / "Dockerfile").exists() or (p / "choregos.json").exists())
    ]
    assert len(on_disk) == 11, "tests/conformance/hosted_real/test_images.py counts eleven examples"
    assert job["timeout-minutes"] >= 11 * 3, "room for every example one after another"


def test_both_jobs_opt_in_to_docker_and_fail_on_a_skip() -> None:
    jobs = _workflow()["jobs"]
    for name in ("hosted-images", "hosted-docker"):
        job = jobs[name]
        assert job["env"]["TRANIBOR_TEST_HOSTED_DOCKER"] == "1", name
        assert "! grep -qi skipped pytest.out" in _runs(job), name
        assert 'test "${PIPESTATUS[0]}" -eq 0' in _runs(job), "the pytest status is not hidden by tee"
        assert "needs.changes.outputs.full == 'true'" in job["if"], name
    for name in ("hosted-images", "hosted-docker"):
        assert jobs[name]["env"]["TRANIBOR_TEST_HOSTED_REGISTRY"] == "localhost:5055", name
        assert "registry:2" in _runs(jobs[name]), name
    docker_run = _runs(jobs["hosted-docker"])
    assert "tests/conformance/hosted_real/test_shared_workspace.py" in docker_run
    assert "packages/runner/tests/test_serve_session_socket_docker.py" in docker_run


def test_the_gate_waits_for_both_jobs_and_the_filter_covers_what_they_prove() -> None:
    workflow = _workflow()
    for name in ("hosted-images", "hosted-docker"):
        assert name in workflow["jobs"]["ci-ok"]["needs"], name
    assert "hosted-images" in workflow["jobs"]["changes"]["outputs"]
    filters = yaml.safe_load(workflow["jobs"]["changes"]["steps"][1]["with"]["filters"])["hosted-images"]
    for path in (
        "examples/hosted/**",
        "tests/conformance/hosted_real/**",
        "tests/conformance/hosted/**",
        "packages/adapters/src/tranibor_adapters/executor/local_docker.py",
        "packages/runner/src/tranibor_runner/serve_session.py",
        "apps/api/src/tranibor_api/services/hosted_sources.py",
    ):
        assert path in filters, path
