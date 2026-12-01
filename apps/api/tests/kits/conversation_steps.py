"""What the step, source and proposal tests of a discussion share (S63-52): the stream's parser and the
installed assistant, with a person who reads one project or the administrator who proposes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from httpx import AsyncClient
from tranibor_testkit.workflows import CORE_SIMPLE

from ..agent_scopes_kit import add_member
from ..test_agent_sessions import Upstream, _agent
from .assistant_launches import AUDIENCE, install, installation_id, set_groups
from .conversations import _open

ADMIN = "admin@northwind.dev"
PERSON = "reader@northwind.dev"


def events_of(text: str) -> list[tuple[str, str, dict[str, Any]]]:
    """`(id, event, data)` of a server-sent stream, in order."""
    found: list[tuple[str, str, dict[str, Any]]] = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in fields:
            found.append((fields.get("id", ""), fields["event"], json.loads(fields.get("data", "{}"))))
    return found


async def installed(client: AsyncClient, offline_root: Path) -> None:
    await install(client, offline_root)
    await _agent(client)


async def person(client: AsyncClient, project_slug: str = "billing-api") -> None:
    """A person who contributes to ONE project and holds no organisation right."""
    await add_member(client, PERSON, "contributor", project=project_slug)
    await set_groups(PERSON, [AUDIENCE])


async def about(email: str, scope: tuple[str, str | None] | None = None) -> str:
    await set_groups(email, [AUDIENCE])
    installation = await installation_id()
    if scope is None:
        return await _open("northwind", email, installation_id=installation)
    return await _open("northwind", email, installation_id=installation, scope=scope)


def tool_messages(upstream: Upstream) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [str(m["content"]) for m in last["messages"] if m["role"] == "tool"]


async def ready_with_ticket(
    client: AsyncClient, project: dict[str, Any], offline_root: Path
) -> dict[str, Any]:
    """The assistant installed, the project's workflow published, a work item filed; as the administrator."""
    await installed(client, offline_root)
    tracker = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflow",
        json={"yaml": yaml.safe_dump(yaml.safe_load(CORE_SIMPLE), sort_keys=False)},
    )
    assert published.status_code == 200, published.text
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Late supplier"}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


def pause(item: dict[str, Any]) -> dict[str, Any]:
    return {"work_item": item["tracker_key"], "action": "pause"}
