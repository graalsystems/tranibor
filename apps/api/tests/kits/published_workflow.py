"""A project with the internal tracker and the simple core workflow published."""

from __future__ import annotations

from typing import Any

import yaml
from httpx import AsyncClient
from tranibor_testkit.workflows import CORE_SIMPLE


async def publish_simple_workflow(client: AsyncClient, project: dict[str, Any]) -> None:
    tracker = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflow",
        json={"yaml": yaml.safe_dump(yaml.safe_load(CORE_SIMPLE), sort_keys=False)},
    )
    assert published.status_code == 200, published.text
