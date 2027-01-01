"""The fake directory under a policy, and an action played as its delivery would (S112-66)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.entra import FakeEntra

    fake = FakeEntra()
    monkeypatch.setattr(tranibor_adapters, "FAKE_ENTRA", fake)
    monkeypatch.setenv("CONNECTOR_ENTRA_CLIENT_SECRET", "connector-secret")
    yield fake


async def _directory(client: AsyncClient) -> None:
    body = {"name": "entra-acme", "type": "entra", "config": {"tenant_id": "acme", "client_id": "tranibor"},
            "secret_refs": {"client_secret": "env:CONNECTOR_ENTRA_CLIENT_SECRET"}}  # fmt: skip
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text


async def _policy(client: AsyncClient, policy: str, **more: Any) -> None:
    changed = await client.patch(
        f"{ORG}/connectors/entra-acme/operations/create_user", json={"policy": policy, **more}
    )
    assert changed.status_code == 200, changed.text


async def _play(action_id: str) -> None:
    """The call as the `ActionWorkflow` delivers it."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect, render

    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        project = await session.get(Project, action.project_id)
        assert project is not None
        spec = action.effects[0]
        ctx = EffectContext(session, action, project, spec=spec)
        await effect("connector.call")(ctx, render(spec["with"], {"params": action.params, "effects": []}))
