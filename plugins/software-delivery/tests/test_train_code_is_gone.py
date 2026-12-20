# SPDX-License-Identifier: Apache-2.0
"""The release train's workflow and activities are deleted (ADR 0302, S58-30d).

Until S58-30c the `software-delivery` plugin carried `ReleaseTrain` and its sixteen activities on the
orchestrator's workers through the worker seam, so that a train that had left when the platform was upgraded
finished, and a worker ended the others when it started. A 0.33 worker has ended them all; past it nothing
registers the workflow or its activities, and the plugin's worker parts hold only the source control's
activities and the provisioning steps.
The interpreter's own train step (`interpreter_parts/trains.py`) stays, for the work items pinned to a stored
version that names a train, and is proved by `orchestrator/test_train_removed.py`.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from tranibor_core import worker_parts
from tranibor_software_delivery import NAME
from tranibor_software_delivery.extension import provide_worker_parts

ROOT = Path(__file__).resolve().parents[3]
HISTORIES = ROOT / "tests" / "replay" / "histories"

#: The source control's (S83-05j), under the names recorded histories carry.
SOURCE_CONTROL_ACTIVITIES = {
    "open_pull_request",
    "enqueue_merge",
    "ensure_branch",
    "collect_run_artifacts",
    "check_scope_violations",
}
#: The names the train's activities were registered under until S58-30d.
TRAIN_ACTIVITIES = {
    "load_train_config",
    "check_window",
    "create_release",
    "promote",
    "run_smoke",
    "soak",
    "request_approval",
    "promote_canary_step",
    "verify_prod",
    "finish_release",
    "confirm_auto_sync",
    "confirmer_auto_sync",  # lang: fr-ok (a recorded name, S34-02)
    "rollback",
    "mark_release",
    "apply_terraform",
    "train_stats",
}


def _names(workflows: list[object]) -> set[str]:
    from tranibor_orchestrator.extension_parts import workflow_name

    return {workflow_name(cls) for cls in workflows}


def test_the_extension_declares_no_workflow_and_none_of_the_train_s_activities() -> None:
    from tranibor_orchestrator.queues import activity_name

    assert NAME in worker_parts.declared_worker_parts()
    parts = provide_worker_parts()
    assert list(parts.workflows) == []
    assert {activity_name(a) for a in parts.activities} == SOURCE_CONTROL_ACTIVITIES
    assert dict(parts.queues) == dict.fromkeys(
        SOURCE_CONTROL_ACTIVITIES - {"collect_run_artifacts"}, "tracker"
    )
    assert parts.on_start is None, "no train is left for a starting worker to end"


def test_no_worker_registers_the_train() -> None:
    from tranibor_orchestrator.extension_parts import all_activities, all_workflows, extension_workflow_names
    from tranibor_orchestrator.queues import activity_name

    assert "ReleaseTrain" not in extension_workflow_names()
    assert "ReleaseTrain" not in _names(all_workflows())
    assert not TRAIN_ACTIVITIES & {activity_name(a) for a in all_activities()}


def test_the_train_s_code_and_histories_are_gone() -> None:
    assert importlib.util.find_spec("tranibor_software_delivery.train") is None
    assert not sorted(HISTORIES.glob("train-*.json")), "a `ReleaseTrain` history has no workflow to replay"
    # The interpreter's histories of a work item that met a train stay: they replay the step that hands it
    # over to a person.
    assert sorted(HISTORIES.glob("wi-train-*.json"))
