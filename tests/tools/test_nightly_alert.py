# SPDX-License-Identifier: Apache-2.0
"""The nightly's one issue (`tools/nightly_alert.py`), against a fake REST API, and the job that runs it."""

from __future__ import annotations

import importlib.util
import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("nightly_alert", ROOT / "tools" / "nightly_alert.py")
assert _spec is not None and _spec.loader is not None
na = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(na)

RED = {"e2e": {"result": "failure"}, "live": {"result": "cancelled"}, "evals": {"result": "success"}}
GREEN = {"e2e": {"result": "success"}, "live": {"result": "skipped"}}


class Tracker:
    def __init__(self, *issues: dict[str, Any], nights: list[tuple[str, str]] | None = None) -> None:
        self.issues = {issue["number"]: {"state": "open", **issue} for issue in issues}
        self.comments: list[tuple[int, str]] = []
        self.nights = nights or []

    def __call__(self, method: str, path: str, body: dict[str, Any] | None) -> Any:
        if "/workflows/nightly.yml/runs" in path:
            return {
                "workflow_runs": [{"conclusion": c, "created_at": f"{d}T02:00:00Z"} for d, c in self.nights]
            }
        if method == "GET":
            return [i for i in self.issues.values() if i["state"] == "open"]
        assert body is not None
        if path.endswith("/comments"):
            self.comments.append((int(path.split("/")[-2]), body["body"]))
        elif method == "PATCH":
            self.issues[int(path.rsplit("/", maxsplit=1)[1])].update(body)
        else:
            number = max(self.issues, default=0) + 1
            self.issues[number] = {"number": number, "state": "open", **body}
            return self.issues[number]
        return {}


NIGHTS = [
    ("2026-01-05", "failure"),
    ("2026-01-04", "cancelled"),
    ("2026-01-03", "failure"),
    ("2026-01-02", "success"),
]


def _report(tracker: Tracker, needs: dict[str, Any], day: str = "2026-01-06") -> str:
    return str(na.report(tracker, "o/r", needs, f"https://run/{day}", day))


def test_a_red_night_opens_one_issue_with_its_jobs_and_first_bad_date() -> None:
    tracker = Tracker(nights=NIGHTS)
    _report(tracker, RED)
    (issue,) = tracker.issues.values()
    assert issue["title"] == "nightly is red since 2026-01-03"
    assert "- `e2e`\n- `live`\n" in issue["body"] and "`evals`" not in issue["body"]
    assert issue["labels"] == ["nightly", "needs-triage"]


def test_the_same_red_updates_the_issue_in_silence_and_a_new_breakage_comments() -> None:
    tracker = Tracker(nights=NIGHTS)
    _report(tracker, RED)
    _report(tracker, RED, "2026-01-07")
    assert len(tracker.issues) == 1 and tracker.comments == []
    assert "https://run/2026-01-07" in tracker.issues[1]["body"]
    assert "since **2026-01-03**" in tracker.issues[1]["body"], "the first bad date is kept"
    _report(tracker, RED | {"replay": {"result": "failure"}}, "2026-01-08")
    ((number, said),) = tracker.comments
    assert number == 1 and "replay" in said


def test_a_green_night_closes_it_and_leaves_the_others() -> None:
    tracker = Tracker(
        {"number": 7, "title": "nightly is red since 2026-01-03", "body": ""},
        {"number": 8, "title": "single-node proof failed — 2026-01-04", "body": ""},
    )
    _report(tracker, GREEN)
    assert tracker.issues[7]["state"] == "closed" and tracker.issues[8]["state"] == "open"
    assert [number for number, _ in tracker.comments] == [7]


def test_the_issue_of_the_former_job_is_taken_over_and_duplicates_are_closed() -> None:
    tracker = Tracker(
        {"number": 2, "title": "nightly failed — 2025-10-21", "body": "The nightly CI failed: x"},
        {"number": 5, "title": "nightly failed — 2026-01-01", "body": ""},
        nights=NIGHTS,
    )
    _report(tracker, RED)
    assert tracker.issues[2]["title"] == "nightly is red since 2026-01-03"
    assert tracker.issues[2]["state"] == "open" and tracker.issues[5]["state"] == "closed"


def test_the_job_runs_after_every_job_of_the_night_green_or_red() -> None:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "nightly.yml").read_text(encoding="utf-8"))
    alert = workflow["jobs"]["alerte"]
    assert set(alert["needs"]) == set(workflow["jobs"]) - {"alerte"}
    condition = " ".join(alert["if"].split())
    assert condition.startswith("!cancelled()"), "a green night runs it too, to close the issue"
    assert "github.ref == 'refs/heads/main'" in condition
    assert "github.event_name == 'schedule' || inputs.job == 'all'" in condition
    assert alert["permissions"]["issues"] == "write"
    assert any("tools/nightly_alert.py" in step.get("run", "") for step in alert["steps"])
