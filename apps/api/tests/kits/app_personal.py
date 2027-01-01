"""An app a member installs for themselves (S112-76, ADR 0401): the plugin `my-day`, its two connectors that
answer a person only (a mailbox and a diary, one invented supplier, `user_consent` and nothing else), and the
steps a test plays: connect, install, start, ask, press, propose, call."""

from __future__ import annotations

import itertools
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from tranibor_adapters.fakes.oauth_provider import FakeOAuthProvider

from ..agent_scopes_kit import ADMIN, add_member, as_user
from . import app_scenes as screens
from .connected_accounts import _consent, _consent_config

ORG = "/api/v1/orgs/northwind"
PERSONAL = f"{ORG}/personal-apps"
ME, OTHER = "robin@northwind.dev", "sam@northwind.dev"
_PLUGINS = Path(__file__).resolve().parents[4] / "tests" / "fixtures" / "plugins"
_KEYS = itertools.count(1)

_READ = {"readOnlyHint": True}
TOOLS = [
    {"name": "list_messages", "description": "messages", "annotations": _READ},
    {"name": "read_message", "description": "one message", "annotations": _READ},
    {"name": "search_messages", "description": "a read the app does not ask", "annotations": _READ},
    {"name": "list_events_with", "description": "events", "annotations": _READ},
    *(
        {
            "name": name,
            "description": name,
            "inputSchema": {
                "type": "object",
                "properties": {key: {"type": "string"} for key in ("action_key", "message_id", "to", "text")},
            },
        }
        for name in ("draft_reply", "send_reply")
    ),
]
READS = {"mailbox": ["list_messages", "read_message"], "diary": ["list_events_with"]}
WRITES = ["send_reply", "draft_reply"]

APP: dict[str, Any] = {
    "apiVersion": "tranibor/v1",
    "kind": "App",
    "metadata": {
        "name": "my-day",
        "display": "My day",
        "description": "Who wrote, and what to answer.",
        "language": "en",
        "currency": "EUR",
        "icon": "apps/icon.png",
    },
    "template": "my-day",
    "settings": {"type": "object", "properties": {"signature": {"type": "string"}}},
    "roles": {"owner": {"display": "Me", "answers_for": ["owner"]}},
    "needs": {
        "connectors": [
            {
                "name": "mailbox",
                "server": "plugin:mailbox/mailbox",
                "as": "person",
                "reads": READS["mailbox"],
                "operations": WRITES,
                "unshown": {"send_reply": ["message_id"], "draft_reply": ["message_id"]},
            },
            {
                "name": "diary",
                "server": "plugin:diary/diary",
                "as": "person",
                "reads": READS["diary"],
            },
        ]
    },
    "screens": [
        {
            "id": "today",
            "title": "Today",
            "icon": "sun",
            "blocks": [
                {
                    "id": "answers",
                    "type": "decisions",
                    "source": {"workflow": "reply", "states": ["drafted"]},
                    "card": {
                        "title": "{fields.subject}",
                        "subtitle": "{fields.sender}",
                        "text": "fields.reply",
                    },
                    "choices": [
                        {
                            "id": "send",
                            "label": "Send",
                            "transition": "t-approve",
                            "edit": [{"field": "reply", "from": "outputs.reply"}],
                        },
                        {
                            "id": "keep",
                            "label": "Keep as a draft",
                            "transition": "t-keep",
                            "edit": [{"field": "reply", "from": "outputs.reply"}],
                        },
                    ],
                },
                {
                    "id": "new",
                    "type": "start",
                    "start": {
                        "workflow": "reply",
                        "label": "Answer",
                        "fields": ["sender", "message_id", "subject"],
                    },
                },
            ],
        }
    ],
}


def _call(operation: str) -> dict[str, Any]:
    arguments = {name: f"{{{{ params.{name} }}}}" for name in ("message_id", "to", "text")}
    with_ = {"connector": "mailbox", "operation": operation, "arguments": arguments}
    return {"effect": "connector.call", "with": with_}


def _sends(key: str, from_: str, to: str, operation: str) -> dict[str, Any]:
    return {
        "id": key,
        "from": from_,
        "to": to,
        "by": "platform",
        "on_fail": {"to": "drafted", "max_attempts": 2, "escalate_to": "drafted"},
        "action": {
            "kind": "mail.send",
            "title": "Reply to {{ fields.sender }}",
            "params": {
                "to": "{{ fields.sender }}",
                "text": "{{ fields.reply }}",
                "message_id": "{{ fields.message_id }}",
            },
            "effects": [_call(operation)],
        },
    }


