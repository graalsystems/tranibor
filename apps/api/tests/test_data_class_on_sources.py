"""Connectors, their operations, knowledge bases and projects carry a data class (S106-11, ADR 0351).

Each test names the link it holds and fails without it:

- the columns exist and read back through the routes the contract names (a connector, an operation, a
  knowledge base), written by the existing `PATCH`, an invalid value a 422 naming the field, null clearing;
- the rights: the organisation's administrator for a connector and its operations, `agent:manage` for a base;
- every change is audited with the old and the new value;
- installing a plugin's server copies the declared classes, and an upgrade refreshes them and never touches
  what the administrator set;
- a project's floor: its owner raises it, lowering or clearing it is the administrator's;
- the resolvers' precedence, branch by branch.
"""

from __future__ import annotations

import base64
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_adapters.plugin_servers import PluginServerRuntime

from .agent_scopes_kit import add_member, as_user
from .conftest import login
from .kits.human_actor import _member, _session
from .kits.knowledge import BASE, create_base

ORG = "/api/v1/orgs/northwind"
CONNECTORS = f"{ORG}/connectors"
HELLO = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "hello"
SECOND = "second-admin@northwind.dev"


@pytest.fixture(autouse=True)
def sealed_key(monkeypatch: pytest.MonkeyPatch) -> str:
    from tranibor_core.redaction import forget_secrets

    key = base64.b64encode(os.urandom(32)).decode()
    monkeypatch.setenv("TRANIBOR_SECRETS_KEKS", f"k1:{key}")
    forget_secrets()
    return key


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    tools = [
        {"name": "lookup", "description": "read", "annotations": {"readOnlyHint": True},
         "inputSchema": {"type": "object"}},
    ]  # fmt: skip
    fake = FakeMcpServer(tools=tools, token="vendor-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", fake)
    yield fake


async def _declare(client: AsyncClient, name: str = "vendor") -> None:
    body = {
        "name": name,
        "type": "mcp",
        "config": {"url": "https://vendor.test/mcp"},
        "secret_values": {"token": "vendor-key"},
    }
    assert (await client.post(CONNECTORS, json=body)).status_code == 201


