"""A remote MCP server may say the class of what it serves (S106-24, ADR 0351 §2-3).

Each test names the link it holds and fails without it: the reading of `_meta["tranibor/data-class"]` on every
shape; a discovery stores it as the *declared* class of the operations and of the connector (server level,
else the highest of the tools when all declare); a later discovery refreshes it and never touches the
administrator's `data_class`; an unusable value never fails a discovery; a plugin's descriptor wins over
`_meta`.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

KEY = "tranibor/data-class"
ORG = "/api/v1/orgs/northwind"
CONNECTORS = f"{ORG}/connectors"


def _tool(name: str, declared: object = None, *, meta: object = "absent") -> dict[str, Any]:
    tool: dict[str, Any] = {
        "name": name,
        "description": name,
        "annotations": {"readOnlyHint": True},
        "inputSchema": {"type": "object"},
    }
    if meta != "absent":
        tool["_meta"] = meta
    elif declared is not None:
        tool["_meta"] = {KEY: declared}
    return tool


@pytest.fixture
def vendor(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    fake = FakeMcpServer(tools=[], token="vendor-key")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", fake)
    yield fake


async def _declare(client: AsyncClient) -> None:
    body = {
        "name": "vendor",
        "type": "mcp",
        "config": {"url": "https://vendor.test/mcp"},
        "secret_values": {"token": "vendor-key"},
    }
    assert (await client.post(CONNECTORS, json=body)).status_code == 201


async def _discover(client: AsyncClient) -> dict[str, Any]:
    assert (await client.post(f"{CONNECTORS}/vendor/discover")).status_code == 200
    return (await client.get(f"{CONNECTORS}/vendor")).json()


async def _declared(read: dict[str, Any]) -> dict[str, str | None]:
    """The operations' declared classes, read from the rows (the contract shows the connector's only)."""
    from sqlalchemy import select
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    del read
    async with session_scope() as session:
        rows = (await session.execute(select(ConnectorOperation))).scalars()
        return {o.name: o.data_class_declared for o in rows}


@pytest.mark.parametrize(
    ("meta", "expected"),
    [
        ({KEY: "public"}, "public"),
        ({KEY: "internal"}, "internal"),
        ({KEY: "secret"}, "secret"),
        ({KEY: "restricted"}, None),
        ({KEY: "SECRET"}, None),
        ({KEY: 3}, None),
        ({KEY: None}, None),
        ({KEY: ["secret"]}, None),
        ({}, None),
        ({"other": "secret"}, None),
        (None, None),
        ("secret", None),
        (["secret"], None),
    ],
)
def test_declared_class_of_every_shape(meta: object, expected: str | None) -> None:
    from tranibor_api.services.data_classes import declared_class_of

    assert declared_class_of(meta) == expected


async def test_tools_that_carry_the_key_fill_the_operations_declared_class(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    vendor.tools = [_tool("lookup", "public"), _tool("export", "secret"), _tool("ping")]
    await _declare(client)
    read = await _discover(client)
    assert await _declared(read) == {"lookup": "public", "export": "secret", "ping": None}
    assert all(o["data_class"] is None for o in read["operations"])


async def test_the_server_level_value_is_the_connectors_declared_class(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    vendor.tools = [_tool("lookup", "public"), _tool("ping")]
    vendor.initialize_meta = {KEY: "secret"}
    await _declare(client)
    read = await _discover(client)
    assert read["data_class_declared"] == "secret" and read["data_class"] is None


async def test_without_a_server_value_the_highest_of_the_tools_when_every_tool_declares(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    vendor.tools = [_tool("lookup", "public"), _tool("export", "internal")]
    await _declare(client)
    assert (await _discover(client))["data_class_declared"] == "internal"
    # one tool says nothing: the connector's declared class stays as it was
    vendor.tools = [_tool("lookup", "secret"), _tool("export")]
    assert (await _discover(client))["data_class_declared"] == "internal"


async def test_a_later_discovery_refreshes_and_clears_and_never_touches_the_administrators_class(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    vendor.tools = [_tool("lookup", "secret")]
    vendor.initialize_meta = {KEY: "secret"}
    await _declare(client)
    first = await _discover(client)
    assert first["data_class_declared"] == "secret" and await _declared(first) == {"lookup": "secret"}
    assert (await client.patch(f"{CONNECTORS}/vendor", json={"data_class": "public"})).status_code == 200
    assert (
        await client.patch(f"{CONNECTORS}/vendor/operations/lookup", json={"data_class": "public"})
    ).status_code == 200

    vendor.tools = [_tool("lookup", "internal")]
    vendor.initialize_meta = {}
    second = await _discover(client)
    assert await _declared(second) == {"lookup": "internal"} and second["data_class_declared"] == "internal"

    vendor.tools = [_tool("lookup")]
    third = await _discover(client)
    assert await _declared(third) == {"lookup": None} and third["data_class_declared"] is None
    assert third["data_class"] == "public"
    assert [o["data_class"] for o in third["operations"]] == ["public"]


async def test_an_unusable_value_is_ignored_and_never_fails_the_discovery(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    vendor.tools = [
        _tool("a", "restricted"),
        _tool("b", 7),
        _tool("c", meta="not a mapping"),
        _tool("d", meta={KEY: ["secret"]}),
        _tool("e", "internal"),
    ]
    vendor.initialize_meta = {KEY: {"nested": "secret"}}
    await _declare(client)
    read = await _discover(client)
    assert await _declared(read) == {"a": None, "b": None, "c": None, "d": None, "e": "internal"}
    assert read["data_class_declared"] is None and read["status"] == "ok"


async def test_the_resolvers_give_the_declared_class_and_its_source_after_a_discovery(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import ConnectorOperation, OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.data_classes import connector_class, operation_class

    vendor.tools = [_tool("lookup", "secret"), _tool("ping")]
    vendor.initialize_meta = {KEY: "public"}
    await _declare(client)
    await _discover(client)
    async with session_scope() as session:
        connector = (await session.execute(select(OrgConnector))).scalars().one()
        ops = {o.name: o for o in (await session.execute(select(ConnectorOperation))).scalars()}
        assert connector_class(connector, "internal") == ("public", "declared")
        # an operation declared more sensitive than its server raises; a silent one is its connector's
        assert operation_class(ops["lookup"], connector, "internal") == ("secret", "declared")
        assert operation_class(ops["ping"], connector, "internal") == ("public", "connector")
        # the administrator's value wins in either direction
        connector.data_class = "secret"
        assert connector_class(connector, "internal") == ("secret", "administrator")


async def test_a_plugin_descriptors_declared_value_wins_over_meta(
    client: AsyncClient, project: dict[str, Any], vendor: Any
) -> None:
    from sqlalchemy import select
    from tranibor_adapters.mcp import McpTool
    from tranibor_api.db.models import ConnectorOperation, Organization, OrgConnector
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.connector_discovery import apply_listing

    vendor.tools = [_tool("lookup")]
    await _declare(client)
    await _discover(client)
    tools = [
        McpTool(name="lookup", read_only=True, meta={KEY: "secret"}),
        McpTool(name="other", read_only=True, meta={KEY: "secret"}),
    ]
    async with session_scope() as session:
        connector = (await session.execute(select(OrgConnector))).scalars().one()
        organisation = await session.get(Organization, connector.org_id)
        connector.plugin_server = {
            "operations": {
                "lookup": {"access": "read", "data_class": "public"},
                "other": {"access": "read"},
            },
            "data_class": "internal",
        }
        await apply_listing(
            session, organisation, connector, tools, None, initialized={"_meta": {KEY: "secret"}}
        )
        ops = {o.name: o for o in (await session.execute(select(ConnectorOperation))).scalars()}
        # the descriptor's value for what it declares; `_meta` fills what it leaves undeclared
        assert ops["lookup"].data_class_declared == "public"
        assert ops["other"].data_class_declared == "secret"
        assert connector.data_class_declared == "internal"
        # and a descriptor that declares nothing leaves the server's word to fill it
        connector.plugin_server = {"operations": {"lookup": {"access": "read"}, "other": {"access": "read"}}}
        await apply_listing(
            session, organisation, connector, tools, None, initialized={"_meta": {KEY: "secret"}}
        )
        assert connector.data_class_declared == "secret"
        assert ops["lookup"].data_class_declared == "secret"
