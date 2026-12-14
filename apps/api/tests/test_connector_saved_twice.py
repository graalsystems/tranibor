"""Two first saves of one connector at once (a double click): both find no row, one creates it."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient


async def test_the_save_that_lost_the_race_writes_the_row_the_other_created(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.routers import connectors

    url = f"/api/v1/projects/{project['id']}/connectors/notify"
    first = await client.put(url, json={"type": "slack", "config": {"channel": "#one"}})
    assert first.status_code == 200, first.text

    found = connectors._found
    asked: list[str] = []

    async def _blind_once(session: Any, project_id: str, kind: str) -> Any:
        """The read of a save that started before the other one committed."""
        asked.append(kind)
        return None if len(asked) == 1 else await found(session, project_id, kind)

    monkeypatch.setattr(connectors, "_found", _blind_once)
    second = await client.put(url, json={"type": "slack", "config": {"channel": "#two"}})
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["config"] == {"channel": "#two"}
