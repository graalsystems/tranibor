# SPDX-License-Identifier: Apache-2.0
"""The guarantee `applications_healthy` (ADR 0302), on the facts its provider reads."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_core.gates import GateContext, evaluate, gate_plugin, is_async_gate
from tranibor_software_delivery.gitops_sync import _short, plan_lines

ASKED, BEFORE = "b" * 40, "a" * 40


def _app(**over: Any) -> dict[str, Any]:
    running = {
        "name": "api",
        "asked": ASKED,
        "deployed": ASKED,
        "health": "Healthy",
        "sync_status": "Synced",
        "in_progress": False,
        "phase": "Succeeded",
    }
    return {**running, **over}


def _verdict(*apps: dict[str, Any], age: float = 0.0, **params: Any) -> tuple[str, str]:
    facts = {"gitops": {"applications": list(apps), "age_minutes": age}}
    outcome = evaluate("applications_healthy", GateContext(facts=facts), params)
    return "passed" if outcome.passed else "pending" if outcome.pending else "failed", outcome.detail


def test_the_gate_is_the_plugin_s_and_waits() -> None:
    assert gate_plugin("applications_healthy") == "software-delivery"
    assert is_async_gate("applications_healthy")


@pytest.mark.parametrize(
    ("app", "age", "expected"),
    [
        (_app(), 0, "passed"),
        # Git moved since the approval: what was approved runs, whatever git asks for now.
        (_app(sync_status="OutOfSync"), 0, "passed"),
        # Unpinned (automated sync): what git asks for runs.
        (_app(asked=None), 0, "passed"),
        (_app(asked=None, sync_status="OutOfSync"), 1, "pending"),
        (_app(asked=None, sync_status="OutOfSync"), 11, "failed"),
        # The sync was asked, the controller has not started it.
        (_app(deployed=BEFORE), 1, "pending"),
        (_app(deployed=BEFORE), 11, "failed"),
        # A sync or a rollout that still moves is waited for past the grace, up to the timeout.
        (_app(deployed=BEFORE, in_progress=True), 60, "pending"),
        (_app(health="Progressing"), 60, "pending"),
        (_app(health="Degraded"), 1, "pending"),
        (_app(health="Degraded"), 11, "failed"),
        # A sync the provider says failed needs no grace.
        (_app(deployed=BEFORE, phase="Failed"), 0, "failed"),
        ({"name": "api", "unread": "timeout"}, 1, "pending"),
        ({"name": "api", "unread": "timeout"}, 11, "failed"),
    ],
)
def test_one_application(app: dict[str, Any], age: float, expected: str) -> None:
    assert _verdict(app, age=age)[0] == expected


def test_every_application_counts_and_the_detail_names_the_one_that_holds() -> None:
    verdict, detail = _verdict(_app(), _app(name="web", health="Degraded", health_message="OOM"), age=11)
    assert verdict == "failed"
    assert detail == "web is Degraded (OOM)"


def test_the_grace_is_the_workflow_s() -> None:
    assert _verdict(_app(health="Degraded"), age=11, grace_minutes=30)[0] == "pending"


def test_no_approved_sync_is_no_deployment() -> None:
    assert _verdict()[0] == "failed"
    unread = evaluate("applications_healthy", GateContext(facts={}), {})
    assert unread.pending, "a provider that raised is not a deployment that failed"


def test_the_plan_says_what_would_not_change_and_what_holds_it() -> None:
    state = {
        "last_deployed_revision": ASKED,
        "compared_revision": ASKED,
        "revision_moved": False,
        "sync_status": "Synced",
        "health": "Healthy",
    }
    text = plan_lines("api", state, {"blocked": ["a sync window denies syncs now"]}, ASKED)
    assert "the revision already deployed" in text
    assert "nothing to change" in text
    assert "blocked for now: a sync window denies syncs now" in text
    pruned = plan_lines("api", state, {"would_prune": [f"Job/{n}" for n in range(14)]}, ASKED)
    assert "**deletes**: Job/0" in pruned and "and 2 more" in pruned


def test_a_chart_s_version_is_not_cut_as_a_commit_is() -> None:
    assert _short("1.2.3-rc.1+build.20261214") == "1.2.3-rc.1+build.20261214"
    assert _short(ASKED) == "b" * 12
