# SPDX-License-Identifier: Apache-2.0
"""`release.yml` builds nothing before the gate of ADR 0375, and the gate's idea of a complete run is
`ci.yml`'s."""

from __future__ import annotations

import importlib.util
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
_spec = importlib.util.spec_from_file_location("release_gate", ROOT / "tools" / "release_gate.py")
assert _spec is not None and _spec.loader is not None
rg = importlib.util.module_from_spec(_spec)
sys.modules["release_gate"] = rg
_spec.loader.exec_module(rg)


NOT_A_PUSH = "github.event_name != 'push' && ("


def _workflow(name: str) -> dict:  # type: ignore[type-arg]
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _needs(job: dict) -> list[str]:  # type: ignore[type-arg]
    needs = job.get("needs") or []
    return [needs] if isinstance(needs, str) else list(needs)


def test_every_job_of_the_release_comes_after_the_gate() -> None:
    jobs = _workflow("release.yml")["jobs"]

    def after_gate(name: str) -> bool:
        return name == "gate" or any(after_gate(each) for each in _needs(jobs[name]))

    assert not [name for name in jobs if not after_gate(name)]
    # A status function in a job's `if` would let it run after a refused gate.
    conditions = " ".join(str(job.get("if", "")) for job in jobs.values())
    assert not any(word in conditions for word in ("always()", "cancelled()", "failure()"))


def test_the_gate_only_reads_and_checks_the_commit_the_run_was_started_for() -> None:
    gate = _workflow("release.yml")["jobs"]["gate"]
    assert gate["permissions"] == {"contents": "read", "actions": "read"}
    (step,) = [s for s in gate["steps"] if s.get("id") == "check"]
    assert step["run"] == 'python3 tools/release_gate.py check "$GITHUB_REF_NAME" --commit "$GITHUB_SHA"'
    assert "if" not in step and "continue-on-error" not in step


def test_the_release_page_carries_the_emergency_reason() -> None:
    changelog = _workflow("release.yml")["jobs"]["changelog"]
    assert "gate" in changelog["needs"]
    steps = changelog["steps"]
    noted = next(i for i, s in enumerate(steps) if "release_gate.py note" in s.get("run", ""))
    published = next(i for i, s in enumerate(steps) if "action-gh-release" in s.get("uses", ""))
    capped = next(i for i, s in enumerate(steps) if "release_notes.py cap" in s.get("run", ""))
    assert capped < noted < published


def test_the_events_the_gate_counts_are_the_ci_s_full_run() -> None:
    ci = _workflow("ci.yml")
    full = ci["jobs"]["changes"]["outputs"]["full"]
    assert all(f'"{event}"' in full for event in rg.FULL_EVENTS)
    assert full.count('"') == 2 * len(rg.FULL_EVENTS), "ci.yml has another full event than the gate's"
    assert set(rg.FULL_EVENTS) - {"merge_group"} <= set(ci[True])  # PyYAML reads `on` as True.


def test_a_job_a_full_run_may_skip_is_named_by_the_gate() -> None:
    """A job is sure to run on a full run when nothing conditions it, or when `full` alone sends it."""
    jobs = _workflow("ci.yml")["jobs"]
    may_skip = set()
    for name, job in jobs.items():
        condition = " ".join(str(job.get("if", "")).split())
        if condition in ("", "always()"):
            continue
        # The two long suites leave a push out, and no full event is one: the rest of the condition decides.
        if condition.startswith(NOT_A_PUSH) and condition.endswith(")"):
            condition = condition.removeprefix(NOT_A_PUSH).removesuffix(")")
        if not condition.endswith("needs.changes.outputs.full == 'true'"):
            may_skip.add(name)
    assert "push" not in rg.FULL_EVENTS
    assert may_skip == set(rg.SKIPPABLE)
    assert rg.GATE_JOB in jobs
