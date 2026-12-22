"""A push to main runs what its paths call for; every job runs in the full run.

On 2026-12-17 a push to main started 43 jobs whatever it touched, and with about 25 merges a day main kept a
full run going out of the twenty jobs GitHub runs at once for the organisation. A push is now targeted like a
pull request (`dorny/paths-filter` compares it with the push's `before`), and the jobs it used to run
unconditionally run in the full run: every three hours, on demand, and in the merge queue.
"""

from __future__ import annotations

import pathlib
import re
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"
FULL = "needs.changes.outputs.full == 'true'"


def _workflow() -> dict[str, Any]:
    return dict(yaml.safe_load(CI.read_text(encoding="utf-8")))


def _triggers() -> dict[str, Any]:
    workflow = _workflow()
    return dict(workflow.get("on") or workflow[True])


def test_the_full_run_is_scheduled_and_can_be_started_by_hand() -> None:
    triggers = _triggers()
    assert [entry["cron"] for entry in triggers["schedule"]] == ["17 */3 * * *"]
    assert "workflow_dispatch" in triggers
    assert triggers["push"] == {"branches": ["main"]}


def test_the_full_run_is_the_schedule_a_manual_run_and_the_merge_queue() -> None:
    full = _workflow()["jobs"]["changes"]["outputs"]["full"]
    assert full == (
        """${{ contains(fromJSON('["schedule", "workflow_dispatch", "merge_group"]'), github.event_name) }}"""
    )


def test_no_job_runs_on_main_whatever_it_touched_except_the_images() -> None:
    """`images` pushes each commit of main to the registry under its sha: it runs on every push to main."""
    jobs = _workflow()["jobs"]
    unconditional = sorted(name for name, job in jobs.items() if "refs/heads/main" in str(job.get("if", "")))
    assert unconditional == ["images"]
    assert "github.event_name == 'push' && github.ref == 'refs/heads/main'" in jobs["images"]["if"]
    assert FULL not in jobs["images"]["if"], "a scheduled run would push the same commit again"


def test_every_job_that_ran_on_every_push_to_main_runs_in_the_full_run() -> None:
    jobs = _workflow()["jobs"]
    full = {name for name, job in jobs.items() if FULL in str(job.get("if", ""))}
    for name in ("web", "personal-install", "cli-binary", "cluster-proof", "hosted-images", "local-install"):
        assert name in full, name


def test_every_job_its_paths_select_also_runs_in_the_full_run() -> None:
    """On a manual run of a branch other than main, `dorny/paths-filter` compares with main: the version PR
    of 0.34.0 had `vscode` and `desktop` skipped in its full run (2026-12-21), so a full run proved neither.
    Every job a paths output selects runs in the full run too, except `images` (its own rule above)."""
    jobs = _workflow()["jobs"]
    by_paths_only = sorted(
        name
        for name, job in jobs.items()
        if re.search(r"needs\.changes\.outputs\.[\w-]+ == 'true'", str(job.get("if", "")))
        and FULL not in str(job.get("if", ""))
    )
    assert by_paths_only == ["images"]


def test_a_push_to_main_is_never_cancelled_nor_collapsed() -> None:
    """One group per branch kept one run pending: a third merge cancelled the second's run, and a targeted
    push whose run is cancelled leaves its commit's paths unchecked. A push's group is its commit."""
    concurrency = _workflow()["concurrency"]
    assert "github.event_name == 'push' && github.sha" in concurrency["group"]
    assert concurrency["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"
