"""A provider served through the deployment's gateway, in a test (S106-06, ADR 0350).

The two gateways a test tells apart, the provider's row in the state asked, and the list of usable models.
Shared by the tests of such a provider's models and by those of its zero-retention route (S106-21).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeGateway

from ..test_agent_sessions import ORG, Upstream
from .code_sessions import DOOR

USABLE = f"{ORG}/models/usable"


class Recording(FakeGateway):
    """A fake that remembers every key it minted: a turn's key is revoked at its end."""

    def __init__(self) -> None:
        super().__init__()
        self.minted: list[list[str]] = []

    async def mint_key(self, metadata: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
        key = await super().mint_key(metadata, *args, **kwargs)
        self.minted.append(list(key.models))
        return key


class Sides:
    """The two gateways a test tells apart: the deployment's, and the organisation's own."""

    def __init__(self, deployment: Recording, other: Recording, upstream: Upstream) -> None:
        self.deployment, self.other, self.upstream = deployment, other, upstream
        self.built_at_a_provider: list[str] = []


@pytest.fixture
def sides(app: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Sides]:
    """`session_gateway` is the real one: the only thing replaced is where the gateways are built."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services import agent_sessions, model_providers
    from tranibor_api.services import gateway as gateways
    from tranibor_api.services.agent_sessions import set_model_transport, set_session_gateway

    monkeypatch.setenv("TRANIBOR_CODE_SESSIONS", "true")
    monkeypatch.setenv("TRANIBOR_MODEL_DOOR_URL", DOOR)
    reset_settings_cache()
    found = Sides(Recording(), Recording(), Upstream(FakeGateway()))
    found.upstream.gateway = found.deployment
    set_session_gateway(None)  # no override: the model decides which gateway is asked
    set_model_transport(httpx.MockTransport(found.upstream.handle))
    monkeypatch.setattr(agent_sessions, "fakes_enabled", lambda: False)

    async def organisations(session: Any, org_id: str) -> Recording:
        return found.other

    def at_a_provider(row: Any, key: str) -> Any:
        found.built_at_a_provider.append(row.name)
        raise AssertionError("a key was asked at the provider")

    monkeypatch.setattr(gateways, "org_gateway", organisations)
    monkeypatch.setattr(gateways, "deployment_gateway", lambda: found.deployment)
    monkeypatch.setattr(model_providers, "build_gateway", at_a_provider)
    yield found
    set_model_transport(None)


async def _provider(
    *,
    enabled: bool = True,
    key: bool = True,
    status: str = "ok",
    through: str = "gateway",
    name: str = "openrouter",
) -> None:
    """A platform provider of kind `openrouter`, in the state asked."""
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(
            ModelProviderRow(
                org_id=None,
                name=name,
                kind="openrouter",
                enabled=enabled,
                key_version=1 if key else 0,
                ciphertext=b"sealed" if key else None,
                test_status=status,
                served_through=through,
            )
        )


async def _set_provider(**fields: Any) -> None:
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(ModelProviderRow))).scalar_one()
        for field, value in fields.items():
            setattr(row, field, value)


async def _usable(client: AsyncClient) -> list[str]:
    listed = await client.get(USABLE)
    assert listed.status_code == 200, listed.text
    return [m["model_name"] for m in listed.json()["items"]]
