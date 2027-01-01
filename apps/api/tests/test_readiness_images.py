# SPDX-License-Identifier: Apache-2.0
"""S112-36 — a workflow that takes images, with a step whose model reads none: said at readiness.

A warning (`check`), never a `todo`: the run still goes, its agent is given the photo as a file only.
"""

from __future__ import annotations

from typing import Any

import pytest
import yaml
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio

ITEM = "model_images"

WORKFLOW = """
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: look-at-it
  version: 1
  attachments: {accept: [ACCEPT]}
initial: ready
states:
  ready: {display: Ready, kind: wait}
  seen: {display: Seen, terminal: true}
actors:
  looker: {type: agent, role: deliver, model: MODEL}
transitions:
  - id: t-look
    from: ready
    to: seen
    by: looker
    INPUTS
    outputs: [said]
    gates: [outputs_present]
    on_fail: {to: ready, max_attempts: 1, escalate_to: ready}
"""


async def _project(client: AsyncClient) -> dict[str, Any]:
    """A project born of no template: the core publishes `default-request` as its active workflow."""
    created = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "dev", "name": "Development", "config": {"slug": "dev", "org": "northwind"}},
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _readiness(client: AsyncClient, project_id: str) -> dict[str, Any]:
    response = await client.get(f"/api/v1/projects/{project_id}/readiness")
    assert response.status_code == 200, response.text
    return dict(response.json())


async def _workflow(
    project_id: str, *, accept: str = "jpeg", model: str = "profile:standard", inputs: bool = True
) -> None:
    """The project's only active workflow, written straight to its row."""
    from sqlalchemy import select
    from tranibor_api.db.models import WorkflowDef
    from tranibor_api.db.session import session_scope

    text = WORKFLOW.replace("ACCEPT", accept).replace("MODEL", model)
    spec = yaml.safe_load(text.replace("INPUTS", "inputs: [attachments]" if inputs else "inputs: []"))
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(WorkflowDef).where(
                    WorkflowDef.project_id == project_id, WorkflowDef.is_active.is_(True)
                )
            )
        ).scalar_one()
        row.name, row.json_doc, row.yaml = "look-at-it", spec, yaml.safe_dump(spec)


async def _catalogue(model: str = "platform/standard", **facts: Any) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(ModelCatalogueRow(org_id=org.id, model_name=model, gateway_facts=facts))


def _item(body: dict[str, Any]) -> dict[str, Any] | None:
    return next((item for item in body["items"] if item["id"] == ITEM), None)


@pytest.mark.parametrize("model", ["profile:standard", "profile:by_size", "platform/standard"])
async def test_a_step_whose_model_reads_no_image_is_a_warning(
    model: str, client: AsyncClient, admin: str
) -> None:
    project = await _project(client)
    await _workflow(project["id"], model=model)
    await _catalogue(supports_vision=False, input_modalities=["text"])
    await _catalogue("platform/strong", supports_vision=True)
    body = await _readiness(client, project["id"])
    item = _item(body)
    assert item is not None and item["state"] == "check", item
    assert "`look-at-it`" in item["detail"] and "`platform/standard`" in item["detail"]
    assert "platform/strong" not in item["detail"]
    assert ITEM not in {i["id"] for i in body["items"] if i["state"] == "todo"}


@pytest.mark.parametrize(
    ("facts", "shape"),
    [
        ({"supports_vision": True}, {}),
        ({"input_modalities": ["text", "image"]}, {}),
        ({"supports_vision": False}, {"accept": "pdf"}),
        ({"supports_vision": False}, {"inputs": False}),
        (None, {}),
    ],
    ids=["vision", "modalities", "takes-no-image", "step-reads-none", "model-not-in-the-catalogue"],
)
async def test_nothing_is_said_otherwise(
    facts: dict[str, Any] | None, shape: dict[str, Any], client: AsyncClient, admin: str
) -> None:
    project = await _project(client)
    await _workflow(project["id"], **shape)
    if facts is not None:
        await _catalogue(**facts)
    assert _item(await _readiness(client, project["id"])) is None
