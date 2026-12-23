"""The nightly workflow does not hide a failure (S47-24).

Two ways a night stayed green on a broken proof: a step marked `continue-on-error` (the conformance
report), and a `live` job that skipped every service whose secrets had vanished. The alert job runs on
`failure()`, so only a red job reaches it. These checks read the workflow the schedule runs.
"""

from __future__ import annotations

import ast
import pathlib
from typing import Any

import yaml
from tranibor_core.publishing import PUBLISHING

ROOT = pathlib.Path(__file__).resolve().parents[2]
NIGHTLY = ROOT / ".github" / "workflows" / "nightly.yml"
#: The other nightly workflows, which build the example agents: outside the blocking CI, never silent.
EXAMPLES = [
    ROOT / ".github" / "workflows" / f"{name}.yml"
    for name in ("code-agent-examples", "hosted-agent-examples")
]
LIVE_TESTS = ROOT / "tests" / "live"
# Opt-in switches of the local stacks (a collector, an LLM Guard, a decision model), run by their own
# jobs in ci.yml.
NOT_SECRETS = {"TRANIBOR_LIVE_OTEL", "TRANIBOR_LIVE_LLM_GUARD", "TRANIBOR_LIVE_DECISIONS"}


def _jobs() -> dict[str, Any]:
    return dict(yaml.safe_load(NIGHTLY.read_text(encoding="utf-8"))["jobs"])


def _hides_a_failure(value: object) -> bool:
    """`continue-on-error` is truthy as a boolean, as a string, or as an expression we cannot evaluate."""
    return str(value).strip().lower() not in {"", "false", "0", "none"}


def test_no_nightly_step_hides_a_failure() -> None:
    hidden = []
    for name, job in _jobs().items():
        if _hides_a_failure(job.get("continue-on-error", False)):
            hidden.append(name)
        for step in job.get("steps", []):
            if _hides_a_failure(step.get("continue-on-error", False)):
                hidden.append(f"{name}: {step.get('name') or step.get('uses') or step.get('run')}")
    assert not hidden, f"a failing step must reach the alert job: {hidden}"


def test_the_live_job_reads_its_required_services_from_the_repository() -> None:
    """Which services the night must cover is the owner's call, made once their secrets exist: a list
    written here would turn every night red before then (the repository held none of them on
    2026-10-28). So the job takes the list from the repository variable, and passes every secret of
    every service it could name (see the test below)."""
    env = _jobs()["live"]["env"]
    assert str(env.get("TRANIBOR_LIVE_REQUIRED", "")).replace(" ", "") == (
        "${{vars.TRANIBOR_LIVE_REQUIRED}}"
    ), "without a required service every missing secret is a skip, and the night stays green"
    for name, value in env.items():
        if name.startswith("TRANIBOR_LIVE_") and name != "TRANIBOR_LIVE_REQUIRED":
            assert "secrets." in str(value), f"{name} must come from a secret, never be written here"


def test_the_live_job_does_not_run_on_forks() -> None:
    upstream = PUBLISHING.source_repository.removeprefix("https://github.com/")
    assert f"github.repository == '{upstream}'" in str(_jobs()["live"].get("if", ""))


def test_the_live_job_passes_every_variable_the_live_tests_require() -> None:
    """A variable no job passes is a test that skips every night: the AZURE, ECPHORIA, ROVO and
    REALTIME ones were never in the env. A job of its own may pass a service's variables instead of
    `live`: `servicenow-live` passes the instance's, so that `live` never files in a group a deployment
    watches (the agents repository's #66)."""
    asked: set[str] = set()
    for path in sorted(LIVE_TESTS.glob("test_*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "require":
                constants = [a.value for a in node.args if isinstance(a, ast.Constant)]
                asked |= {value for value in constants if isinstance(value, str)}
    asked -= NOT_SECRETS
    assert {"TRANIBOR_LIVE_ROVO_ACCESS_TOKEN", "TRANIBOR_LIVE_REALTIME_MODEL"} <= asked
    passed = set().union(*(set(job.get("env") or {}) for job in _jobs().values()))
    missing = sorted(asked - passed)
    assert not missing, f"asked by tests/live, passed by no step of the live job: {missing}"


def test_no_example_agent_hides_a_failure() -> None:
    """`continue-on-error` on the jobs kept `code-agent-examples` green while its three images failed the
    conformance suite every night: "non-blocking" is the schedule's, not the verdict's."""
    for workflow in EXAMPLES:
        for name, job in yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"].items():
            marks = [job.get("continue-on-error", False)]
            marks += [step.get("continue-on-error", False) for step in job.get("steps", [])]
            assert not any(map(_hides_a_failure, marks)), f"{workflow.name}: `{name}` hides a failure"


def test_the_quickstart_is_timed_on_the_published_images_and_never_built() -> None:
    # The README's promise (a console within two minutes after `docker compose up`) is a visitor's path: the
    # images the registry serves. A build here would measure the commit, as `local-install` already does.
    jobs = _jobs()
    script = "\n".join(step.get("run", "") for step in jobs["quickstart"]["steps"])
    assert "docker compose up -d --no-build --pull always --wait" in script
    assert "docker compose build" not in script and "--build " not in script.replace("--no-build", "")
    assert "--console-only" in script and "GITHUB_STEP_SUMMARY" in script
    assert "quickstart" in jobs["alerte"]["needs"], "a failed quickstart must open the nightly issue"
