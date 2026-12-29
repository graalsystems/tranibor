# SPDX-License-Identifier: Apache-2.0
"""What the tests of an action that leaves at a date share: a connector that answers only as its
approver, an action a contributor proposed on it, a work item and an archived project."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from tranibor_adapters.fakes.oauth_provider import FakeOAuthProvider

from .connected_accounts import _consent, _consent_config
from .human_actor import _member, _session

ORG = "/api/v1/orgs/northwind"
CALL = {"connector": "fournisseur", "operation": "suivi_commande", "arguments": {"numero": "42"}}
DEV = "dev@northwind.dev"


async def _declared(client: AsyncClient, provider: FakeOAuthProvider) -> None:
    """The connector, discovered with the administrator's own account, which is then disconnected."""
    config = _consent_config() | {"identity_modes": ["user_consent"]}
    created = await client.post(
        f"{ORG}/connectors", json={"name": "fournisseur", "type": "mcp", "config": config}
    )
    assert created.status_code == 201, created.text
    await _consent(client, provider, [])
    assert (await client.post(f"{ORG}/connectors/fournisseur/discover")).status_code == 200
    opened = await client.patch(
        f"{ORG}/connectors/fournisseur/operations/suivi_commande", json={"policy": "allowed"}
    )
    assert opened.status_code == 200, opened.text
    gone = await client.delete("/api/v1/me/connected-accounts/fournisseur", params={"org": "northwind"})
    assert gone.status_code in {200, 204}, gone.text


async def _proposed(client: AsyncClient, app: Any, pid: str, **extra: Any) -> dict[str, Any]:
    await _member(client, DEV, "contributor", [])
    dev = await _session(app, DEV)
    try:
        body = {"kind": "post", "title": "Post", "effects": [{"effect": "connector.call", "with": CALL}]}
        response = await dev.post(f"/api/v1/projects/{pid}/actions", json=body | extra)
        assert response.status_code == 201, response.text
        return dict(response.json())
    finally:
        await dev.aclose()


async def _item(client: AsyncClient, pid: str) -> str:
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": "A post"})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _archive(pid: str) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, pid)
        assert project is not None
        project.status = "archived"
