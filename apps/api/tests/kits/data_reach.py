"""What the data-class tests share (S106-13, ADR 0351): a connector with operations of chosen classes, an
agent that reaches it, a policy in a mode, a catalogue row that attests what a model does with data."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

ORG = "/api/v1/orgs/northwind"
CONNECTORS = f"{ORG}/connectors"
POLICY = f"{ORG}/data-policy"

#: What a vendor's server lists: two reads and one write.
TOOLS: list[dict[str, Any]] = [
    {"name": "lookup", "description": "reads", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
    {"name": "payslip", "description": "reads", "annotations": {"readOnlyHint": True},
     "inputSchema": {"type": "object"}},
    {"name": "hire", "description": "writes", "inputSchema": {"type": "object"}},
]  # fmt: skip

#: A model that keeps nothing, under a contract: it may serve every class.
ATTESTED = {"retention_days": 0, "assurance": "contract", "hosting": "vendor"}
#: Keeps nothing, but only says so itself: fit for `internal`, not for `secret` (default rules).
DECLARED = {"retention_days": 0, "assurance": "declared", "hosting": "vendor"}
#: The gateway's own prices, so that the catalogue row is a priced one.
PRICED = {"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002}


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(t) for t in TOOLS], token="vendor-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    yield server


async def connect(
    client: AsyncClient,
    name: str = "hr-suite",
    *,
    data_class: str | None = None,
    operations: dict[str, str | None] | None = None,
) -> None:
    """A connector declared and discovered, every operation open (`allowed`), the connector's class and the
    classes of some operations set by the administrator."""
    body = {
        "name": name,
        "type": "mcp",
        "config": {"url": f"https://{name}.test/mcp"},
        "secret_values": {"token": "vendor-key"},
    }
    assert (await client.post(CONNECTORS, json=body)).status_code == 201
    assert (await client.post(f"{CONNECTORS}/{name}/discover")).status_code == 200
    for tool in TOOLS:
        opened = await client.patch(
            f"{CONNECTORS}/{name}/operations/{tool['name']}", json={"policy": "allowed"}
        )
        assert opened.status_code == 200, opened.text
    await classify(client, name, data_class, operations)


async def classify(
    client: AsyncClient,
    name: str,
    data_class: str | None = None,
    operations: dict[str, str | None] | None = None,
) -> None:
    if data_class is not None:
        done = await client.patch(f"{CONNECTORS}/{name}", json={"data_class": data_class})
        assert done.status_code == 200, done.text
    for operation, klass in (operations or {}).items():
        done = await client.patch(f"{CONNECTORS}/{name}/operations/{operation}", json={"data_class": klass})
        assert done.status_code == 200, done.text


async def agent(
    client: AsyncClient,
    slug: str = "helper",
    *,
    connector: str | list[str] | None = None,
    tools: list[str] | None = None,
    knowledge: list[str] | None = None,
) -> None:
    """A prompt agent whose version names connectors and some of their tools, and some knowledge bases."""
    spec: dict[str, Any] = {"instructions": "Be brief.", "runtime": {"kind": "prompt"}}
    if connector is not None:
        names = [connector] if isinstance(connector, str) else connector
        spec["mcp_servers"] = [{"connector": n, "tools": tools or ["*"]} for n in names]
    if knowledge:
        spec["knowledge"] = [{"slug": s} for s in knowledge]
    created = await client.post(f"{ORG}/agents", json={"slug": slug, "display_name": slug, "spec": spec})
    assert created.status_code == 201, created.text


async def policy(client: AsyncClient, mode: str, default_class: str = "internal", **rules: Any) -> None:
    from tranibor_core.data_classes import DEFAULT_RULES

    body = {
        "mode": mode,
        "default_class": default_class,
        "rules": {k: [dict(a) for a in v] for k, v in {**DEFAULT_RULES, **rules}.items()},
    }
    done = await client.put(POLICY, json=body)
    assert done.status_code == 200, done.text


async def attest(model_name: str, handling: dict[str, Any] | None = None, **row: Any) -> None:
    """A priced, enabled catalogue row for `model_name`, with what an administrator attests of its data
    handling (none: the row states nothing, so every fact is unknown)."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.models.gateway import ModelCatalogueRow
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(
                org_id=organisation.id,
                model_name=model_name,
                display_name=model_name,
                source="gateway",
                enabled=True,
                allowed_roles=[],
                usages=["agent"],
                notes="",
                gateway_facts=dict(PRICED),
                data_handling_override=handling,
                **row,
            )
        )


async def checks() -> list[dict[str, Any]]:
    """The `tranibor.security.data_class_checked` events recorded so far, oldest first."""
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(Event)
            .where(Event.type == "tranibor.security.data_class_checked")
            .order_by(Event.ts, Event.id)
        )
        return [dict(e.payload) for e in rows.scalars()]


async def floor(client: AsyncClient, project: dict[str, Any], data_class: str) -> None:
    """The project's own minimum class, set by the organisation's administrator."""
    config = {k: v for k, v in project["config"].items() if v is not None and k != "data_class"}
    config["data_class"] = data_class
    done = await client.patch(f"/api/v1/projects/{project['id']}", json={"config": config})
    assert done.status_code == 200, done.text
