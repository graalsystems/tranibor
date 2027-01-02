"""TRANIBOR-10: the API builds a project's memory with the connector's own secret, as a run does.

A `memory` connector's credential is a reference (`store:` sealed in the organisation's secret store,
`env:`, or the legacy `secret_ref`). The orchestrator resolves it; these tests hold the API to the same.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

pytestmark = pytest.mark.usefixtures("_deployment")


@pytest.fixture
def _deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_ENV", "test")
    monkeypatch.delenv("TRANIBOR_FAKES", raising=False)
    monkeypatch.setenv("TRANIBOR_MEMORY_URL", "http://ecphoria.example:8432")
    # gitleaks:allow
    monkeypatch.setenv("TRANIBOR_MEMORY_TOKEN", "deployment-memory-credential")
    reset_settings_cache()


@pytest.fixture
async def project(client: AsyncClient, admin: str) -> dict[str, Any]:
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        row = Project(
            org_id=org.id, slug="mem-proj", name="Mem", config={"slug": "mem-proj", "org": "northwind"}
        )
        session.add(row)
        await session.flush()
        return {"id": row.id, "slug": row.slug}


async def test_a_run_s_memories_are_built_before_any_is_searched(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A build queries; the searches run together on one session, so no build may happen while one is out."""
    from sqlalchemy import text
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import memory_access

    in_flight = 0
    built_during_search = 0
    builds = 0

    class Stub:
        async def search(self, namespace: str, query: str, k: int) -> list[Any]:
            nonlocal in_flight
            in_flight += 1
            await asyncio.sleep(0.1)
            in_flight -= 1
            return []

    async def slow_second_build(session: Any, *args: Any) -> Stub:
        nonlocal builds, built_during_search
        builds += 1
        if builds == 2:
            await asyncio.sleep(
                0.03
            )  # the first memory's search has started by now, if builds are concurrent
        if in_flight:
            built_during_search += 1
        await session.execute(text("select 1"))
        return Stub()

    monkeypatch.setattr(memory_access, "project_adapter", slow_second_build)
    run = SimpleNamespace(
        agent_slug="architect",
        stage_input={
            "memories": [
                {"label": "project:shared", "scope": "project", "namespace": "mem-proj"},
                {"label": "project:own", "scope": "project", "namespace": "mem-proj#agent:architect"},
            ]
        },
    )
    async with session_scope(orgs="*") as session:
        project_row = SimpleNamespace(id=project["id"], slug=project["slug"])
        hits = await memory_access.search_run_memories(
            session, run, project_row, "northwind", "vat", 5, None, 5.0
        )
    assert hits == []
    assert builds == 2
    assert built_during_search == 0


