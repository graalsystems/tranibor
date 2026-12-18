"""A person's lent subscription, as the tests of its routes and of its use share it (S89-91, S89-94)."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

ME = "/api/v1/me/lent-subscriptions"
ADMIN = "admin@northwind.dev"
CAROL = "carol@northwind.dev"
NORTHWIND = {"org": "northwind"}
# Made-up values, shaped like what `claude setup-token` prints.
TOKEN = "sk-ant-oat01-" + "Lq4" * 30  # gitleaks:allow
SECOND = "sk-ant-oat01-" + "Wz8" * 30  # gitleaks:allow
CAROLS = "sk-ant-oat01-" + "Cx2" * 30  # gitleaks:allow
#: What is said of an account that served nothing yet.
NOTHING_USED: dict[str, Any] = {
    "measured_at": None,
    "windows": [],
    "reserved_until": None,
    "days": 7,
    "runs": 0,
    "answers": 0,
    "tokens_in": 0,
    "tokens_out": 0,
    "tokens_cached": 0,
}


def keyring() -> Any:
    from tranibor_api.secret_store import parse_keyring

    ring = parse_keyring("k1:" + base64.b64encode(b"k" * 32).decode())
    assert ring is not None
    return ring


@pytest.fixture
def sealed_store() -> Iterator[None]:
    """The real sealed store (AES-GCM envelopes in `org_secrets`) in place of the in-memory fake."""
    from tranibor_api.secret_store import SealedDbSecretStore, set_secret_store

    set_secret_store(SealedDbSecretStore(keyring()))
    yield
    set_secret_store(None)


def switch_lending(monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_LENT_SUBSCRIPTIONS", "true" if on else "false")
    reset_settings_cache()


@pytest.fixture
def lending(app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The operator turned it on (`TRANIBOR_LENT_SUBSCRIPTIONS`); the application's teardown forgets it."""
    switch_lending(monkeypatch, True)


async def lend(client: AsyncClient, value: str = TOKEN, provider: str = "anthropic") -> Any:
    return await client.put(f"{ME}/{provider}", params=NORTHWIND, json={"value": value})


async def withdraw(client: AsyncClient, provider: str = "anthropic") -> Any:
    return await client.delete(f"{ME}/{provider}", params=NORTHWIND)


async def mine(client: AsyncClient) -> Any:
    return await client.get(ME, params=NORTHWIND)


async def ids_of(email: str) -> tuple[str, str]:
    """(the organisation's id, the person's id)."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        user_id = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
    return org_id, user_id


async def choose(client: AsyncClient, **choice: Any) -> Any:
    return await client.patch(f"{ME}/anthropic", params=NORTHWIND, json=choice)
