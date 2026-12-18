"""A paused work item says why, by whom and when it was paused (S96-04, ADR 0308 §3).

The reason given with a pause was kept in the audit log alone: the board said "Paused" and nothing else. The
work item now carries `pause`, the latest `workitem.pause` of its audit log, on its own read and in a list;
it is left out while the work item is not paused.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ADMIN = "admin@northwind.dev"


@pytest.fixture
def temporal() -> Iterator[Any]:
    from tranibor_api.temporal import FakeTemporal, set_temporal

    fake = FakeTemporal()
    set_temporal(fake)
    yield fake
    set_temporal(None)


async def _started(client: AsyncClient, project: dict[str, Any], title: str) -> dict[str, Any]:
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": title, "start": False}
    )
    assert created.status_code == 201, created.text
    item: dict[str, Any] = created.json()
    started = await client.post(
        f"/api/v1/work-items/{item['id']}/actions", json={"action": "mark_agent_ready"}
    )
    assert started.status_code == 202, started.text
    return item


async def _act(client: AsyncClient, item: dict[str, Any], action: str, reason: str | None = None) -> None:
    body: dict[str, Any] = {"action": action}
    if reason is not None:
        body["reason"] = reason
    response = await client.post(f"/api/v1/work-items/{item['id']}/actions", json=body)
    assert response.status_code == 202, response.text


async def _read(client: AsyncClient, item: dict[str, Any]) -> dict[str, Any]:
    response = await client.get(f"/api/v1/work-items/{item['id']}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def _listed(client: AsyncClient, project: dict[str, Any]) -> dict[str, dict[str, Any]]:
    response = await client.get(f"/api/v1/projects/{project['id']}/work-items")
    assert response.status_code == 200, response.text
    return {entry["id"]: entry for entry in response.json()["items"]}


async def test_a_paused_work_item_carries_the_latest_pause_reason_who_and_when(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    held = await _started(client, project, "Wire the billing export")
    moving = await _started(client, project, "Write the release notes")

    await _act(client, held, "pause", "waiting for the finance team's answer")
    await _act(client, held, "resume")
    await _act(client, held, "pause", "held until PROJ-12 is merged")

    pause = (await _read(client, held))["pause"]
    assert pause["reason"] == "held until PROJ-12 is merged", "the latest pause, not the first"
    assert pause["by"] == ADMIN
    assert pause["at"]
    listed = await _listed(client, project)
    assert listed[held["id"]]["pause"] == pause, "a list reads the same pause as the work item's own read"
    assert "pause" not in listed[moving["id"]], "a work item that is not paused carries no pause"


async def test_a_pause_without_a_reason_still_says_who_and_when_and_a_resume_clears_it(
    client: AsyncClient, project: dict[str, Any], temporal: Any
) -> None:
    item = await _started(client, project, "Rotate the signing key")

    await _act(client, item, "pause")
    pause = (await _read(client, item))["pause"]
    assert pause["reason"] is None and pause["by"] == ADMIN and pause["at"]

    await _act(client, item, "resume")
    assert "pause" not in await _read(client, item), "a resumed work item carries no pause any more"
