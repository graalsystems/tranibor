"""The catalogue synced per declared provider, in a test (S106-05, ADR 0350 §7).

A provider's adapter scripted by the provider's name, a provider declared with a key and a passing test, and
the catalogue's entries by name. Shared with the tests of the zero-retention route (S106-21).
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core import GatewayModel

from .model_providers import KEY_1, ORG, _declare

BASE = "/api/v1/orgs/northwind/models"


class Listing:
    """What a provider's adapter lists, scripted; records that it was closed."""

    capabilities = frozenset({"list_models"})

    def __init__(self, models: list[GatewayModel]) -> None:
        self.models = models
        self.fail: str | None = None
        self.closed = False

    async def list_models(self) -> list[GatewayModel]:
        if self.fail:
            raise RuntimeError(self.fail)
        return list(self.models)

    async def aclose(self) -> None:
        self.closed = True


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> dict[str, Listing]:
    """`build_gateway` answers by the provider's name."""
    from tranibor_api.services import model_providers

    listings: dict[str, Listing] = {}
    monkeypatch.setattr(model_providers, "build_gateway", lambda row, key: listings[row.name])
    return listings


async def _ready(client: AsyncClient, name: str, path: str = ORG) -> None:
    """Declare an `openrouter` provider with a key and a passing last test."""
    from sqlalchemy import select
    from tranibor_api.db.models import ModelProviderRow
    from tranibor_api.db.session import session_scope

    await _declare(client, path, {"name": name, "kind": "openrouter"})
    assert (await client.put(f"{path}/{name}/key", json={"value": KEY_1})).status_code == 200
    async with session_scope(orgs="*") as db:
        row = (await db.execute(select(ModelProviderRow).where(ModelProviderRow.name == name))).scalar_one()
        row.test_status = "ok"


async def _entries(client: AsyncClient) -> dict[str, dict[str, Any]]:
    return {e["model_name"]: e for e in (await client.get(BASE)).json()["entries"]}
