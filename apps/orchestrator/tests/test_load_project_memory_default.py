"""The memory of a project that names none is the deployment's, and it builds (#3011).

The personal bundle runs no Ecphoria and sets no `TRANIBOR_MEMORY_URL`. `load_project` built an Ecphoria
client of a cluster's host, whose every call the runs' egress refused, while the
console said the platform's memory was the lexical one. The lexical memory refuses to build without the
organisation it reads for: `load_project` hands it the platform process's (`*`).
"""

from __future__ import annotations

import pytest

from .conftest import Fixture

pytestmark = pytest.mark.asyncio


async def test_a_deployment_without_ecphoria_gives_its_projects_the_lexical_memory(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.memory.lexical import LexicalMemory
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import load_project

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.delenv("TRANIBOR_MEMORY_URL", raising=False)
    async with session_scope(orgs="*") as session:
        bundle = await load_project(session, setup.project_id)
    assert isinstance(bundle.adapters.memory, LexicalMemory)


async def test_a_deployment_with_ecphoria_keeps_it(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_adapters.memory.ecphoria import EcphoriaMemory
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import load_project

    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_MEMORY_URL", "http://ecphoria.example:8432")
    async with session_scope(orgs="*") as session:
        bundle = await load_project(session, setup.project_id)
    assert isinstance(bundle.adapters.memory, EcphoriaMemory)


def test_the_platform_s_view_of_the_default_memory_is_the_database_s() -> None:
    from tranibor_adapters.registry import EVERY_ORG
    from tranibor_api.db.session import ALL_ORGS

    assert EVERY_ORG == ALL_ORGS
