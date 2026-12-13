"""What the tests of knowledge sources share (S33-04, ADR 0051): a base with its SharePoint source, and a
sync of it."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

BASE = "/api/v1/orgs/northwind/knowledge"


async def sharepoint(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, mode: str = "index"
) -> dict[str, Any]:
    """An `index` base, a `documents` connector (Sites.Selected app), and a SharePoint source."""
    monkeypatch.setenv("CONNECTOR_KB_GRAPH_SECRET", "s3cret")
    created = await client.post(BASE, json={"slug": "framework", "name": "Framework", "serving_mode": mode})
    assert created.status_code == 201, created.text
    connector = await client.post(
        "/api/v1/orgs/northwind/connectors",
        json={
            "name": "sharepoint",
            "kind": "documents",
            "type": "sharepoint",
            "config": {"tenant_id": "acme", "client_id": "tranibor-kb"},
            "secret_refs": {"client_secret": "env:CONNECTOR_KB_GRAPH_SECRET"},
        },
    )
    assert connector.status_code == 201, connector.text
    source = await client.post(
        f"{BASE}/framework/sources",
        json={"kind": "sharepoint", "name": "Architecture site", "connector": "sharepoint",
              "config": {"site_id": "acme.sharepoint.com,1,2", "folder": "Policies"}, "interval_minutes": 30},
    )  # fmt: skip
    assert source.status_code == 201, source.text
    return dict(source.json())


async def sync(source_id: str) -> dict[str, Any]:
    from tranibor_api.knowledge.sync import sync_source

    return await sync_source("northwind", source_id)
