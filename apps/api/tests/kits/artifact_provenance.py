"""A discussion that writes an artifact, turn by turn, and the revisions it leaves (ADR 0295)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeObjectStore

from ..test_agent_sessions import Upstream
from .ask_sources import _told
from .conversations import ME

API = "/api/v1"
NOTE = {"name": "Note", "layout": "document", "content": "# Note\n\nFirst.\n"}


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_exports

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_exports.CACHE.clear()
    yield fake
    use_object_store(None)
    artifact_exports.CACHE.clear()


async def _open(client: AsyncClient) -> str:
    opened = await client.post(ME, json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"
    return str(opened.json()["id"])


async def _turn(
    client: AsyncClient,
    upstream: Upstream,
    conversation: str,
    *calls: tuple[str, dict[str, Any]],
    files: list[str] | None = None,
) -> list[str]:
    """One turn: the model makes `calls`, then answers; what each call told it."""
    script = upstream.model
    for tool, arguments in calls:
        script = script.call(tool, arguments)
    script.say(f"Done after {len(calls)} calls.")
    body: dict[str, Any] = {"input": "Go"}
    if files is not None:
        body["files"] = files
    said = await client.post(f"{ME}/{conversation}/messages", json=body)
    assert said.status_code == 200, said.text
    return _told(upstream)[-len(calls) :] if calls else []


async def _artifact(client: AsyncClient, conversation: str) -> str:
    listed = await client.get(f"{API}/me/artifacts", params={"conversation": conversation})
    assert listed.status_code == 200, listed.text
    (head,) = listed.json()["items"]
    return str(head["id"])


async def _version(client: AsyncClient, artifact: str, version: int) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}/versions/{version}")
    assert read.status_code == 200, read.text
    return dict(read.json())
