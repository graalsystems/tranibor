"""A PR's secret scan reads that PR's history, and the nightly reads every branch.

On 2026-11-30 two key-shaped fixtures on a branch with no PR turned `secrets` red on every open PR:
gitleaks `detect` without `--log-opts` walks every fetched ref. The PR job now scans `HEAD` only, and
the nightly keeps the scan of every branch, inside the alert's `needs`, so a key pushed anywhere still
raises an issue.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"


def _jobs(name: str) -> dict[str, Any]:
    return dict(yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))["jobs"])


def _gitleaks(job: dict[str, Any]) -> str:
    (run,) = [str(s["run"]) for s in job["steps"] if s.get("name") == "gitleaks"]
    assert "--config /repo/.gitleaks.toml" in run and "--exit-code 1" in run, run
    return run


def test_a_pull_requests_scan_reads_only_the_history_it_checks_out() -> None:
    assert "--log-opts=HEAD" in _gitleaks(_jobs("ci.yml")["secrets"])


def test_the_nightly_scans_every_branch_and_alerts_on_a_finding() -> None:
    jobs = _jobs("nightly.yml")
    job = jobs["secrets-all-branches"]
    checkout = job["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@") and checkout["with"]["fetch-depth"] == 0
    assert any("refs/heads/*" in str(s.get("run", "")) for s in job["steps"]), "every branch is fetched"
    assert "--log-opts=--all" in _gitleaks(job)
    assert "secrets-all-branches" in jobs["alerte"]["needs"], "a finding must reach the alert job"


def test_the_instructions_tell_a_made_up_secret_to_say_so_on_its_line() -> None:
    """The nightly scans every branch, a pull request's or not, so a fixture shaped like a secret on any
    branch turned it red (#2448, #2721, #2747, #2818, #2841 each allowlisted one more value). gitleaks skips
    a line that carries `gitleaks:allow` (checked with the nightly's pinned v8.24.3); the instructions every
    session reads say so."""
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "`gitleaks:allow`" in agents and "secrets-all-branches" in agents
    assert "gitleaks:v8." in _gitleaks(_jobs("nightly.yml")["secrets-all-branches"])