async def _audited(action: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars().all()
        return [dict(row.payload or {}) for row in rows]


async def _contributor(client: AsyncClient, app: Any, email: str = "dev@northwind.dev") -> AsyncClient:
    await _member(client, email, "contributor", [])
    return await _session(app, email)


# ───────────────────────────── the migration ─────────────────────────────


def test_the_models_and_the_migration_carry_the_same_five_columns() -> None:
    from tranibor_api.db.models import ConnectorOperation, KnowledgeBase, OrgConnector

    assert {"data_class", "data_class_declared"} <= set(OrgConnector.__table__.columns.keys())
    assert {"data_class", "data_class_declared"} <= set(ConnectorOperation.__table__.columns.keys())
    assert "data_class" in KnowledgeBase.__table__.columns
    assert "data_class_declared" not in KnowledgeBase.__table__.columns
    migration = next(
        p
        for p in (Path(__file__).resolve().parents[1] / "src/tranibor_api/migrations/versions").glob("*.py")
        if "data_class_on_sources" in p.name
    )
    text = migration.read_text(encoding="utf-8")
    for table, column in [
        ("org_connectors", "data_class"),
        ("org_connectors", "data_class_declared"),
        ("connector_operations", "data_class"),
        ("connector_operations", "data_class_declared"),
        ("knowledge_bases", "data_class"),
    ]:
        assert f'("{table}", "{column}")' in text


def test_the_migration_adds_the_five_columns_empty_and_removes_them() -> None:
    """On SQLite, against tables that hold a row: upgrade adds the columns, null; downgrade drops them."""
    import importlib.util

    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = next(
        (Path(__file__).resolve().parents[1] / "src/tranibor_api/migrations/versions").glob(
            "*data_class_on_sources.py"
        )
    )
    spec = importlib.util.spec_from_file_location("data_class_on_sources", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # The parent is whatever head the main branch had when this was last rebased: the chain itself is
    # checked by the migration tests, so only this revision's own id is pinned here.
    assert module.revision == "8b4e1f6a3c97"
    assert module.down_revision

    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection:
        for table in ("org_connectors", "connector_operations", "knowledge_bases"):
            connection.execute(sa.text(f"CREATE TABLE {table} (id VARCHAR(36) PRIMARY KEY)"))
            connection.execute(sa.text(f"INSERT INTO {table} (id) VALUES ('a')"))
        with Operations.context(MigrationContext.configure(connection)):
            module.upgrade()
        columns = {t: {c["name"] for c in sa.inspect(connection).get_columns(t)} for t in module._TABLES}
        assert columns["org_connectors"] >= {"data_class", "data_class_declared"}
        assert columns["connector_operations"] >= {"data_class", "data_class_declared"}
        assert columns["knowledge_bases"] >= {"data_class"}
        assert connection.execute(sa.text("SELECT data_class FROM knowledge_bases")).scalar() is None
        with Operations.context(MigrationContext.configure(connection)):
            module.downgrade()
        assert "data_class" not in {c["name"] for c in sa.inspect(connection).get_columns("knowledge_bases")}


# ───────────────────────────── a connector and its operations ─────────────────────────────


async def test_a_connector_is_classified_read_back_cleared_and_audited(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    read = (await client.get(f"{CONNECTORS}/vendor")).json()
    assert read["data_class"] is None and read["data_class_declared"] is None

    done = await client.patch(f"{CONNECTORS}/vendor", json={"data_class": "secret"})
    assert done.status_code == 200, done.text
    assert done.json()["data_class"] == "secret"
    assert (await client.get(f"{CONNECTORS}/vendor")).json()["data_class"] == "secret"

    # saying it again records nothing; clearing it does
    assert (await client.patch(f"{CONNECTORS}/vendor", json={"data_class": "secret"})).status_code == 200
    cleared = await client.patch(f"{CONNECTORS}/vendor", json={"data_class": None})
    assert cleared.status_code == 200 and cleared.json()["data_class"] is None

    audited = await _audited("org.connector.data_class")
    assert [(p["previous"], p["data_class"], p["name"]) for p in audited] == [
        (None, "secret", "vendor"),
        ("secret", None, "vendor"),
    ]


async def test_a_value_outside_the_scale_is_a_422_naming_the_field(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    await client.post(f"{CONNECTORS}/vendor/discover")
    for url, body in [
        (f"{CONNECTORS}/vendor", {"data_class": "top-secret"}),
        (f"{CONNECTORS}/vendor/operations/lookup", {"data_class": "confidential"}),
    ]:
        refused = await client.patch(url, json=body)
        assert refused.status_code == 422, refused.text
        assert "data_class" in str(refused.json())
    await create_base(client)
    refused = await client.patch(f"{BASE}/architecture", json={"data_class": "restricted"})
    assert refused.status_code == 422 and "data_class" in str(refused.json())


async def test_an_operation_is_classified_and_audited(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    await _declare(client)
    assert (await client.post(f"{CONNECTORS}/vendor/discover")).status_code == 200
    operation = f"{CONNECTORS}/vendor/operations/lookup"
    done = await client.patch(operation, json={"data_class": "secret"})
    assert done.status_code == 200, done.text
    assert done.json()["data_class"] == "secret"
    listed = (await client.get(f"{CONNECTORS}/vendor")).json()["operations"]
    assert [(o["name"], o["data_class"]) for o in listed] == [("lookup", "secret")]
    # another field of the operation leaves the class alone
    kept = await client.patch(operation, json={"policy": "approval"})
    assert kept.json()["data_class"] == "secret"
    cleared = await client.patch(operation, json={"data_class": None})
    assert cleared.json()["data_class"] is None

    audited = await _audited("org.connector.operation.data_class")
    assert [(p["connector"], p["operation"], p["previous"], p["data_class"]) for p in audited] == [
        ("vendor", "lookup", None, "secret"),
        ("vendor", "lookup", "secret", None),
    ]


async def test_a_member_who_is_not_an_administrator_classifies_nothing(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    await _declare(client)
    await client.post(f"{CONNECTORS}/vendor/discover")
    await create_base(client)
    member = await _contributor(client, app)
    try:
        refused = [
            await member.patch(f"{CONNECTORS}/vendor", json={"data_class": "public"}),
            await member.patch(f"{CONNECTORS}/vendor/operations/lookup", json={"data_class": "public"}),
            await member.patch(f"{BASE}/architecture", json={"data_class": "public"}),
        ]
        assert [r.status_code for r in refused] == [403, 403, 403], [r.text for r in refused]
    finally:
        await member.aclose()
    assert (await client.get(f"{CONNECTORS}/vendor")).json()["data_class"] is None
    assert not await _audited("org.connector.data_class")


async def test_a_manager_group_member_does_not_classify_the_connector_they_configure(
    client: AsyncClient, project: dict[str, Any], app: Any, vendor: Any
) -> None:
    """Configuring a connector (ADR 0279) is not owning its data: the class stays the administrator's."""
    await _declare(client)
    member = await _contributor(client, app)
    assert (await client.post(f"{ORG}/groups", json={"slug": "ops", "name": "Ops"})).status_code == 201
    assert (
        await client.post(f"{ORG}/groups/ops/members", json={"email": "dev@northwind.dev"})
    ).status_code == 201
    assert (await client.patch(f"{CONNECTORS}/vendor", json={"manager_groups": ["ops"]})).status_code == 200
    try:
        ok = await member.patch(f"{CONNECTORS}/vendor", json={"description": "mine"})
        assert ok.status_code == 200, ok.text
        refused = await member.patch(f"{CONNECTORS}/vendor", json={"data_class": "public"})
        assert refused.status_code == 403, refused.text
    finally:
        await member.aclose()


# ───────────────────────────── a knowledge base ─────────────────────────────


async def test_a_knowledge_base_is_classified_read_back_and_audited(client: AsyncClient, admin: str) -> None:
    created = await create_base(client)
    assert created["data_class"] is None
    done = await client.patch(f"{BASE}/architecture", json={"data_class": "internal"})
    assert done.status_code == 200, done.text
    assert done.json()["data_class"] == "internal"
    assert (await client.get(f"{BASE}/architecture")).json()["data_class"] == "internal"
    assert (await client.get(BASE)).json()["items"][0]["data_class"] == "internal"
    # a patch that does not name it leaves it
    assert (await client.patch(f"{BASE}/architecture", json={"name": "Arch"})).json()[
        "data_class"
    ] == "internal"
    cleared = await client.patch(f"{BASE}/architecture", json={"data_class": None})
    assert cleared.status_code == 200 and cleared.json()["data_class"] is None
    audited = await _audited("knowledge.data_class")
    assert [(p["slug"], p["previous"], p["data_class"]) for p in audited] == [
        ("architecture", None, "internal"),
        ("architecture", "internal", None),
    ]


# ───────────────────────────── a plugin's server ─────────────────────────────


@pytest.fixture
def declared(tmp_path: Path) -> Iterator[Path]:
    """`hello` 1.0.0 whose server declares `internal` and whose `say_hello` declares `secret`, and a 1.1.0
    that declares `public` and `internal` instead; servers run in an in-memory cluster."""
    from tranibor_api.services.plugin_servers import use_plugin_runtime, use_plugin_transport
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    for version, server_class, op_class in (("1.0.0", "internal", "secret"), ("1.1.0", "public", "internal")):
        target = root / "hello" / version
        shutil.copytree(HELLO, target)
        manifest = target / "plugin.yaml"
        manifest.write_text(manifest.read_text().replace("version: 1.0.0", f"version: {version}"))
        descriptor = target / "servers" / "hello.yaml"
        text = descriptor.read_text().replace(
            "protocol: mcp-http", f"protocol: mcp-http\ndata_class: {server_class}"
        )
        text = text.replace(
            "- {name: say_hello, access: read, description: Returns a greeting.}",
            f"- {{name: say_hello, access: read, description: Returns a greeting., data_class: {op_class}}}",
        )
        descriptor.write_text(text)
    use_plugin_supply(OfflineDirectory(root))
    use_plugin_runtime(PluginServerRuntime(FakeKubernetesApi(), "plugins"))
    yield root
    use_plugin_runtime(None)
    use_plugin_transport(None)
    use_plugin_supply(None)


async def _install_version(client: AsyncClient, version: str) -> None:
    """Install 1.0.0, or upgrade to a later version: a second administrator approves either."""
    if version == "1.0.0":
        asked = await client.post(
            f"{ORG}/plugins/install", json={"source": "offline", "name": "hello", "version": version}
        )
    else:
        asked = await client.post(f"{ORG}/plugins/hello/upgrade", json={"version": version})
    assert asked.status_code == 202, asked.text
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{asked.json()['approval_id']}/approve")
    assert approved.status_code == 200, approved.text


def _classes(connector: dict[str, Any]) -> dict[str, tuple[str | None, str | None]]:
    return {
        "connector": (connector["data_class"], connector["data_class_declared"]),
        **{o["name"]: (o["data_class"], None) for o in connector["operations"]},
    }


async def _declared_of_operations() -> dict[str, str | None]:
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(ConnectorOperation))).scalars().all()
        return {row.name: row.data_class_declared for row in rows}


async def test_installing_a_server_copies_its_declared_classes_and_an_upgrade_keeps_the_administrator_s(
    client: AsyncClient, admin: str, declared: Path
) -> None:
    await _install_version(client, "1.0.0")
    connector = (await client.get(f"{CONNECTORS}/hello")).json()
    assert connector["data_class"] is None and connector["data_class_declared"] == "internal"
    assert await _declared_of_operations() == {
        "say_hello": "secret",
        "post_greeting": None,
        "set_greeting": None,
        "delete_greeting": None,
    }

    # the administrator classifies the connector and an operation
    await as_user(client, admin)
    assert (await client.patch(f"{CONNECTORS}/hello", json={"data_class": "public"})).status_code == 200
    op = await client.patch(f"{CONNECTORS}/hello/operations/say_hello", json={"data_class": "public"})
    assert op.status_code == 200 and op.json()["data_class"] == "public"

    # the upgrade refreshes what the server declares and leaves what the administrator set
    await _install_version(client, "1.1.0")
    await as_user(client, admin)
    after = (await client.get(f"{CONNECTORS}/hello")).json()
    assert after["data_class"] == "public", "the upgrade overwrote the administrator's value"
    assert after["data_class_declared"] == "public"
    assert {o["name"]: o["data_class"] for o in after["operations"]}["say_hello"] == "public"
    assert (await _declared_of_operations())["say_hello"] == "internal"


# ───────────────────────────── a project's floor ─────────────────────────────


async def _owner(email: str) -> None:
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = User(email=email, display_name="owner")
        session.add(user)
        await session.flush()
        session.add(Membership(user_id=user.id, org_id=org.id, role="project_owner"))


def _config(project: dict[str, Any], **changes: Any) -> dict[str, Any]:
    config = {k: v for k, v in project["config"].items() if v is not None and k != "data_class"}
    config.update(changes)
    return {"config": config}


async def test_a_project_owner_raises_the_floor_and_only_the_administrator_lowers_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    url = f"/api/v1/projects/{project['id']}"
    await _owner("owner@northwind.dev")
    await login(client, "owner@northwind.dev")

    # set, then raise: the owner may
    for value in ("internal", "secret"):
        done = await client.patch(url, json=_config(project, data_class=value))
        assert done.status_code == 200, done.text
        assert done.json()["config"]["data_class"] == value
    # an invalid value is refused by the configuration
    assert (await client.patch(url, json=_config(project, data_class="bogus"))).status_code == 422
    # lowering it, or leaving it out (which clears it), is not the owner's
    for body in (_config(project, data_class="internal"), _config(project)):
        refused = await client.patch(url, json=body)
        assert refused.status_code == 403, refused.text
        assert "floor" in refused.json()["detail"]
    assert (await client.get(url)).json()["config"]["data_class"] == "secret"

    # the organisation's administrator lowers it, then clears it
    await login(client, "admin@northwind.dev")
    lowered = await client.patch(url, json=_config(project, data_class="internal"))
    assert lowered.status_code == 200 and lowered.json()["config"]["data_class"] == "internal"
    cleared = await client.patch(url, json=_config(project))
    assert cleared.status_code == 200 and "data_class" not in cleared.json()["config"]
    changes = [p["changes"].get("data_class") for p in await _audited("project.update")]
    assert {"before": "internal", "after": "secret"} in changes


# ───────────────────────────── the resolvers ─────────────────────────────


def _row(**fields: Any) -> Any:
    return SimpleNamespace(**{"data_class": None, "data_class_declared": None, "restricted": False, **fields})


def test_a_connector_s_class_is_the_administrator_s_else_the_declared_else_the_default() -> None:
    from tranibor_api.services.data_classes import connector_class

    assert connector_class(_row(data_class="public", data_class_declared="secret"), "internal") == (
        "public",
        "administrator",
    )
    assert connector_class(_row(data_class_declared="secret"), "internal") == ("secret", "declared")
    assert connector_class(_row(data_class_declared="public"), "internal") == ("public", "declared")
    assert connector_class(_row(), "internal") == ("internal", "default")
    assert connector_class(_row(), "secret") == ("secret", "default")


def test_an_operation_s_class_follows_the_administrator_then_what_raises_its_connector_s() -> None:
    from tranibor_api.services.data_classes import operation_class

    secret_by_admin = _row(data_class="secret")
    # the administrator's value on the operation wins in either direction
    assert operation_class(_row(data_class="public"), secret_by_admin, "internal") == (
        "public",
        "administrator",
    )
    assert operation_class(_row(data_class="secret"), _row(data_class="public"), "internal") == (
        "secret",
        "administrator",
    )
    # nothing of its own: its connector's, whichever way that was decided
    assert operation_class(_row(), secret_by_admin, "internal") == ("secret", "connector")
    assert operation_class(_row(), _row(data_class_declared="public"), "internal") == ("public", "connector")
    assert operation_class(_row(), _row(), "internal") == ("internal", "connector")
    # a declared class says the operation is more sensitive than its server: it raises
    assert operation_class(_row(data_class_declared="secret"), _row(), "internal") == ("secret", "declared")
    # ... and never lowers what the connector is, by the administrator or by default
    assert operation_class(_row(data_class_declared="public"), secret_by_admin, "internal") == (
        "secret",
        "connector",
    )
    assert operation_class(_row(data_class_declared="public"), _row(), "internal") == (
        "internal",
        "connector",
    )
    # equal to the connector's: the connector's
    assert operation_class(_row(data_class_declared="internal"), _row(), "internal") == (
        "internal",
        "connector",
    )


def test_a_knowledge_base_is_its_own_class_else_the_default_and_a_restricted_one_is_at_least_secret() -> None:
    from tranibor_api.services.data_classes import knowledge_base_class

    assert knowledge_base_class(_row(), "internal") == ("internal", "default")
    assert knowledge_base_class(_row(data_class="public"), "internal") == ("public", "administrator")
    assert knowledge_base_class(_row(data_class="secret"), "public") == ("secret", "administrator")
    assert knowledge_base_class(_row(restricted=True), "internal") == ("secret", "restricted")
    assert knowledge_base_class(_row(restricted=True, data_class="public"), "internal") == (
        "secret",
        "restricted",
    )
    assert knowledge_base_class(_row(restricted=True, data_class="secret"), "internal") == (
        "secret",
        "administrator",
    )


def test_a_project_floor_is_its_own_class_and_never_below_the_default() -> None:
    from tranibor_api.services.data_classes import project_floor

    assert project_floor({}, "internal") == ("internal", "default")
    assert project_floor(None, "public") == ("public", "default")
    assert project_floor({"data_class": "secret"}, "internal") == ("secret", "project")
    assert project_floor({"data_class": "internal"}, "internal") == ("internal", "project")
    assert project_floor({"data_class": "public"}, "internal") == ("internal", "default")


def test_the_default_class_is_the_organisation_s_setting_else_the_core_s() -> None:
    from tranibor_api.services.data_classes import default_class

    assert default_class({}) == "internal" and default_class(None) == "internal"
    assert default_class({"data_policy": {"default_class": "secret"}}) == "secret"
    assert default_class({"data_policy": {"default_class": "bogus"}}) == "internal"
    assert default_class({"data_policy": "off"}) == "internal"
