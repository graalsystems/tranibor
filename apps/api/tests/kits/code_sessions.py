"""What the tests of a code session (ADR 0344) share: the gateway the operator turned on, and the gestures
that open a session on a project."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes import FakeGateway

from ..agent_scopes_kit import ADMIN, as_user
from .work_item_migration import make_work_item

ME = "/api/v1/me/code-sessions"
ORG = {"org": "northwind"}
DOOR = "https://models.northwind.test"


@pytest.fixture
def served(app: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGateway]:
    """The operator turned it on and named a model door; the gateway is the fake."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services.agent_sessions import set_session_gateway

    monkeypatch.setenv("TRANIBOR_CODE_SESSIONS", "true")
    monkeypatch.setenv("TRANIBOR_MODEL_DOOR_URL", DOOR)
    reset_settings_cache()
    gateway = FakeGateway()
    set_session_gateway(gateway)
    yield gateway
    set_session_gateway(None)


async def turn_on(client: AsyncClient, **more: Any) -> None:
    await as_user(client, ADMIN)
    done = await client.patch("/api/v1/orgs/northwind", json={"code_sessions": "on", **more})
    assert done.status_code == 200, done.text


async def open_session(client: AsyncClient, project: dict[str, Any], **body: Any) -> Any:
    return await client.post(ME, params=ORG, json={"project": project["slug"], **body})


async def row_of(session_id: str) -> Any:
    from tranibor_api.db.models import CodeSession
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        return await session.get(CodeSession, session_id)


async def item_of(client: AsyncClient, project: dict[str, Any]) -> dict[str, Any]:
    return await make_work_item(client, project)
