"""A person who lent their Claude subscription to the platform, and their choice (ADR 0297, ADR 0303)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select

from ..conftest import Fixture

# gitleaks:allow
ADA_TOKEN = "sk-ant-oat01-" + "A" * 48


def serve(monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setenv("TRANIBOR_LENT_SUBSCRIPTIONS", "true" if on else "false")
    get_settings.cache_clear()


@pytest.fixture
def lending(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A deployment whose operator lets a person lend their subscription to its executors."""
    from tranibor_api.config import get_settings
    from tranibor_api.secret_store import reset_fake_store

    reset_fake_store()
    serve(monkeypatch, True)
    yield
    monkeypatch.undo()
    get_settings.cache_clear()
    reset_fake_store()


async def org_id(setup: Fixture) -> str:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        return str(project.org_id)


async def lend(setup: Fixture, user_id: str, token: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store

    async with session_scope() as session:
        store: Any = get_secret_store()
        await store.put_lent_subscription(session, await org_id(setup), user_id, "anthropic", token)


async def withdraw(setup: Fixture, user_id: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store, lent_subscription_name

    async with session_scope() as session:
        name = lent_subscription_name(user_id, "anthropic")
        assert await get_secret_store().delete(session, await org_id(setup), name)


async def choose(setup: Fixture, user_id: str, **choice: Any) -> None:
    """What the person chose in their account (`PATCH /me/lent-subscriptions/{provider}`), as it is stored."""
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import session_scope

    org = await org_id(setup)
    async with session_scope() as session:
        held = (
            await session.execute(select(LentAccount).where(LentAccount.user_id == user_id))
        ).scalar_one_or_none()
        if held is None:
            held = LentAccount(org_id=org, user_id=user_id, provider="anthropic", project_ids=[])
            session.add(held)
        for name, value in choice.items():
            setattr(held, name, value)
