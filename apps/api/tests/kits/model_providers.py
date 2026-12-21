"""Declaring a model provider in a test (S91-17, ADR 0258): the paths, a made-up key, the sealing key.

Shared by the tests of the providers themselves and by those of what is built on a declared provider:
the catalogue synced per provider (S106-05) and what follows it.
"""

from __future__ import annotations

import base64
import os
from typing import Any

import pytest
from httpx import AsyncClient

KEY_1 = "sk-or-v1-AAAA-1111-secret"  # gitleaks:allow
ORG = "/api/v1/orgs/northwind/providers"
PLATFORM = "/api/v1/platform/providers"


@pytest.fixture(autouse=True)
def sealed_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """A sealing key for the test: a provider's key is sealed when it is typed."""
    from tranibor_core.redaction import forget_secrets

    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", f"k1:{base64.b64encode(os.urandom(32)).decode()}")
    forget_secrets()


async def _declare(client: AsyncClient, path: str, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.post(path, json=body)
    assert response.status_code == 201, response.text
    return dict(response.json())
