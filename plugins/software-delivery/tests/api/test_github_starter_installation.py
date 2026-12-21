# SPDX-License-Identifier: Apache-2.0
"""A GitHub starter is started with the installation the organisation claimed (S97-10).

The `software-delivery` half of `apps/api/tests/test_conversation_applications.py` (ADR 0181, round D): a
project the GitHub App serves reaches its code through the plugin's GitHub `scm` connector, so which
installation starts its repository is proven where that connector type exists. The core's suite proves that a
project the App does not serve starts nothing from a GitHub starter (`starter_forge_not_connected`).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

STARTER = "https://github.com/northwind/app-starter"
APP_KEY = "-----BEGIN RSA PRIVATE KEY-----\nx\n-----END RSA PRIVATE KEY-----"  # gitleaks:allow - invented


@pytest.fixture
def real_adapters(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The repository starter chosen as outside the fakes, on a deployment with a GitHub App. The rest of the
    platform keeps its fakes: only `repository_starter` reads the switch here."""
    from tranibor_api.config import get_settings, reset_settings_cache
    from tranibor_api.services import conversation_applications

    monkeypatch.setenv("TRANIBOR_GITHUB_APP_ID", "5242171")
    monkeypatch.setenv("TRANIBOR_GITHUB_APP_PRIVATE_KEY", APP_KEY)
    reset_settings_cache()
    real = get_settings().model_copy(update={"fakes": False})
    monkeypatch.setattr(conversation_applications, "get_settings", lambda: real)
    yield
    monkeypatch.delenv("TRANIBOR_GITHUB_APP_ID")
    monkeypatch.delenv("TRANIBOR_GITHUB_APP_PRIVATE_KEY")
    reset_settings_cache()


async def _github_scm(project: dict[str, Any]) -> None:
    """The project's source control through GitHub's App."""
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(
            Connector(
                project_id=project["id"], kind="scm", type="github", config={"repo": "northwind/billing-api"}
            )
        )


async def _org_of(project: dict[str, Any]) -> str:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return str(row.org_id)


async def _starter_for(project: dict[str, Any], starter: str) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_applications import repository_starter

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return await repository_starter(session, row.org_id, row, starter)


async def test_outside_the_fakes_a_github_starter_uses_the_installation_the_organisation_claimed(
    client: AsyncClient, org: str, project: dict[str, Any], real_adapters: None
) -> None:
    from tranibor_adapters.github.repository_starter import GitHubRepositoryStarter
    from tranibor_api.errors import ApiError
    from tranibor_testkit.github_app import add_organisation, claim_for

    await _github_scm(project)
    with pytest.raises(ApiError) as unclaimed:
        await _starter_for(project, STARTER)
    assert unclaimed.value.extra["code"] == "starter_owner_unclaimed"
    assert "not installed on `northwind`" in unclaimed.value.detail

    globex = await add_organisation("globex")
    await claim_for(77, "northwind", globex)
    with pytest.raises(ApiError):
        await _starter_for(project, STARTER)  # another organisation's installation is never borrowed

    await claim_for(5, "northwind", await _org_of(project))
    starting = await _starter_for(project, STARTER)
    assert isinstance(starting, GitHubRepositoryStarter) and starting.private
    assert (starting.auth.app_id, starting.auth.pinned_installation, starting.auth.pinned_account) == (
        "5242171",
        5,
        "northwind",
    )