def _form() -> dict[str, Any]:
    return {"form": {"type": "object", "required": ["reply"], "properties": {"reply": {"type": "string"}}}}


WORKFLOW: dict[str, Any] = {
    "apiVersion": "tranibor/v1",
    "kind": "Workflow",
    "metadata": {
        "name": "reply",
        "version": 1,
        "inputs": {
            "type": "object",
            "properties": {name: {"type": "string"} for name in ("sender", "message_id", "subject", "reply")},
        },
    },
    "actors": {
        "writer": {"type": "agent", "role": "brief"},
        "owner": {"type": "human", "group": "owner"},
        "platform": {"type": "system"},
    },
    "states": {
        "new": {"display": "New"},
        "drafted": {"display": "Drafted", "kind": "wait"},
        "approved": {"display": "Approved"},
        "kept": {"display": "Kept"},
        "sent": {"display": "Sent", "terminal": True},
        "saved": {"display": "Saved", "terminal": True},
    },
    "transitions": [
        {"id": "t-draft", "from": "new", "to": "drafted", "by": "writer", "outputs": ["reply"]},
        {"id": "t-approve", "from": "drafted", "to": "approved", "by": "owner", "task": _form()},
        {"id": "t-keep", "from": "drafted", "to": "kept", "by": "owner", "task": _form()},
        _sends("t-send", "approved", "sent", "send_reply"),
        _sends("t-save", "kept", "saved", "draft_reply"),
    ],
}


#: A second app of the same plugin with no need `as: person`: made for customers.
PLAIN: dict[str, Any] = {
    **APP,
    "metadata": {**APP["metadata"], "name": "plain-day"},
    "needs": {"connectors": []},
}


def write_plugin(
    root: Path,
    app: dict[str, Any] | None = None,
    workflow: dict[str, Any] | None = None,
    version: str = "1.0.0",
) -> None:
    target = root / "my-day" / version
    (target / "apps").mkdir(parents=True)
    (target / "templates" / "my-day" / "workflows").mkdir(parents=True)
    shutil.copy(_PLUGINS / "field-desk" / "apps" / "field-desk" / "icon.png", target / "apps" / "icon.png")
    documents = {
        "plugin.yaml": {
            "apiVersion": "tranibor/v1",
            "kind": "Plugin",
            "metadata": {
                "name": "my-day",
                "version": version,
                "publisher": "GRAAL.SYSTEMS SAS",
                "license": "Apache-2.0",
                "description": "A test plugin whose app a member installs for themselves.",
                "core": ">=0.34.0",
            },
            "requires": {"plugins": [], "connectors": {}},
            "contents": {
                "templates": ["templates/my-day"],
                "apps": ["apps/my-day.yaml", "apps/plain-day.yaml"],
            },
        },
        "apps/my-day.yaml": app or APP,
        "apps/plain-day.yaml": PLAIN,
        "templates/my-day/manifest.yaml": {
            "apiVersion": "tranibor/v1",
            "kind": "Template",
            "metadata": {"name": "my-day", "version": "1.0.0", "display": "My day", "description": "Mine."},
            "requires": {"connectors": {}},
            "defaults": {"workflows": ["workflows/reply.yaml"], "default_workflow": "reply"},
            "inputs": [{"name": "signature", "type": "string"}],
            "steps": [],
        },
        "templates/my-day/workflows/reply.yaml": workflow or WORKFLOW,
    }
    for name, document in documents.items():
        (target / name).write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")


