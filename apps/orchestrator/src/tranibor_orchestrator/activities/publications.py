# SPDX-License-Identifier: Apache-2.0
"""The outputs a workflow publishes to an audience once a step is accepted (S95-12, ADR 0295 §14).

Who acts, what is refused and what makes it happen once are `services.workflow_publications`'; here is only
the call: one activity for one output, so an output that fails does not hold the others."""

from __future__ import annotations

from typing import Any

from temporalio import activity
from tranibor_api.object_store import object_store
from tranibor_api.services.workflow_publications import (
    Step,
    publication_failed,
    publish_output,
    versions_now,
)
from tranibor_contracts import Publication
from tranibor_contracts.open_lists import STORED

from .base import db, load_work_item


async def _step(session: Any, payload: dict[str, Any]) -> Step:
    item = await load_work_item(session, payload["work_item_id"])
    return Step(
        work_item_id=item.id,
        workflow=payload["workflow"],
        workflow_version=payload.get("workflow_version"),
        transition=payload["transition"],
        key=payload["key"],
        run_id=payload.get("run_id"),
        version=payload.get("version"),
    )


def _publication(payload: dict[str, Any]) -> Publication:
    return Publication.model_validate(payload["publication"], context={STORED: True})


async def versions_approved(work_item_id: str, transition: Any) -> dict[str, int]:
    """What the local mode's approver approves: the versions the transition publishes, as the API reads them
    when a person decides."""
    async with db() as session:
        return await versions_now(session, work_item_id, transition.publish or {})


@activity.defn(name="publish_step_output")
async def publish_step_output(payload: dict[str, Any]) -> dict[str, Any]:
    """Publish the accepted version of one output to the audiences its transition names, for a person. What is
    refused is told on the ticket and is an answer, not an error; run again, it changes nothing."""
    async with db() as session:
        step = await _step(session, payload)
        return await publish_output(session, object_store(), step, payload["name"], _publication(payload))


@activity.defn(name="record_output_not_published")
async def record_output_not_published(payload: dict[str, Any]) -> None:
    """Tell the ticket that `publish_step_output` failed for good, once for the step."""
    async with db() as session:
        step = await _step(session, payload)
        await publication_failed(
            session, step, payload["name"], _publication(payload), str(payload.get("error") or "")
        )
