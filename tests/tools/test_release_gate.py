# SPDX-License-Identifier: Apache-2.0
"""What `release.yml` asks of `tools/release_gate.py` (ADR 0375), against a fake REST API."""

from __future__ import annotations

import importlib.util
import pathlib
import sys
from typing import Any

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("release_gate", ROOT / "tools" / "release_gate.py")
assert _spec is not None and _spec.loader is not None
rg = importlib.util.module_from_spec(_spec)
sys.modules["release_gate"] = rg
_spec.loader.exec_module(rg)

COMMIT = "a" * 40
REPO = "o/r"
GREEN = [("changes", "success"), ("python", "success"), ("images", "skipped"), ("ci-ok", "success")]


def _run(run_id: int, event: str, conclusion: str | None, status: str = "completed") -> dict[str, Any]:
    return {
        "id": run_id,
        "event": event,
        "conclusion": conclusion,
        "status": status,
        "head_sha": COMMIT,
        "created_at": f"2026-01-01T00:00:{run_id:02d}Z",
    }


def _api(
    runs: list[dict[str, Any]],
    jobs: dict[int, list[tuple[str, str | None]]] | None = None,
    message: str | None = None,
) -> Any:
    """`message` None: a lightweight tag; a string: an annotated one with that message."""

    def fetch(path: str) -> Any:
        if "/git/ref/tags/" in path:
            if message is None:
                return {"object": {"type": "commit", "sha": COMMIT}}
            return {"object": {"type": "tag", "sha": "t" * 40}}
        if "/git/tags/" in path:
            return {"object": {"type": "commit", "sha": COMMIT}, "message": message}
        if "/workflows/ci.yml/runs" in path:
            assert f"head_sha={COMMIT}" in path
            return {"total_count": len(runs), "workflow_runs": runs}
        run_id = int(path.split("/actions/runs/")[1].split("/", maxsplit=1)[0])
        listed = [{"name": n, "conclusion": c, "status": "completed"} for n, c in (jobs or {})[run_id]]
        return {"total_count": len(listed), "jobs": listed}

    return fetch


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch", "merge_group"])
def test_a_green_full_run_on_the_commit_releases(event: str) -> None:
    verdict = rg.check(_api([_run(1, event, "success")], {1: GREEN}), REPO, "v1.0.0")
    assert verdict.ci.complete and verdict.emergency == ""


def test_a_missing_run_is_refused() -> None:
    with pytest.raises(rg.RefusedError, match=r"no full run of ci\.yml"):
        rg.check(_api([]), REPO, "v1.0.0")


@pytest.mark.parametrize("event", ["push", "pull_request"])
def test_a_green_targeted_run_does_not_count(event: str) -> None:
    with pytest.raises(rg.RefusedError, match="targeted run"):
        rg.check(_api([_run(1, event, "success")]), REPO, "v1.0.0")


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "skipped"])
def test_a_run_that_did_not_succeed_is_refused_and_names_its_jobs(conclusion: str) -> None:
    jobs = {1: [("python", "cancelled"), ("ci-ok", "failure")]}
    with pytest.raises(rg.RefusedError, match=f"ended {conclusion}: python: cancelled"):
        rg.check(_api([_run(1, "schedule", conclusion)], jobs), REPO, "v1.0.0")


@pytest.mark.parametrize("status", ["queued", "in_progress", "waiting"])
def test_a_run_still_going_is_refused(status: str) -> None:
    with pytest.raises(rg.RefusedError, match=f"is {status}"):
        rg.check(_api([_run(1, "workflow_dispatch", None, status)]), REPO, "v1.0.0")


def test_a_successful_run_that_skipped_a_suite_is_not_complete() -> None:
    jobs = {1: [("python", "skipped"), ("ci-ok", "success")]}
    with pytest.raises(rg.RefusedError, match="python: skipped"):
        rg.check(_api([_run(1, "schedule", "success")], jobs), REPO, "v1.0.0")


def test_a_successful_run_without_the_gate_job_is_not_complete() -> None:
    jobs = {1: [("python", "success")]}
    with pytest.raises(rg.RefusedError, match="no successful `ci-ok` job"):
        rg.check(_api([_run(1, "schedule", "success")], jobs), REPO, "v1.0.0")


def test_one_complete_green_run_is_enough_beside_a_cancelled_one() -> None:
    runs = [_run(2, "schedule", "cancelled"), _run(1, "workflow_dispatch", "success")]
    jobs = {2: [("python", "cancelled")], 1: GREEN}
    assert rg.check(_api(runs, jobs), REPO, "v1.0.0").ci.complete


def test_a_cancelled_run_is_refused_with_the_command_that_starts_it_again() -> None:
    jobs = {7: [("python", "cancelled"), ("ci-ok", "cancelled")]}
    with pytest.raises(rg.RefusedError, match=r"gh run rerun 7 --failed"):
        rg.check(_api([_run(7, "workflow_dispatch", "cancelled")], jobs), REPO, "v1.0.0")


def test_the_commit_counts_and_not_the_branch_its_run_was_asked_on() -> None:
    """A version is cut on `release/X.Y.Z`: its commit need not be on `main`."""
    run = _run(1, "workflow_dispatch", "success") | {"head_branch": "release/1.0.0"}
    assert rg.check(_api([run], {1: GREEN}), REPO, "v1.0.0").ci.complete


def test_an_annotated_tag_with_a_reason_releases_and_reports_the_ci() -> None:
    message = "v1.0.1\n\nRelease-Without-Full-CI: sign-in is down for everyone, one line fix\n"
    verdict = rg.check(_api([], message=message), REPO, "v1.0.1")
    assert verdict.emergency == "sign-in is down for everyone, one line fix"
    assert "no full run" in verdict.ci.summary


def test_a_marker_without_a_reason_is_refused() -> None:
    for message in ("Release-Without-Full-CI:\nbecause", "Release-Without-Full-CI: urgent"):
        with pytest.raises(rg.RefusedError, match="needs a written reason"):
            rg.check(_api([], message=message), REPO, "v1.0.1")


def test_an_annotated_tag_without_the_marker_is_refused() -> None:
    with pytest.raises(rg.RefusedError, match="is not released"):
        rg.check(_api([], message="v1.0.0: a release"), REPO, "v1.0.0")


def test_a_tag_that_moved_since_the_run_started_is_refused() -> None:
    with pytest.raises(rg.RefusedError, match="the tag moved"):
        rg.check(_api([_run(1, "schedule", "success")], {1: GREEN}), REPO, "v1.0.0", "b" * 40)


def test_the_notice_heads_the_release_notes(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    notes = tmp_path / "notes.md"
    notes.write_text("## Changes\n", encoding="utf-8")
    monkeypatch.setenv("RELEASE_EMERGENCY", "@someone asked: a fix that cannot wait")
    monkeypatch.setenv("RELEASE_CI_STATE", "run 1 ended failure")
    assert rg.main(["note", str(notes)]) == 0
    text = notes.read_text("utf-8")
    assert text.startswith("> [!WARNING]") and text.endswith("## Changes\n")
    assert "(at)someone asked: a fix that cannot wait" in text and "run 1 ended failure" in text
    notes.write_text("## Changes\n", encoding="utf-8")
    monkeypatch.delenv("RELEASE_EMERGENCY")
    assert rg.main(["note", str(notes)]) == 0
    assert notes.read_text("utf-8") == "## Changes\n"