@pytest.fixture
def supplier(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    server = FakeMcpServer(tools=[dict(o) for o in TOOLS], accepts=lambda _bearer: True)
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", server)
    yield server


async def sign_in(app: Any, email: str) -> AsyncClient:
    client = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await as_user(client, email)
    return client


@pytest.fixture
async def world(
    client: AsyncClient,
    admin: str,
    app: Any,
    tmp_path: Path,
    provider: FakeOAuthProvider,
    supplier: Any,
    sealed_store: None,
    request: pytest.FixtureRequest,
) -> Any:
    """The plugin installed, both connectors declared and discovered with the administrator's account, which
    is then disconnected; two members, `robin` (connected) and `sam`, whose role creates no project."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    # A test module that installs a variant of the app names it `APP_DOCUMENTS`.
    write_plugin(tmp_path / "plugins", *getattr(request.module, "APP_DOCUMENTS", (APP, WORKFLOW)))
    use_plugin_supply(OfflineDirectory(tmp_path / "plugins"))
    await as_user(client, ADMIN)
    body = {"source": "offline", "name": "my-day", "version": "1.0.0"}
    asked = await client.post(f"{ORG}/plugins/install", json=body)
    assert asked.status_code == 201, asked.text
    config = _consent_config() | {"identity_modes": ["user_consent"]}
    for name, operations in (
        ("mailbox", [*READS["mailbox"], "search_messages", *WRITES]),
        ("diary", READS["diary"]),
    ):
        made = await client.post(f"{ORG}/connectors", json={"name": name, "type": "mcp", "config": config})
        assert made.status_code == 201, made.text
        await _consent(client, provider, [], name)
        found = await client.post(f"{ORG}/connectors/{name}/discover")
        assert found.status_code == 200, found.text
        for operation in operations:
            write = operation in WRITES
            rule: dict[str, Any] = {"policy": "after_person" if write else "allowed"}
            if write:
                rule["platform_arguments"] = ["action_key"]
            opened = await client.patch(f"{ORG}/connectors/{name}/operations/{operation}", json=rule)
            assert opened.status_code == 200, opened.text
        gone = await client.delete(f"/api/v1/me/connected-accounts/{name}", params={"org": "northwind"})
        assert gone.status_code in {200, 204}, gone.text
    await add_member(client, ME, "viewer")
    await add_member(client, OTHER, "viewer")
    mine = await sign_in(app, ME)
    other = await sign_in(app, OTHER)
    supplier.received.clear()
    supplier.calls.clear()
    yield World(client, mine, other, provider, supplier)
    await mine.aclose()
    await other.aclose()
    use_plugin_supply(None)


class World:
    def __init__(
        self,
        admin: AsyncClient,
        mine: AsyncClient,
        other: AsyncClient,
        provider: FakeOAuthProvider,
        supplier: Any,
    ) -> None:
        self.admin, self.mine, self.other = admin, mine, other
        self.provider, self.supplier = provider, supplier

    async def connect(self, client: AsyncClient | None = None) -> None:
        for name in ("mailbox", "diary"):
            await _consent(client or self.mine, self.provider, [], name)


async def install(client: AsyncClient, slug: str = "mine", key: str | None = None, **more: Any) -> Response:
    body = {"plugin": "my-day", "app": "my-day", "slug": slug, **more}
    headers = {"Idempotency-Key": key or f"key-personal-{next(_KEYS)}"}
    return await client.post(PERSONAL, json=body, headers=headers)


async def installed(client: AsyncClient, slug: str = "mine") -> dict[str, Any]:
    answer = await install(client, slug)
    assert answer.status_code == 201, answer.text
    return dict(answer.json())


async def upgrade(world: World, root: Path, app: dict[str, Any], version: str = "1.1.0") -> None:
    """The organisation takes another version of the plugin, whose app is `app`."""
    write_plugin(root / "plugins", app, version=version)
    await as_user(world.admin, ADMIN)
    asked = await world.admin.post(f"{ORG}/plugins/my-day/upgrade", json={"version": version})
    assert asked.status_code in {200, 201}, asked.text


def app_url(slug: str, path: str = "") -> str:
    return f"/api/v1/me/apps/northwind/{slug}{path}"


async def start(client: AsyncClient, slug: str = "mine", **values: Any) -> str:
    """The person's own gesture: the `start` block of the app."""
    fields = {"sender": "kim@client.test", "message_id": "msg-17", "subject": "Tuesday", **values}
    answer = await client.post(
        app_url(slug, "/starts"),
        headers={"Idempotency-Key": f"key-start-{next(_KEYS)}"},
        json={"screen": "today", "block": "new", "values": fields},
    )
    assert answer.status_code == 201, answer.text
    return str(answer.json()["item"])


async def ask(item_id: str, text: str = "See you on Tuesday.") -> str:
    """The agent has drafted and the person is asked, as the interpreter would leave the work item."""
    from tranibor_api.db.models import ArtifactRecord, HumanRequest, Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_contracts import artifact_digest, inline_bytes
    from tranibor_core import utcnow

    data = inline_bytes(text)
    form = _form()["form"]
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        item.state = "drafted"
        session.add(
            ArtifactRecord(
                org_id=project.org_id,
                work_item_id=item_id,
                name="reply",
                version=1,
                type="markdown",
                kind="document",
                media_type="text/markdown",
                digest=artifact_digest(data),
                size=len(data),
                content=text,
                run_id="run-draft",
            )
        )
        choices = [{"transition_id": t, "kind": "task", "form": form} for t in ("t-approve", "t-keep")]
        request = HumanRequest(
            work_item_id=item_id,
            project_id=item.project_id,
            transition_id="t-approve",
            kind="task",
            payload={"form": form, "choices": choices},
            requested_at=utcnow(),
        )
        session.add(request)
        await session.flush()
        return str(request.id)


async def card(client: AsyncClient, item: str, slug: str = "mine") -> dict[str, Any]:
    answer = await client.get(app_url(slug, f"/items/{item}"), params={"screen": "today", "block": "answers"})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def press(
    client: AsyncClient, item: str, choice: str = "send", slug: str = "mine", **more: Any
) -> Response:
    drawn = await card(client, item, slug)
    values = next((c.get("values") for c in drawn["choices"] if c["id"] == choice), None)
    body = {
        "screen": "today",
        "block": "answers",
        "choice": choice,
        "request_id": drawn["request_id"],
        "seen": drawn["seen"],
        "values": values or {},
        **more,
    }
    return await client.post(
        app_url(slug, f"/items/{item}/decisions"),
        headers={"Idempotency-Key": f"key-press-{next(_KEYS)}"},
        json=body,
    )


async def propose(item_id: str, request: str | None, transition: str = "t-send", attempt: int = 1) -> Any:
    """The system transition's action, as the interpreter's activity asks for it: `(id, status, why)`."""
    from tranibor_api.db.models import Project, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        row = await session.get(WorkflowDef, item.workflow_def_id)
        assert row is not None
        (spec,) = [t["action"] for t in row.json_doc["transitions"] if t["id"] == transition]
        action = await propose_for_transition(
            session,
            project,
            item,
            spec,
            transition=transition,
            attempt=attempt,
            workflow_id="wi-x",
            decided_by_request=request,
        )
        return action.id, action.status, action.justification


async def row(model: Any, row_id: str) -> Any:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return await session.get(model, row_id)


async def move(item_id: str, state: str) -> None:
    from tranibor_api.db.models import WorkItem

    await screens._set(WorkItem, item_id, state=state)


async def project_of(slug: str = "mine") -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (await session.execute(select(Project).where(Project.slug == slug))).scalar_one()


async def active(slug: str = "mine") -> None:
    from tranibor_api.db.models import Project

    await screens._set(Project, (await project_of(slug)).id, status="active")


async def user_id(email: str) -> str:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == email))).scalar_one())


