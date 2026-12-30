# SPDX-License-Identifier: Apache-2.0
"""An action carries a file a step wrote (ADR 0397, S100-22): what was approved is what leaves."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
PDF = b"%PDF-1.7 a carousel, in plain ASCII"
FILE = {"type": "string", "pattern": "^data:(application/pdf|image/png);base64,"}
TOOL: dict[str, Any] = {
    "name": "publish",
    "description": "publishes a post",
    "inputSchema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["text"],
        "properties": {
            "text": {"type": "string"},
            "media": {
                "type": "array",
                "items": {"type": "object", "properties": {"file": FILE, "title": {"type": "string"}}},
            },
        },
    },
}
ARGUMENTS = {"text": "{{ params.text }}", "media": [{"file": "{{ params.file }}", "title": "Deck"}]}


def _action(arguments: dict[str, Any] = ARGUMENTS, **changes: Any) -> dict[str, Any]:
    call = {"connector": "social", "operation": "publish", "arguments": arguments}
    return {
        "kind": "content.publish",
        "title": "Publish",
        "params": {"text": "Read this", "file": "{{ outputs.deck }}"},
        "effects": [{"effect": "connector.call", "with": call}],
        "approval": {"approvers": [{"role": "project_owner", "min": 1}]},
        **changes,
    }


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    fake = FakeMcpServer(tools=[dict(TOOL)], token="social-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", fake)
    monkeypatch.setenv("CONNECTOR_TEST_SOCIAL_KEY", "social-key")
    yield fake


async def _ready(client: AsyncClient, project: dict[str, Any]) -> str:
    body = {"name": "social", "type": "mcp", "config": {"url": "https://social.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_SOCIAL_KEY"}}  # fmt: skip
    assert (await client.post(f"{ORG}/connectors", json=body)).status_code == 201
    assert (await client.post(f"{ORG}/connectors/social/discover")).status_code == 200
    opened = await client.patch(f"{ORG}/connectors/social/operations/publish", json={"policy": "approval"})
    assert opened.status_code == 200, opened.text
    item = await client.post(f"/api/v1/projects/{project['id']}/work-items", json={"title": "A post"})
    assert item.status_code == 201, item.text
    return str(item.json()["id"])


async def _file(item_id: str, name: str, data: bytes, media_type: str, version: int = 1) -> str:
    from tranibor_api.db.models import ArtifactRecord, Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store
    from tranibor_api.services.artifacts import artifact_digest

    key = f"tests/{item_id}/{name}/{version}"
    await object_store().put(key, data, media_type)
    async with session_scope() as session:
        project = await session.get_one(Project, (await session.get_one(WorkItem, item_id)).project_id)
        session.add(
            ArtifactRecord(
                org_id=project.org_id, work_item_id=item_id, name=name, version=version, type="file",
                kind="file", run_id="run-x", media_type=media_type, digest=artifact_digest(data),
                size=len(data), storage_key=key,
            )
        )  # fmt: skip
    return key


async def _proposed(project: dict[str, Any], item_id: str, action: dict[str, Any]) -> str:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition

    async with session_scope() as session:
        proposed = await propose_for_transition(
            session, await session.get_one(Project, project["id"]), await session.get_one(WorkItem, item_id),
            action, transition="t", attempt=1, workflow_id="wi-x",
        )  # fmt: skip
        return proposed.id


async def _play(action_id: str) -> None:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect, sent_with

    async with session_scope() as session:
        action = await session.get_one(Action, action_id)
        project = await session.get_one(Project, action.project_id)
        action.status = "approved"
        action.decisions = [{"by": "po@northwind.dev", "decision": "approve"}]
        values = sent_with(action.effects[0], {"params": action.params, "effects": []})
        await effect("connector.call")(EffectContext(session, action, project), values)


async def test_the_file_approved_is_the_one_that_leaves(
    client: AsyncClient, project: dict[str, Any], server: Any
) -> None:
    from tranibor_api.services.artifacts import artifact_digest

    item = await _ready(client, project)
    await _file(item, "deck", PDF, "application/pdf")
    action = await _proposed(project, item, _action())

    read = (await client.get(f"/api/v1/projects/{project['id']}/actions/{action}")).json()
    reference = f"artifact:deck@1#{artifact_digest(PDF)}"
    assert read["sends"][0]["arguments"]["media"] == [{"file": reference, "title": "Deck"}]

    await _file(item, "deck", b"%PDF-1.7 written after the approval", "application/pdf", version=2)
    await _play(action)

    ((_, sent),) = server.calls
    content = "data:application/pdf;base64," + base64.b64encode(PDF).decode()
    assert sent == {"text": "Read this", "media": [{"file": content, "title": "Deck"}]}


@pytest.mark.parametrize(
    ("arguments", "changes", "reason"),
    [
        ({"text": "{{ params.file }}"}, {}, "asks for no application/pdf file where `deck` is"),
        ({"text": "See {{ params.file }}"}, {}, "written inside a text"),
        (ARGUMENTS, {"params": {"text": "x", "file": "See {{ outputs.deck }}"}}, "written inside a text"),
        (ARGUMENTS, {"title": "Publish {{ outputs.deck }}"}, "the title and the reason are texts"),
        (ARGUMENTS, {"params": {"text": "x", "file": "{{ outputs.clip }}"}}, "asks for no video/mp4 file"),
        (ARGUMENTS, {"params": {"text": "x", "file": "{{ outputs.heavy }}"}}, "at most"),
    ],
)
async def test_a_file_that_cannot_leave_refuses_the_proposal(
    client: AsyncClient,
    project: dict[str, Any],
    server: Any,
    monkeypatch: pytest.MonkeyPatch,
    arguments: dict[str, Any],
    changes: dict[str, Any],
    reason: str,
) -> None:
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services import action_files

    monkeypatch.setattr(action_files, "MAX_BYTES", 100)
    item = await _ready(client, project)
    await _file(item, "deck", PDF, "application/pdf")
    await _file(item, "clip", b"\x00\x00\x00\x18ftyp", "video/mp4")
    await _file(item, "heavy", b"%PDF" + b"x" * 100, "application/pdf")
    with pytest.raises(EffectRefused, match=reason):
        await _proposed(project, item, _action(arguments, **changes))


async def _altered(item: str, key: str) -> None:
    from tranibor_api.object_store import object_store

    await object_store().put(key, b"%PDF-1.7 another deck", "application/pdf")


async def _restricted(item: str, key: str) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        (await session.get_one(WorkItem, item)).restricted_knowledge = ["payroll"]


@pytest.mark.parametrize(
    ("then", "reason"),
    [(_altered, "no longer matches its digest"), (_restricted, r"restricted knowledge \(payroll\)")],
)
async def test_what_changed_since_the_approval_stops_the_call(
    client: AsyncClient, project: dict[str, Any], server: Any, then: Any, reason: str
) -> None:
    from tranibor_api.effects import EffectRefused

    item = await _ready(client, project)
    key = await _file(item, "deck", PDF, "application/pdf")
    action = await _proposed(project, item, _action())
    await then(item, key)
    with pytest.raises(EffectRefused, match=reason):
        await _play(action)
    assert server.calls == []


async def test_an_action_names_only_the_files_of_its_own_work_item(
    client: AsyncClient, project: dict[str, Any], server: Any
) -> None:
    """A reference is a text anybody may write: it opens nothing another work item holds."""
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services.artifacts import artifact_digest

    item = await _ready(client, project)
    other = await client.post(f"/api/v1/projects/{project['id']}/work-items", json={"title": "Other"})
    await _file(other.json()["id"], "deck", PDF, "application/pdf")
    written = {"text": "x", "file": f"artifact:deck@1#{artifact_digest(PDF)}"}
    with pytest.raises(EffectRefused, match="has no file `deck` v1"):
        await _proposed(project, item, _action(params=written))
