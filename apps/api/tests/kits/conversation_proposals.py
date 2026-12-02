"""The proposals' setting, shared by the tests of the discussion's proposals (S63-61, S63-62, S63-63)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from httpx import AsyncClient
from tranibor_testkit.workflows import CORE_SIMPLE

from ..test_agent_sessions import Upstream, _agent
from .assistant_launches import AUDIENCE, install, installation_id, set_groups
from .conversations import _open, _say

ME = "/api/v1/me/conversations"
ADMIN = "admin@northwind.dev"
MARKDOWN = "# Findings\n\nThe supplier is late twice."


async def _workflow(client: AsyncClient, project: dict[str, Any], attachments: dict[str, Any] | None) -> None:
    tracker = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    document = yaml.safe_load(CORE_SIMPLE)
    if attachments is not None:
        document["metadata"]["attachments"] = attachments
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflow", json={"yaml": yaml.safe_dump(document, sort_keys=False)}
    )
    assert published.status_code == 200, published.text


async def _ready(
    client: AsyncClient, project: dict[str, Any], offline: Path, attachments: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The assistant installed, the project's workflow published, a work item filed; as the administrator."""
    await install(client, offline)
    await _agent(client)
    await _workflow(client, project, attachments)
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Late supplier"}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _conversation(email: str = ADMIN) -> str:
    await set_groups(email, [AUDIENCE])
    return await _open("northwind", email, installation_id=await installation_id())


async def _propose(
    client: AsyncClient, upstream: Upstream, conversation: str, tool: str, arguments: dict[str, Any]
) -> list[dict[str, Any]]:
    upstream.model.call(tool, arguments).say("I proposed it; please confirm.")
    answer = await _say(client, conversation, "Please do that on the ticket.")
    assert answer.status_code == 200, answer.text
    return list((await client.get(f"{ME}/{conversation}/actions")).json()["items"])


INPUTS = {
    "type": "object",
    "properties": {
        "supplier": {"type": "string", "description": "Who is late"},
        "days": {"type": "integer", "default": 2},
    },
    "required": ["supplier"],
    "additionalProperties": False,
}
FORM = {"project": "billing-api", "workflow": "core-simple", "title": "Chase the supplier"}


async def _publish(client: AsyncClient, project: dict[str, Any], **metadata: Any) -> None:
    """The project's workflow republished with `metadata` added: a new version, the active one."""
    await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    document = yaml.safe_load(CORE_SIMPLE)
    document["metadata"].update(metadata)
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflow", json={"yaml": yaml.safe_dump(document, sort_keys=False)}
    )
    assert published.status_code == 200, published.text


async def _set_up(client: AsyncClient, project: dict[str, Any], offline: Path, **metadata: Any) -> None:
    """The assistant installed and a workflow with inputs published, as the administrator."""
    await install(client, offline)
    await _agent(client)
    await _publish(client, project, **({"inputs": INPUTS} | metadata))


async def _confirm(
    client: AsyncClient, conversation: str, action: dict[str, Any], body: dict[str, Any] | None = None
) -> Any:
    return await client.post(f"{ME}/{conversation}/actions/{action['id']}/confirm", json=body)
