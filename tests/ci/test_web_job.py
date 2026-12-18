"""The console's CI job (`web`): lint, types, unit tests, build, bundle budget, Playwright.

On main it runs whatever the commit touched (finding #2909). Main's runs that wait behind the one
in progress are cancelled at each merge, and the path filter of the run that goes compares only with
the commit before it: a web change merged in a cancelled run was never checked on main, and twelve
Playwright specs stayed red there until the next web pull request.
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
    return dict(_workflow()["jobs"]["web"])


def test_the_job_runs_in_every_full_run_whatever_the_commit_touched() -> None:
    condition = _job()["if"]
    assert "needs.changes.outputs.web == 'true'" in condition
    assert "needs.changes.outputs.full == 'true'" in condition


def test_the_job_runs_the_journeys_and_the_gate_waits_for_it() -> None:
    runs = [str(step.get("run", "")) for step in _job()["steps"]]
    for command in ("pnpm test", "pnpm build", "pnpm bundle:check", "pnpm e2e"):
        assert command in runs, command
    assert "web" in _workflow()["jobs"]["ci-ok"]["needs"]
