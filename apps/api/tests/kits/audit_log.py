# SPDX-License-Identifier: Apache-2.0
"""Who reads the audit log in the tests: a person's id, and a member of the first organisation alone."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from ..conftest import login

ADMIN = "admin@northwind.dev"


async def _user_id(email: str) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (await session.execute(select(User.id).where(User.email == email))).scalar_one()


async def _only_northwind(client: AsyncClient, monkeypatch: pytest.MonkeyPatch, role: str) -> AsyncClient:
    from httpx import ASGITransport
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_DEV_ADMIN_EMAILS", ADMIN)
    reset_settings_cache()
    email = f"{role}@northwind.dev"
    added = await client.post("/api/v1/orgs/northwind/members", json={"email": email, "role": role})
    assert added.status_code in {200, 201}, added.text
    other = AsyncClient(transport=ASGITransport(app=client._transport.app), base_url="http://test")  # type: ignore[attr-defined]
    await login(other, email)
    return other
