# SPDX-License-Identifier: Apache-2.0
"""A fake mailbox server, the connector that reaches it and what a pass left (S112-63)."""

from __future__ import annotations

import base64
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

OPERATIONS = ("list_messages", "read_message", "read_attachment")
AT = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


def message(uid: int, sender: str = "ada@example.org", **over: Any) -> dict[str, Any]:
    ident = f"<m{uid}@example.org>"
    return {
        "uid": uid,
        "message_id": ident,
        "thread_id": ident,
        "from": {"email": sender, "name": "Ada"},
        "subject": f"Quote {uid}",
        "at": (AT + timedelta(minutes=uid)).isoformat(),
        "automatic": False,
        "text": f"message {uid}",
        "attachments": [],
    } | over


def reply(uid: int, to: int, sender: str = "ada@example.org", **over: Any) -> dict[str, Any]:
    return message(uid, sender, thread_id=f"<m{to}@example.org>", **over)


class Mailbox:
    """A server of a mailbox: the answers of `mailbox-message.schema.json`."""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.validity = "7"
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.refusing = ""
        self.unreachable = False
        self.files: dict[tuple[int, str], bytes] = {}
        self.on_call: Callable[[str, dict[str, Any]], None] | None = None

    def add(self, *messages: dict[str, Any]) -> None:
        self.messages.extend(messages)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        from tranibor_adapters.mcp import McpError

        self.calls.append((name, arguments))
        if self.on_call is not None:
            self.on_call(name, arguments)
        if self.unreachable:
            raise McpError("connection refused")
        if self.refusing:
            return {"content": [{"type": "text", "text": self.refusing}], "isError": True}
        latest = max((m["uid"] for m in self.messages), default=0)
        answer: dict[str, Any] = {"uid_validity": self.validity, "latest_uid": latest, "messages": []}
        if name == "list_messages" and not arguments.get("latest"):
            after = [m for m in self.messages if m["uid"] > arguments["after_uid"]]
            answer["messages"] = [
                {k: v for k, v in m.items() if k not in ("text", "attachments")}
                for m in sorted(after, key=lambda m: m["uid"])[: arguments["limit"]]
            ]
        elif name == "read_message":
            answer["messages"] = [m for m in self.messages if m["uid"] == arguments["uid"]]
        elif name == "read_attachment":
            data = self.files[(arguments["uid"], arguments["part"])]
            answer = {
                "name": "x",
                "media_type": "application/octet-stream",
                "content_base64": base64.b64encode(data).decode(),
            }
        return {"content": [], "structuredContent": answer, "isError": False}


@pytest.fixture
def box(monkeypatch: pytest.MonkeyPatch) -> Mailbox:
    mailbox = Mailbox()

    async def client(*_args: Any, **_kwargs: Any) -> Mailbox:
        return mailbox

    monkeypatch.setattr("tranibor_api.services.broker.connector_client", client)
    return mailbox


async def mail_connector(
    project_id: str,
    name: str = "desk-mail",
    *,
    reserved: bool = True,
    policy: str = "allowed",
    attachment_policy: str | None = None,
    plugin: str = "mailbox",
) -> str:
    from tranibor_api.db.models import ConnectorOperation, OrgConnector, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        project = await session.get_one(Project, project_id)
        row = OrgConnector(
            org_id=project.org_id,
            name=name,
            kind="mcp",
            type="mcp",
            config={"address": "desk@example.org"},
            exclusive_project_id=project.id if reserved else None,
            created_by="admin@northwind.dev",
            status="ok",
            plugin_server={
                "plugin": plugin,
                "url": "http://mailbox.invalid/mcp",
                "operations": {op: {"name": op, "access": "read"} for op in OPERATIONS},
                "messages": {
                    "list": "list_messages",
                    "read": "read_message",
                    "attachment": "read_attachment",
                },
            },
        )
        session.add(row)
        await session.flush()
        for op in OPERATIONS:
            session.add(
                ConnectorOperation(
                    org_id=project.org_id,
                    connector_id=row.id,
                    name=op,
                    access="read",
                    policy=attachment_policy if op == "read_attachment" and attachment_policy else policy,
                    groups=[],
                )
            )
        return str(row.id)


async def poll_mail(project: dict[str, Any], *, at: datetime = NOW) -> dict[str, Any]:
    from tranibor_api.services import mail_requests

    return dict((await mail_requests.poll(project["id"], now=at))["triggers"])


async def rows_of(model: Any, *where: Any) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def items_of(project: dict[str, Any]) -> list[Any]:
    from tranibor_api.db.models import WorkItem

    rows = await rows_of(WorkItem, WorkItem.project_id == project["id"])
    return sorted(rows, key=lambda r: r.title)
