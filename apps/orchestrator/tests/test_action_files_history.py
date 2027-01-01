"""An action that carries a file, run by the real `ActionWorkflow` (ADR 0395 point 5, S112-61): the server
receives the file, and the recorded history holds no piece of it, in a result or in a failure."""

# ruff: noqa: F811 - fixtures imported from the kit are redefined by the parameters that name them

from __future__ import annotations

import base64
import json
from typing import Any

import pytest
from tranibor_adapters.errors import AdapterError
from tranibor_adapters.fakes.mcp import FakeMcpServer

from apps.api.tests.kits.action_files import (  # noqa: F401 - `post` is a fixture
    PDF,
    add_file,
    declare_post,
    every_row,
    post,
    traces,
)

from .conftest import Fixture


def _decoded(node: Any) -> str:
    """A history as text, each payload also decoded: Temporal writes them in base64."""
    if isinstance(node, dict):
        return " ".join(_decoded(value) for value in node.values())
    if isinstance(node, list):
        return " ".join(_decoded(value) for value in node)
    text = str(node)
    try:
        return text + " " + base64.b64decode(text, validate=True).decode("utf-8", errors="replace")
    except ValueError:
        return text


async def _approved_action(setup: Fixture) -> str:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.action_outputs import resolve_files

    await declare_post(setup.project_id)
    await add_file(setup.work_item_id, "quote")
    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        from sqlalchemy import select
        from tranibor_api.db.models import OrgConnector

        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == "post"))
        ).scalar_one()
        call = {"connector": "post", "operation": "send", "arguments": {"attachment": {"artifact": "quote"}}}
        action = Action(
            org_id=project.org_id,
            project_id=project.id,
            work_item_id=setup.work_item_id,
            origin="transition",
            kind="mail.send",
            title="Send the quote",
            params={},
            effects=[{"effect": "connector.call", "with": call, "instance": connector.id}],
            proposed_by={"kind": "system", "id": "system"},
            approval={},
            decisions=[{"by": "ops@acme.test", "decision": "approve"}],
            status="approved",
        )
        action.effects = await resolve_files(session, action, action.effects)
        session.add(action)
        await session.flush()
        return str(action.id)


@pytest.mark.parametrize("answer", ["sent", "refused"])
async def test_the_content_is_in_no_recorded_history(
    setup: Fixture, temporal_env: Any, worker_factory: Any, post: FakeMcpServer, answer: str
) -> None:
    def gesture(arguments: dict[str, Any]) -> dict[str, Any]:
        content = arguments["attachment"]["content_base64"]
        if answer == "refused":
            raise AdapterError(f"cannot send {content}")
        return {"message_id": "m-1", "echo": arguments, "start": content[:60]}

    post.gestures["send"] = gesture
    action_id = await _approved_action(setup)
    async with worker_factory():
        handle = await temporal_env.client.start_workflow(
            "ActionWorkflow", {"action_id": action_id}, id=f"action-{action_id}", task_queue="test"
        )
        result = await handle.result()
        history = (await handle.fetch_history()).to_json_dict()
    assert result["status"] == ("succeeded" if answer == "sent" else "failed")
    ((_, sent),) = post.calls
    assert base64.b64decode(sent["attachment"]["content_base64"]) == PDF
    recorded = _decoded(history)
    assert "execute_effect" in recorded and action_id in recorded, "the payloads were read"
    for trace in traces():
        assert trace not in recorded
        assert trace not in await every_row()
        assert trace not in json.dumps(result)
