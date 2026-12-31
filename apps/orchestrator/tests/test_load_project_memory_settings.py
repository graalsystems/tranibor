"""TRANIBOR-9: a stored project `memory` connector sets neither the tenant nor, through the deployment's
credential, what belongs to the deployment.

`load_project` builds the project's memory in the project's own tenant whatever a row stored before says,
and does not send the deployment's credential to an address of the connector's own.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _a_test_deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The suite's own environment, whatever the process was started with."""
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_ENV", "test")
    reset_settings_cache()


async def _load(setup: Fixture, config: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> Any:
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import load_project

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_MEMORY_URL", "http://ecphoria.example:8432")
    monkeypatch.setenv("TRANIBOR_MEMORY_TOKEN", "deployment-memory-credential")
    async with session_scope(orgs="*") as session:
        session.add(Connector(project_id=setup.project_id, kind="memory", type="ecphoria", config=config))
    async with session_scope(orgs="*") as session:
        bundle = await load_project(session, setup.project_id)
    return bundle.adapters.memory


async def test_a_stored_tenant_is_not_the_projects_memory_tenant(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = await _load(setup, {"tenant": "another"}, monkeypatch)
    # The project's own tenant travels in a key of its own (S112-03), whatever the row says.
    assert memory.tenant is None, "the project's own tenant is set by the platform, not by the row"
    assert memory.project_tenant and memory.project_tenant != "another"


async def test_the_deployments_credential_stays_with_the_deployments_address(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = await _load(setup, {"base_url": "http://own.example:8432"}, monkeypatch)
    assert memory.base_url == "http://own.example:8432"
    assert memory.token == ""


async def test_a_row_without_settings_behaves_as_before(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = await _load(setup, {}, monkeypatch)
    assert memory.token == "deployment-memory-credential"
