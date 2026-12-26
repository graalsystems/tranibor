# SPDX-License-Identifier: Apache-2.0
"""A person's account at a source that signs people in: its authorization server (a fake), the connector that
declares `user_consent`, and the consent played as the person (S63-08, S100-13)."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from typing import Any
from urllib.parse import urlparse

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.oauth_provider import AUTHORIZE, REVOKE, TOKEN, FakeOAuthProvider

from ..test_agent_sessions import ORG

CLIENT_SECRET = "oauth-client-secret"
PROVIDER_USER = "person-at-the-source"


@pytest.fixture
def sealed_store() -> Iterator[None]:
    """The real sealed store (AES-GCM envelopes in `org_secrets`) in place of the in-memory fake."""
    import base64

    from tranibor_api.secret_store import SealedDbSecretStore, parse_keyring, set_secret_store

    ring = parse_keyring("k1:" + base64.b64encode(b"k" * 32).decode())
    assert ring is not None
    set_secret_store(SealedDbSecretStore(ring))
    yield
    set_secret_store(None)


@pytest.fixture
async def provider(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[FakeOAuthProvider]:
    from tranibor_api.services.connected_accounts import set_consent_transport

    fake = FakeOAuthProvider(client_secret=CLIENT_SECRET)
    set_consent_transport(fake.transport())
    monkeypatch.setenv("CONNECTOR_TEST_OAUTH_SECRET", CLIENT_SECRET)
    yield fake
    set_consent_transport(None)


def _consent_config(**extra: Any) -> dict[str, Any]:
    return {
        "url": "https://fournisseur.test/mcp",
        "identity_modes": ["service", "user_consent"],
        "user_consent": {
            "authorization_endpoint": AUTHORIZE,
            "token_endpoint": TOKEN,
            "revocation_endpoint": REVOKE,
            "client_id": FakeOAuthProvider.client_id,
            "client_secret_ref": "env:CONNECTOR_TEST_OAUTH_SECRET",
            "scopes": ["read", "offline_access"],
            **extra,
        },
    }


async def _declare(client: AsyncClient, config: dict[str, Any] | None = None) -> None:
    body = {"name": "fournisseur", "type": "mcp", "config": config or _consent_config(),
            "secret_refs": {"token": "env:CONNECTOR_TEST_SUPPLIER_KEY"}}  # fmt: skip
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text
    assert (await client.post(f"{ORG}/connectors/fournisseur/discover")).status_code == 200
    opened = await client.patch(
        f"{ORG}/connectors/fournisseur/operations/suivi_commande", json={"policy": "allowed"}
    )
    assert opened.status_code == 200, opened.text


async def _consent(
    client: AsyncClient, provider: FakeOAuthProvider, seen: list[str], connector: str = "fournisseur"
) -> None:
    """The whole journey of the person: connect, consent at the source, the callback."""
    started = await client.post(
        f"/api/v1/me/connected-accounts/{connector}/connect", params={"org": "northwind"}
    )
    assert started.status_code == 200, started.text
    seen.append(started.text)
    redirect = provider.authorize(started.json()["authorization_url"], PROVIDER_USER)
    parsed = urlparse(redirect)
    done = await client.get(f"{parsed.path}?{parsed.query}")
    seen.append(done.text)
    assert done.status_code == 303, done.text
