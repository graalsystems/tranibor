"""S112-36 — the stage says what its model reads, only for a work item that has an image.

`ModelRef.input_modalities` is what lets the runner put a photo in the model's message. A runner built
before the field refuses one it does not know, so it is written for a step that reads `attachments`, on a
work item that holds an image, with a model that reads images, and for nothing else.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_core.domain import GatewayModel

from .conftest import Fixture

pytestmark = pytest.mark.asyncio

STANDARD = "platform/standard"


async def _hand(setup: Fixture, type_: str, name: str) -> None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import StoredInput, record_input_file

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        stored = StoredInput(name=name, type=type_, digest="sha256:" + "a" * 64, size=3, key="k", url="u")
        project = await session.get(Project, item.project_id)
        assert project is not None
        await record_input_file(session, org_id=project.org_id, item=item, stored=stored, person="someone")


def _gateway(monkeypatch: pytest.MonkeyPatch, **facts: Any) -> None:
    from tranibor_orchestrator.activities import stage

    async def catalogue(bundle: Any) -> list[GatewayModel]:
        return [GatewayModel(model_name=STANDARD, litellm_model="anthropic/claude-sonnet-5", **facts)]

    monkeypatch.setattr(stage, "_gateway_catalogue", catalogue)


async def _model(setup: Fixture, inputs: list[str]) -> dict[str, Any]:
    from tranibor_orchestrator.activities import stage

    prepared = await stage.prepare_stage(
        {
            "project_id": setup.project_id,
            "work_item_id": setup.work_item_id,
            "transition_id": "t-implement",
            "role": "implement",
            "actor": "dev",
            "from_state": "ready",
            "to_state": "in_progress",
            "attempt": 1,
            "inputs": inputs,
        }
    )
    return dict(prepared["stage_input"]["model"])


@pytest.mark.parametrize("facts", [{"supports_vision": True}, {"input_modalities": ["text", "image"]}])
async def test_a_work_item_with_an_image_tells_the_runner_its_model_reads_images(
    facts: dict[str, Any], setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    _gateway(monkeypatch, **facts)
    await _hand(setup, "jpeg", "photo.jpg")
    assert "image" in (await _model(setup, ["attachments"]))["input_modalities"]


@pytest.mark.parametrize(
    ("type_", "inputs", "vision"),
    [
        ("pdf", ["attachments"], True),
        ("jpeg", [], True),
        ("jpeg", ["attachments"], False),
        (None, ["attachments"], True),
    ],
    ids=["no-image", "step-reads-no-attachment", "model-reads-no-image", "nothing-handed"],
)
async def test_the_field_is_not_written_otherwise(
    type_: str | None,
    inputs: list[str],
    vision: bool,
    setup: Fixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _gateway(monkeypatch, supports_vision=vision)
    if type_:
        await _hand(setup, type_, f"file.{type_}")
    assert "input_modalities" not in await _model(setup, inputs)


async def test_the_organisations_catalogue_has_the_last_word(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What the catalogue last read from the gateway, as a discussion reads it (`reads_images`)."""
    from sqlalchemy import select
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    _gateway(monkeypatch)
    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization))).scalars().first()
        assert org is not None
        session.add(
            ModelCatalogueRow(
                org_id=org.id,
                model_name=STANDARD,
                gateway_facts={"supports_vision": True},
                input_per_1k_override=0.001,
                output_per_1k_override=0.002,
            )
        )
    await _hand(setup, "png", "shot.png")
    assert "image" in (await _model(setup, ["attachments"]))["input_modalities"]