async def reader_agent(admin: AsyncClient) -> None:
    """An agent of the organisation whose version names both connectors."""
    await as_user(admin, ADMIN)
    servers = [{"connector": name, "tools": ["*"]} for name in ("mailbox", "diary")]
    spec = {"instructions": "Read.", "mcp_servers": servers}
    made = await admin.post(
        f"{ORG}/agents",
        json={"slug": "reader", "display_name": "Reader", "spec": {"instructions": "Read.", **spec}},
    )
    assert made.status_code == 201, made.text


async def run_of(item_id: str) -> tuple[str, dict[str, str]]:
    """A run of that agent on the work item: the address of its tools and its token."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    run = f"run-personal-{next(_KEYS)}"
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        session.add(
            Run(
                id=run,
                work_item_id=item_id,
                project_id=item.project_id,
                stage_role="brief",
                transition_id="t-draft",
                status="running",
                agent_slug="reader",
                agent_version=1,
            )
        )
        token = mint_run_token(run, project_slug=project.slug, work_item_key=item.tracker_key, ttl_minutes=30)
    return f"/api/v1/internal/runs/{run}/tools", {"Authorization": f"Bearer {token}"}


async def call(client: AsyncClient, item_id: str, tool: str, **arguments: Any) -> dict[str, Any]:
    """One tool call of a run on the work item, as its broker answers it."""
    base, headers = await run_of(item_id)
    answer = await client.post(f"{base}/{tool}", headers=headers, json=arguments)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())
