"""What the tests of an action that carries a file share (ADR 0395 point 5, S112-61): a plugin's server whose
`send` takes files, run by the fake of an MCP server, and a work item with outputs in the object store."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_adapters.fakes.mcp import FakeMcpServer

#: A text in every file of these tests, and what it looks like once encoded: neither is ever written.
MARKER = b"MARKER-7f3a9c2e51d84b60-the-content-of-the-quote"
PDF = b"%PDF-1.7\n" + MARKER + b"\n" + bytes(range(256)) + b"\n%%EOF"
CONNECTOR = "post"
FILE = {"type": "object", "format": "artifact"}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "to": {"type": "string"},
        "attachment": FILE,
        "others": {"type": "array", "items": FILE},
    },
}


def traces(data: bytes = PDF) -> list[str]:
    """What would betray that a file's content was written somewhere: the text, and pieces of its base64."""
    encoded = base64.b64encode(data).decode("ascii")
    return [MARKER.decode(), base64.b64encode(MARKER).decode()[4:40], encoded[:32], encoded[20:52]]


@pytest.fixture
def post(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeMcpServer]:
    """The plugin's server, in memory."""
    from tranibor_api.services import plugin_servers

    async def endpoint(_session: Any, instance: Any) -> tuple[str, str] | None:
        return ("http://post.test/mcp", "server-token") if instance.plugin_server else None

    fake = FakeMcpServer(tools=[{"name": "send"}], gestures={"send": lambda _a: {"message_id": "m-1"}})
    monkeypatch.setattr(plugin_servers, "server_endpoint", endpoint)
    plugin_servers.use_plugin_transport(fake.transport())
    yield fake
    plugin_servers.use_plugin_transport(None)


async def declare_post(
    project_id: str, *, policy: str = "approval", schema: dict[str, Any] | None = None, **columns: Any
) -> None:
    """The connector `post` of the project's organisation, a plugin's server unless `columns` say else."""
    from tranibor_api.db.models import ConnectorOperation, OrgConnector, Project
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, project_id)
        assert project is not None
        server = {
            "url": "http://post.test/mcp",
            "plugin": "post",
            "operations": {"send": {"access": "write"}},
        }
        row = OrgConnector(
            org_id=project.org_id,
            name=CONNECTOR,
            kind="mcp",
            config={"url": "https://post.example.com/mcp"},
            **{"type": "mcp", "plugin_server": server, **columns},
        )
        session.add(row)
        await session.flush()
        session.add(
            ConnectorOperation(
                org_id=project.org_id,
                connector_id=row.id,
                name="send",
                access="write",
                policy=policy,
                input_schema=SCHEMA if schema is None else schema,
            )
        )


async def add_file(
    item_id: str,
    name: str,
    data: bytes = PDF,
    *,
    version: int = 1,
    media_type: str = "application/pdf",
    restricted: bool = False,
) -> None:
    from tranibor_api.db.models import ArtifactRecord, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store
    from tranibor_api.services.artifacts import artifact_digest

    key = f"tests/{item_id}/{name}/{version}"
    await object_store().put(key, data, media_type)
    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        from tranibor_api.db.models import Project

        project = await session.get(Project, item.project_id)
        assert project is not None
        session.add(
            ArtifactRecord(
                org_id=project.org_id,
                work_item_id=item_id,
                name=name,
                version=version,
                type="file",
                kind="output",
                run_id="run-x",
                stage="refine",
                attempt=1,
                media_type=media_type,
                digest=artifact_digest(data),
                size=len(data),
                storage_key=key,
                restricted=restricted,
            )
        )


def action_spec(arguments: dict[str, Any] | None = None, **more: Any) -> dict[str, Any]:
    """A transition's action that sends the output `quote`."""
    sent = {"to": "lea@acme.test", "attachment": {"artifact": "quote"}} if arguments is None else arguments
    call = {"connector": CONNECTOR, "operation": "send", "arguments": sent}
    return {
        "kind": "mail.send",
        "title": "Send the quote",
        "effects": [{"effect": "connector.call", "with": call}],
        **more,
    }


async def every_row() -> str:
    """Every row of every table, as one text."""
    from tranibor_api.db.base import Base
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        written: list[str] = []
        for table in Base.metadata.sorted_tables:
            written.extend(repr(tuple(row)) for row in (await session.execute(select(table))).all())
    assert written
    return "\n".join(written)
