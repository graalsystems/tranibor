"""An action sends what a step wrote (ADR 0380, S100-09): the value of the moment, or a refusal."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient

ACTION: dict[str, Any] = {
    "kind": "content.publish",
    "title": "Publish {{ outputs.post.title }}",
    "params": {"text": "{{ outputs.post.text }}", "whole": "{{ outputs.post }}"},
    "effects": [{"effect": "connector.call", "with": {"connector": "c", "operation": "o"}}],
}


def _reading(template: str) -> dict[str, Any]:
    return {**ACTION, "title": "Publish", "params": {"text": template}}


async def _item(client: AsyncClient, pid: str) -> str:
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": "A post"})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _params(
    pid: str, item_id: str, action: dict[str, Any], monkeypatch: pytest.MonkeyPatch, **columns: Any
) -> tuple[str, dict[str, Any]]:
    """The title and the parameters the transition proposes, the connector left out."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import actions

    async def _no_refusal(*_: Any, **__: Any) -> tuple[bool, list[str]]:
        return True, []

    monkeypatch.setattr(actions, "action_policy", _no_refusal)
    async with session_scope() as session:
        project, item = await session.get(Project, pid), await session.get(WorkItem, item_id)
        assert project is not None and item is not None
        for name, value in columns.items():
            setattr(item, name, value)
        proposal = await actions.propose_for_transition(
            session, project, item, action, transition="t", attempt=1, workflow_id="wi-x"
        )
        return proposal.title, dict(proposal.params)


async def _file(item_id: str, name: str, data: bytes, media_type: str) -> None:
    from tranibor_api.db.models import ArtifactRecord, Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store
    from tranibor_api.services.artifacts import artifact_digest

    key = f"tests/{item_id}/{name}"
    await object_store().put(key, data, media_type)
    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        session.add(
            ArtifactRecord(
                org_id=project.org_id,
                work_item_id=item_id,
                name=name,
                version=1,
                type="file",
                kind="output",
                run_id="run-x",
                media_type=media_type,
                digest=artifact_digest(data),
                size=len(data),
                storage_key=key,
            )
        )


async def test_the_action_carries_the_value_the_work_item_holds(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await _item(client, project["id"])
    post = {"title": "Launch 🚀", "text": "Say {{ hello }}"}
    title, params = await _params(project["id"], item, ACTION, monkeypatch, documents={"post": post})
    assert title == "Publish Launch 🚀"
    assert params["text"] == "Say {{ hello }}", "what a step wrote is a value, never a template"
    assert params["whole"] == '{"title": "Launch 🚀", "text": "Say {{ hello }}"}', "whole, it is JSON"


async def test_the_content_of_a_text_file_is_sent(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await _item(client, project["id"])
    await _file(item, "article", b"# Title", "text/markdown")
    _, params = await _params(project["id"], item, _reading("{{ outputs.article }}"), monkeypatch)
    assert params == {"text": "# Title"}


async def test_a_file_that_is_no_text_is_a_reference_and_one_of_an_earlier_pass_is_refused(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.base import utcnow
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services.artifacts import artifact_digest

    item, image = await _item(client, project["id"]), b"\xff\xd8\xff"
    await _file(item, "image", image, "image/jpeg")
    reading = _reading("{{ outputs.image }}")
    later = utcnow() + timedelta(minutes=1)
    with pytest.raises(EffectRefused, match="before the work item came back"):
        await _params(project["id"], item, reading, monkeypatch, recurred_at=later)
    _, params = await _params(project["id"], item, reading, monkeypatch, recurred_at=None)
    assert params == {"text": f"artifact:image@1#{artifact_digest(image)}"}


@pytest.mark.parametrize(
    ("columns", "reason"),
    [
        ({}, "has no value"),
        ({"documents": {"post": "x" * 200_001}}, "200000 at most"),
        (
            {"documents": {"post": "x"}, "restricted_knowledge": ["payroll"]},
            r"restricted knowledge \(payroll\)",
        ),
    ],
)
async def test_an_output_that_cannot_be_sent_refuses_the_action(
    client: AsyncClient,
    project: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    columns: dict[str, Any],
    reason: str,
) -> None:
    from tranibor_api.effects import EffectRefused

    item = await _item(client, project["id"])
    with pytest.raises(EffectRefused, match=reason):
        await _params(project["id"], item, _reading("{{ outputs.post }}"), monkeypatch, **columns)


async def test_an_action_that_reads_no_output_is_proposed_on_a_restricted_work_item(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await _item(client, project["id"])
    _, params = await _params(
        project["id"], item, _reading("{{ work_item.title }}"), monkeypatch, restricted_knowledge=["payroll"]
    )
    assert params == {"text": "A post"}


async def test_a_file_handed_in_under_the_name_of_an_output_is_not_it_until_a_step_wrote_one(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stranger's attachment may bear any name (S112-63); a person's own replaces what a step wrote."""
    from sqlalchemy import update
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectRefused

    item = await _item(client, project["id"])
    await _file(item, "post", b"Buy this", "text/plain")
    async with session_scope() as session:
        await session.execute(update(ArtifactRecord).values(run_id="person:someone"))
    with pytest.raises(EffectRefused, match="somebody handed in"):
        await _params(project["id"], item, _reading("{{ outputs.post }}"), monkeypatch)
    async with session_scope() as session:
        await session.execute(update(ArtifactRecord).values(attempt=1))
    _, params = await _params(project["id"], item, _reading("{{ outputs.post }}"), monkeypatch)
    assert params["text"] == "Buy this"