async def _enable_memory(project_id: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import active_policy, policy_model

    async with session_scope() as session:
        row = await active_policy(session, project_id)
        assert row is not None
        model = policy_model(row)
        model.memory.enabled = True
        row.json_doc = model.model_dump(mode="json", exclude_none=True)


async def _summaries(principal: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_overview import readable_projects, summaries
    from tranibor_api.services.organisations import organisation_by_slug

    async with session_scope() as session:
        organisation = await organisation_by_slug(session, "northwind")
        projects = await readable_projects(session, principal, organisation)
        return list(await summaries(session, principal, organisation, projects, 4))


async def test_one_project_s_unreadable_secret_fails_that_project_not_the_overview(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import errors
    from tranibor_api.rbac import Principal, Role
    from tranibor_api.services import memory_overview

    from .agent_scopes_kit import make_project

    healthy = await make_project(client, "healthy-api")
    broken = await make_project(client, "broken-api")
    for one in (healthy, broken):
        await _enable_memory(str(one["id"]))
    real = memory_overview.project_adapter

    async def building(session: Any, project: Any, org: str) -> Any:
        if project.slug == "broken-api":
            raise errors.upstream("memory", "`store:gone`: no value is stored")
        return await real(session, project, org)

    monkeypatch.setattr(memory_overview, "project_adapter", building)
    roles = {"northwind/healthy-api": Role.PROJECT_OWNER, "northwind/broken-api": Role.PROJECT_OWNER}
    manager = Principal(user_id="m", email="m@northwind.dev", project_roles=roles)
    viewer_roles = dict.fromkeys(roles, Role.VIEWER)
    viewer = Principal(user_id="v", email="v@northwind.dev", project_roles=viewer_roles)

    rows = {row.project: row for row in await _summaries(manager)}
    assert set(rows) == {"healthy-api", "broken-api"}
    assert (rows["healthy-api"].health, rows["healthy-api"].health_detail) == ("ok", "")
    assert rows["broken-api"].health == "failing"
    assert "`store:gone`" in rows["broken-api"].health_detail
    assert rows["broken-api"].ingestion_error == ""

    rows = {row.project: row for row in await _summaries(viewer)}
    assert rows["broken-api"].health == "failing"
    assert (rows["broken-api"].health_detail, rows["broken-api"].ingestion_error) == ("", "")


# -- the connector's own secret (TRANIBOR-10) -----------------------------------------------------------

OWN_BASE_URL = "http://own.example:8432"
# gitleaks:allow
OWN_TOKEN = "own-token-1"
# gitleaks:allow
ENV_TOKEN = "own-token-2"
# gitleaks:allow
ORG_TOKEN = "org-token-1"
DEPLOYMENT_TOKEN = "deployment-memory-credential"  # gitleaks:allow


@pytest.fixture(autouse=True)
def _sealed_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """The deployment's key (ADR 0058), and a store that reads it afresh."""
    import base64
    import os

    from tranibor_core.redaction import forget_secrets

    key = base64.b64encode(os.urandom(32)).decode()
    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", f"k1:{key}")
    forget_secrets()


async def _org_id() -> str:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str(
            (
                await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
            ).scalar_one()
        )


async def _seal(name: str, value: str) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store

    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        await get_secret_store().put(session, org_id, name, value, None)


async def _connector(
    project: dict[str, Any],
    *,
    config: dict[str, Any] | None = None,
    secret_refs: dict[str, str] | None = None,
    secret_ref: str | None = None,
) -> None:
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(
            Connector(
                project_id=project["id"],
                kind="memory",
                type="ecphoria",
                config=config if config is not None else {"base_url": OWN_BASE_URL},
                secret_refs=secret_refs,
                secret_ref=secret_ref,
            )
        )


async def _project_adapter(project: dict[str, Any]) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_access import project_adapter

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return await project_adapter(session, row, "northwind")


async def _org_connector(
    *, secret_refs: dict[str, str] | None, config: dict[str, Any] | None = None, name: str = "org-memory"
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        session.add(
            OrgConnector(
                org_id=org_id,
                name=name,
                kind="memory",
                type="ecphoria",
                config=config if config is not None else {"base_url": "http://org.example:8432"},
                secret_refs=secret_refs,
            )
        )


async def _global_adapter() -> tuple[Any, Any]:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_access import global_adapter

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        return await global_adapter(session, organisation), organisation


async def test_a_project_s_sealed_secret_is_used(project: dict[str, Any]) -> None:
    await _seal("project-memory-token", OWN_TOKEN)
    await _connector(project, secret_refs={"token": "store:project-memory-token"})
    adapter = await _project_adapter(project)
    assert (adapter.token, adapter.base_url, adapter.tenant) == (OWN_TOKEN, OWN_BASE_URL, None)
    assert adapter.project_tenant, "the project's own tenant is set by the platform"


@pytest.mark.parametrize("legacy", [False, True])
async def test_an_env_reference_and_the_legacy_secret_ref_are_used(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, legacy: bool
) -> None:
    monkeypatch.setenv("CONNECTOR_OWN_MEMORY_TOKEN", ENV_TOKEN)
    ref = "env:CONNECTOR_OWN_MEMORY_TOKEN"
    await _connector(
        project, secret_refs=None if legacy else {"token": ref}, secret_ref=ref if legacy else None
    )
    assert (await _project_adapter(project)).token == ENV_TOKEN


async def test_the_connector_s_own_secret_beats_the_deployment_s_on_the_deployment_s_address(
    project: dict[str, Any],
) -> None:
    await _seal("project-memory-token", OWN_TOKEN)
    await _connector(project, config={}, secret_refs={"token": "store:project-memory-token"})
    adapter = await _project_adapter(project)
    assert adapter.base_url == "http://ecphoria.example:8432"
    assert adapter.token == OWN_TOKEN != DEPLOYMENT_TOKEN


async def test_an_organisation_s_global_memory_connector_is_resolved(project: dict[str, Any]) -> None:
    from tranibor_core.memory_scope import memory_key

    await _seal("org-memory-token", ORG_TOKEN)
    await _org_connector(secret_refs={"token": "store:org-memory-token"})
    adapter, organisation = await _global_adapter()
    assert adapter.token == ORG_TOKEN
    assert adapter.base_url == "http://org.example:8432"
    assert adapter.tenant == f"org:{memory_key(organisation)}"


async def test_the_secret_store_is_read_with_the_organisation_s_id(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    from tranibor_api import secret_store

    await _seal("project-memory-token", OWN_TOKEN)
    await _connector(project, secret_refs={"token": "store:project-memory-token"})
    store = secret_store.get_secret_store()
    asked: list[str] = []
    real = store.get_many

    async def spy(session: Any, org_id: str, names: Any) -> dict[str, str]:
        asked.append(org_id)
        return await real(session, org_id, names)

    monkeypatch.setattr(store, "get_many", spy)
    secret_store.set_secret_store(store)
    request.addfinalizer(lambda: secret_store.set_secret_store(None))
    await _project_adapter(project)
    assert asked == [await _org_id()]


async def _refused(call: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The call raises a 502 `upstream/memory`, and no adapter is built."""
    import tranibor_adapters
    from tranibor_api.errors import ApiError

    def never(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("an adapter was built without the connector's secret")

    monkeypatch.setattr(tranibor_adapters, "build", never)
    with pytest.raises(ApiError) as refused:
        await call()
    assert refused.value.status_code == 502
    assert refused.value.type.endswith("upstream/memory")
    for value in (OWN_TOKEN, ENV_TOKEN, ORG_TOKEN, DEPLOYMENT_TOKEN):
        assert value not in refused.value.detail
    return refused.value


async def test_a_project_secret_that_cannot_be_read_fails_loudly_and_does_not_fall_back(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _connector(project, config={}, secret_refs={"token": "store:gone"})
    refused = await _refused(lambda: _project_adapter(project), monkeypatch)
    assert "`store:gone`" in refused.detail


async def test_a_cleared_project_secret_fails_the_same_way(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.secret_store import get_secret_store

    await _seal("project-memory-token", OWN_TOKEN)
    await _connector(project, secret_refs={"token": "store:project-memory-token"})
    org_id = await _org_id()
    async with session_scope(orgs="*") as session:
        await get_secret_store().delete(session, org_id, "project-memory-token")
    refused = await _refused(lambda: _project_adapter(project), monkeypatch)
    assert "`store:project-memory-token`" in refused.detail


async def test_an_unset_env_reference_fails_loudly(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CONNECTOR_OWN_MEMORY_TOKEN", raising=False)
    await _connector(project, secret_refs={"token": "env:CONNECTOR_OWN_MEMORY_TOKEN"})
    refused = await _refused(lambda: _project_adapter(project), monkeypatch)
    assert "CONNECTOR_OWN_MEMORY_TOKEN" in refused.detail


async def test_a_store_without_a_key_fails_loudly(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.secret_store import NO_KEY_MESSAGE

    await _seal("project-memory-token", OWN_TOKEN)
    await _connector(project, secret_refs={"token": "store:project-memory-token"})
    monkeypatch.delenv("TRANIBOR_SECRETS_KEKS")
    refused = await _refused(lambda: _project_adapter(project), monkeypatch)
    assert refused.detail == NO_KEY_MESSAGE


async def test_an_organisation_secret_that_cannot_be_read_fails_loudly(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _org_connector(secret_refs={"token": "store:gone"})
    refused = await _refused(_global_adapter, monkeypatch)
    assert "`store:gone`" in refused.detail


async def test_nothing_changes_without_a_reference(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    from tranibor_api import secret_store
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_access import project_adapter
    from tranibor_core.memory_scope import memory_key

    store = secret_store.get_secret_store()
    secret_store.set_secret_store(store)
    request.addfinalizer(lambda: secret_store.set_secret_store(None))

    async def not_read(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("the secret store was read")

    monkeypatch.setattr(store, "get_many", not_read)
    seen: list[str] = []
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        real = session.execute

        async def watched(statement: Any, *args: Any, **kwargs: Any) -> Any:
            seen.append(str(statement))
            return await real(statement, *args, **kwargs)

        monkeypatch.setattr(session, "execute", watched)
        # no connector: the deployment's memory, at the deployment's address, in the project's tenant
        default = await project_adapter(session, row, "northwind")
    assert (default.base_url, default.token, default.tenant) == (
        "http://ecphoria.example:8432",
        DEPLOYMENT_TOKEN,
        None,
    )
    assert default.project_tenant, "the project's own tenant is set by the platform"
    assert not any("projects.org_id" in text and "connectors" not in text for text in seen)

    # a connector with no reference, and a stored tenant: the project's slug wins
    await _connector(project, config={"tenant": "another"})
    seen.clear()
    adapter = await _project_adapter(project)
    assert (adapter.tenant, adapter.token) == (None, DEPLOYMENT_TOKEN)
    assert adapter.project_tenant

    plain, organisation = await _global_adapter()  # an organisation with no memory connector
    assert plain.tenant == f"org:{memory_key(organisation)}"
    assert plain.token == DEPLOYMENT_TOKEN


async def test_the_project_org_id_is_read_only_for_a_connector_with_a_reference(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.memory_access import project_adapter

    await _connector(project, config={})
    seen: list[str] = []
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        real = session.execute

        async def watched(statement: Any, *args: Any, **kwargs: Any) -> Any:
            seen.append(str(statement))
            return await real(statement, *args, **kwargs)

        monkeypatch.setattr(session, "execute", watched)
        await project_adapter(session, row, "northwind")
    assert len(seen) == 1, "only the connector row was read"


async def test_a_run_s_memory_search_degrades_without_the_broken_memory(
    project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run has a project memory whose secret is gone and a healthy global one: only its hits come back."""
    from tranibor_adapters.fakes.memory import FakeMemory
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import memory_access
    from tranibor_core.domain import Memory

    await _connector(project, config={}, secret_refs={"token": "store:gone"})
    healthy = FakeMemory()

    async def search(namespace: str, query: str, k: int) -> list[Any]:
        return [
            Memory(id="m1", kind="decision", subject="vat", content="from the healthy one", score=1.0)  # type: ignore[call-arg]
        ]

    monkeypatch.setattr(healthy, "search", search)

    async def global_one(session: Any, organisation: Any) -> Any:
        return healthy

    monkeypatch.setattr(memory_access, "global_adapter", global_one)
    run = SimpleNamespace(
        agent_slug="architect",
        stage_input={
            "memories": [
                {"label": "project:shared", "scope": "project", "namespace": "mem-proj"},
                {"label": "global:rules", "scope": "global", "namespace": "org:northwind#memory:rules"},
            ]
        },
    )
    async with session_scope(orgs="*") as session:
        project_row = SimpleNamespace(id=project["id"], slug=project["slug"])
        hits = await memory_access.search_run_memories(
            session, run, project_row, "northwind", "vat", 5, None, 5.0
        )
    assert [h["memory"] for h in hits] == ["global:rules"]
    assert hits[0]["content"] == "from the healthy one"


async def _audit_text() -> str:
    import json

    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(AuditLog))).scalars().all()
    return json.dumps([(r.action, r.payload) for r in rows], default=str)


async def _routes(client: AsyncClient) -> tuple[str, str]:
    """A project (memory on) and a global memory, and the URLs that search them."""
    from .agent_scopes_kit import make_project

    made = await make_project(client, "routed-api")
    await _enable_memory(str(made["id"]))
    created = await client.post(
        "/api/v1/orgs/northwind/memories", json={"slug": "rules", "display_name": "R"}
    )
    assert created.status_code == 201, created.text
    return (
        f"/api/v1/projects/{made['id']}/memory/search",
        "/api/v1/orgs/northwind/memories/rules/search",
    )


async def _routed_project(client: AsyncClient) -> dict[str, Any]:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(Project).where(Project.slug == "routed-api"))).scalar_one()
        return {"id": row.id, "slug": row.slug}


async def test_an_unreadable_secret_answers_502_on_the_routes_that_read_the_memory(
    client: AsyncClient, admin: str
) -> None:
    project_url, global_url = await _routes(client)
    await _connector(await _routed_project(client), config={}, secret_refs={"token": "store:gone"})
    await _org_connector(secret_refs={"token": "store:gone"})
    for url in (project_url, global_url):
        answer = await client.get(url, params={"q": "vat"})
        assert answer.status_code == 502, answer.text
        assert answer.json()["type"].endswith("upstream/memory")
        assert "`store:gone`" in answer.json()["detail"]
        assert DEPLOYMENT_TOKEN not in answer.text


async def test_a_resolved_value_never_leaves_through_the_routes_the_logs_or_the_audit_log(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from tranibor_adapters.memory.ecphoria import EcphoriaMemory
    from tranibor_core.redaction import redact_known

    reached: list[str] = []

    async def search(self: Any, namespace: str, query: str, k: int) -> list[Any]:
        reached.append(self.token)
        return []

    monkeypatch.setattr(EcphoriaMemory, "search", search)
    project_url, _ = await _routes(client)
    await _seal("project-memory-token", OWN_TOKEN)
    await _connector(await _routed_project(client), secret_refs={"token": "store:project-memory-token"})
    answer = await client.get(project_url, params={"q": "vat"})
    assert answer.status_code == 200, answer.text
    assert reached == [OWN_TOKEN], "the adapter that searched held the connector's own secret"
    assert OWN_TOKEN not in answer.text
    assert OWN_TOKEN not in await _audit_text()
    captured = capsys.readouterr()
    assert OWN_TOKEN not in captured.out + captured.err
    assert OWN_TOKEN not in redact_known(f"Authorization: Bearer {OWN_TOKEN}")


async def test_the_overview_survives_one_unreadable_secret_end_to_end(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.rbac import Principal, Role

    from .agent_scopes_kit import make_project

    healthy = await make_project(client, "healthy-api")
    broken = await make_project(client, "broken-api")
    for one in (healthy, broken):
        await _enable_memory(str(one["id"]))
    await _connector({"id": broken["id"]}, config={}, secret_refs={"token": "store:gone"})
    roles = {"northwind/healthy-api": Role.PROJECT_OWNER, "northwind/broken-api": Role.PROJECT_OWNER}
    manager = Principal(user_id="m", email="m@northwind.dev", project_roles=roles)
    viewer = Principal(user_id="v", email="v@northwind.dev", project_roles=dict.fromkeys(roles, Role.VIEWER))

    rows = {row.project: row for row in await _summaries(manager)}
    assert rows["healthy-api"].health == "ok"
    assert rows["broken-api"].health == "failing" and "`store:gone`" in rows["broken-api"].health_detail
    rows = {row.project: row for row in await _summaries(viewer)}
    assert (rows["broken-api"].health, rows["broken-api"].health_detail) == ("failing", "")

    page = await client.get("/api/v1/orgs/northwind/memory/projects")
    assert page.status_code == 200, page.text
    assert {row["project"] for row in page.json()["projects"]} == {"healthy-api", "broken-api"}


async def test_the_api_and_a_run_build_the_same_memory(project: dict[str, Any]) -> None:
    """`load_project` (the orchestrator) and `project_adapter` (the API) agree on token and address."""
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import load_project

    await _seal("project-memory-token", OWN_TOKEN)
    await _connector(project, secret_refs={"token": "store:project-memory-token"})
    api = await _project_adapter(project)
    async with session_scope(orgs="*") as session:
        bundle = await load_project(session, project["id"])
    run = bundle.adapters.memory
    assert (run.token, run.base_url) == (api.token, api.base_url) == (OWN_TOKEN, OWN_BASE_URL)
