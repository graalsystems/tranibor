# SPDX-License-Identifier: Apache-2.0
"""A work item that boarded its release train before the platform was upgraded (ADR 0302, S58-30c).

Since the removal the interpreter hands a `via: release_train` step to a person, and no worker registers the
boarding's activity. A train still drains, and its work items still wait for it: `boarded_before_removal`
plays the worker of before, until `Upgrade.now()`:

- it registers `signal_train` as it was, beside the plugin's activities;
- it answers `False` to the markers `RELEASE_TRAIN_REMOVED` names, as their replay does on a history recorded
  before them. Nothing is recorded for them, so the history that results is an upgraded one."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from temporalio import activity

PLUGIN = "boarding-before-the-removal"


@activity.defn(name="signal_train")
async def signal_train(payload: dict[str, Any]) -> dict[str, Any]:
    """The activity the plugin registered until S58-30c: it starts the environment's train with the work
    item on board."""
    from tranibor_core.temporal_connection import organisation_scope
    from tranibor_orchestrator.activities.base import db, load_work_item, project_bundle
    from tranibor_orchestrator.train_client import signal_workflow

    async with db() as session:
        bundle = await project_bundle(session, payload["project_id"])
        item = await load_work_item(session, payload["work_item_id"])
        documents = item.documents or {}
        with organisation_scope(bundle.project.org_id):
            await signal_workflow(
                f"train-{bundle.slug}-{payload['env']}",
                "merged",
                {
                    "work_item_key": item.tracker_key,
                    "title": item.title,
                    "infra_pr_url": documents.get("infra_pr_url"),
                    "labels": list(documents.get("labels") or []),
                    "start_payload": {"project_slug": bundle.slug, "env": payload["env"]},
                },
                start="ReleaseTrain",
            )
    return {"signalled": True}


class Upgrade:
    """When the workers change: before, the removal's markers are unknown."""

    def __init__(self) -> None:
        self.done = False

    def now(self) -> None:
        self.done = True


class _WorkflowBefore:
    """`temporalio.workflow` for the interpreter's train step, with the removal's markers unanswered."""

    def __init__(self, real: Any, upgrade: Upgrade) -> None:
        self._real, self._upgrade = real, upgrade

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)

    def patched(self, marker: str) -> bool:
        from tranibor_orchestrator.workflows.interpreter import RELEASE_TRAIN_REMOVED

        if marker.startswith(RELEASE_TRAIN_REMOVED) and not self._upgrade.done:
            return False
        return bool(self._real.patched(marker))


@pytest.fixture
def boarded_before_removal(monkeypatch: pytest.MonkeyPatch) -> Iterator[Upgrade]:
    from tranibor_core import worker_parts
    from tranibor_orchestrator.workflows.interpreter_parts import trains

    upgrade = Upgrade()
    monkeypatch.setattr(trains, "workflow", _WorkflowBefore(trains.workflow, upgrade))
    worker_parts.declare_worker_parts(PLUGIN, lambda: worker_parts.WorkerParts(activities=[signal_train]))
    try:
        yield upgrade
    finally:
        worker_parts.forget(PLUGIN)


__all__ = ["Upgrade", "boarded_before_removal"]
