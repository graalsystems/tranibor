# SPDX-License-Identifier: Apache-2.0
"""Customers of one app that hold the same things under different markers, and what tries one against another
(S112-71, ADR 0391 to 0393).

- `build` makes `a` and `b`, two customers of the app `field-desk` in one organisation, and `c`, a customer
  of another organisation under the same slug as `a`. Every string of a customer's rows carries its marker,
  and every table the project wall judges holds a row of each.
- `leaks` reads an answer as whoever wants another customer's data would: decoded first.
- `sweep_app_routes` calls each route of an app as `a` with the ids of `b`, of `c` and of nothing, then with
  its own, which proves the call reaches the route's work. `sweep_every_route` does it for every route of
  the application.
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import io
import json
import re
import uuid
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final
from urllib.parse import unquote

import pytest
import yaml
from fastapi import routing
from httpx import AsyncClient, Response
from sqlalchemy import select
from starlette.requests import Request
from tranibor_api.db.base import Base
from tranibor_api.db.project_wall import WALLS

from . import app_scenes, every_table
from .app_scenes import Scene

#: What the phone's number of each customer is.
NUMBERS: Final = {"a": "+33611111111", "b": "+33622222222", "c": "+33633333333"}
# Six letters: a random token spells three of them often enough to report a customer who is not there.
MARKERS: Final = {"a": "qzaqzj", "b": "qzbqzj", "c": "qzcqzj"}
PNG: Final = b"\x89PNG\r\n\x1a\n"
#: A browser's push keys: a real P-256 point and a 16-octet secret.
PUSH_KEYS: Final = {
    "p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
    "auth": "BTBZMqHH6r4Tts7J_aSIgg",
}
#: The routes of the contract under `/me/apps/{org}/{app}` that nothing serves yet. A story that serves one
#: takes it off here and writes its call below: a test compares both.
NOT_SERVED: Final[Mapping[str, str]] = {}
#: Served and not called by the generator: each has a test of its own.
BY_HAND: Final = {"streamAppEvents": "a stream never ends: `test_an_open_screen_hears_its_own_customer_only`"}
#: Routes of the application the generic sweep leaves out: what they answer is named by their address.
PUBLIC_APP_ROUTES: Final = "/api/v1/public/apps/"


@dataclass
class Customer:
    name: str
    scene: Scene
    marker: str
    #: id of every row that is this customer's and no other's.
    ids: set[str] = field(default_factory=set)
    words: tuple[str, ...] = ()
    named: dict[str, str] = field(default_factory=dict)

    def __getitem__(self, key: str) -> str:
        return self.named[key]

    def url(self, path: str = "") -> str:
        return self.scene.url(path)


@dataclass
class World:
    a: Customer
    b: Customer
    c: Customer
    #: (customer's name, table) → the rows the generic filler wrote or found.
    tables: dict[str, set[str]] = field(default_factory=dict)

    @property
    def all(self) -> tuple[Customer, Customer, Customer]:
        return self.a, self.b, self.c


# ───────────────────────────── building ─────────────────────────────


def _request_of() -> Request:
    return Request({"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"})


async def open_session(customer: Customer, client: str = "browser") -> tuple[str, str]:
    """A new app session of the customer's person: its id and its bearer."""
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = await session.get(User, customer.scene.user_id)
        assert user is not None
        row = await open_app_session(
            session,
            user,
            installation_id=customer.scene.installation_id,
            client=client,
            request=_request_of(),
            settings=get_settings(),
        )
        return row.id, f"cha_{app_session_value(row, get_settings())}"


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


async def fresh_headers(customer: Customer, client: str = "browser") -> dict[str, str]:
    return bearer((await open_session(customer, client))[1])


def _pages() -> dict[str, Any]:
    from tranibor_api.services.plugin_files import AppPage

    return {"new-quote": AppPage(b"<!doctype html><p>page</p>", (), ())}


def _keep_pages(scene: Scene) -> None:
    from dataclasses import replace

    from tranibor_api.services import plugin_files

    key = (scene.org_id, scene.digest, "field-desk")
    plugin_files._apps[key] = replace(plugin_files._apps[key], pages=_pages())


async def _rows(model: Any, *where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list((await session.execute(select(model).where(*where))).scalars())


async def _realistic(client: AsyncClient, name: str, org: str, app: str) -> Customer:
    """What a customer has after a day of use: each piece carries its marker."""
    from tranibor_api.db.models import Action, AppInvitation, PushSubscription
    from tranibor_api.db.models.app_work import AppPhoneMessage
    from tranibor_api.db.models.apps import WorkItemMessage

    marker = MARKERS[name]
    scene = await app_scenes._scene(
        app,
        org=org,
        email=f"{marker}@client.test",
        document=_with_an_assistant(),
        settings={"trade_name": f"{marker} works", "vat_rate": 10},
    )
    _keep_pages(scene)
    words = (marker, org) if org != "northwind" else (marker, app) if name == "b" else (marker,)
    found = Customer(name, scene, marker, words=words)
    add, item = app_scenes._add, app_scenes._item

    requests = []
    for number in range(22):  # more than a page of 20: the block gives a cursor
        requests.append(
            await item(
                scene,
                fields={
                    "name": f"{marker} name {number}",
                    "town": f"{marker} town",
                    "number": NUMBERS[name],
                    "text": f"{marker} text",
                },
                key=f"{marker}-req-{number}",
            )
        )
    await add(
        WorkItemMessage(
            org_id=scene.org_id,
            project_id=scene.project_id,
            work_item_id=requests[-1],
            via="message",
            source_id=f"{marker}-source",
            sender=f"{marker} sender",
            text=f"{marker} message",
            at=datetime.now(UTC),
        )
    )
    await app_scenes._output(
        scene,
        requests[-1],
        "photo",
        f"{marker} pixels",
        type_="markdown",
        media_type="image/png",
        run_id="person:x",
    )
    reminders = []
    for number in range(2):
        reminder, ask = await app_scenes._reminder(
            scene,
            {"client": f"{marker} client {number}", "amount": 480, "due_on": "2026-12-12"},
        )
        await app_scenes._output(scene, reminder, "message", f"{marker} words", version=2)
        await app_scenes._output(
            scene,
            reminder,
            "invoice",
            f"%PDF-1.4 {marker} invoice",
            version=2,
            media_type="application/pdf",
        )
        reminders.append((reminder, ask))
    found.named.update(
        item=requests[-1],
        reminder=reminders[0][0],
        request=reminders[0][1],
        spare=reminders[1][0],
        spare_request=reminders[1][1],
    )
    found.ids.update(requests, *reminders)

    person = await fresh_headers(found)
    block = await client.get(found.url("/screens/today/blocks/requests"), headers=person)
    assert block.status_code == 200, block.text
    found.named["cursor"] = block.json()["next_cursor"]

    upload = await client.post(
        found.url("/uploads"),
        headers=person,
        files={"file": (f"{marker}.png", PNG + marker.encode(), "image/png")},
    )
    assert upload.status_code == 201, upload.text
    found.named["upload"] = upload.json()["id"]

    other_session, _ = await open_session(found)
    phone_session, phone = await open_session(found, "phone")
    found.named.update(session=other_session, phone_session=phone_session, phone=phone)
    registered = await client.put(
        found.url("/device"),
        headers=bearer(phone),
        json={"name": f"{marker} phone", "messages": True, "missed_calls": True, "sends": True},
    )
    assert registered.status_code == 200, registered.text
    found.ids.add(registered.json()["id"])
    event = f"event-{marker}-0001"
    reported = await client.post(
        found.url("/device/events"),
        headers=bearer(phone),
        json={"events": [_event(event, NUMBERS[name], f"{marker} stranger")]},
    )
    assert reported.status_code == 200, reported.text
    assert reported.json()["items"][0]["outcome"] == "opened", reported.text
    found.named["event"] = event

    # What a person let go and their phone has yet to send: one that waits, one the phone holds.
    device = registered.json()["id"]
    messages = []
    for kind, more in (
        ("queued", {}),
        ("claimed", {"device_id": device, "lease_until": datetime.now(UTC) + timedelta(minutes=3)}),
    ):
        action = await add(
            Action(
                org_id=scene.org_id, project_id=scene.project_id, work_item_id=requests[-1], kind="x",
                title=f"{marker} send", params={}, effects=[], status="awaiting_evidence",
                proposed_by={"kind": "system", "id": "system"}, justification=marker, origin="workflow",
            )
        )  # fmt: skip
        messages.append(
            await add(
                AppPhoneMessage(
                    org_id=scene.org_id,
                    project_id=scene.project_id,
                    installation_id=scene.installation_id,
                    action_id=action,
                    position=0,
                    effect_key=f"{marker}-{kind}",
                    decided_by=scene.user_id,
                    to=NUMBERS[name],
                    text=f"{marker} {kind} text",
                    status=kind,
                    expires_at=datetime.now(UTC) + timedelta(days=2),
                    **more,
                )
            )
        )
    found.named.update(queued=messages[0], claimed=messages[1])
    found.ids.update(messages)

    endpoint = f"https://push.example/send/{marker}"
    found.named["endpoint"] = endpoint
    found.named["subscription"] = await add(
        PushSubscription(
            user_id=scene.user_id,
            installation_id=scene.installation_id,
            endpoint=endpoint,
            endpoint_hash=_sha(endpoint),
            host="push.example",
            p256dh=PUSH_KEYS["p256dh"],
            auth=PUSH_KEYS["auth"],
            device_name=f"{marker} browser",
            kinds=[],
            confirmed_at=datetime.now(UTC),
        )
    )
    token = f"token-{marker}-{uuid.uuid4().hex}"
    found.named["token"] = token
    found.named["invitation"] = await add(
        AppInvitation(
            org_id=scene.org_id,
            installation_id=scene.installation_id,
            email=f"{marker}-guest@client.test",
            display_name=f"{marker} guest",
            role="owner",
            token_sha256=_sha(token),
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
    )
    # What this person did with a key of their own choosing: another customer may pick the same.
    started = await client.post(
        found.url("/starts"),
        headers={**person, "Idempotency-Key": f"key-{marker}-start"},
        json={"screen": "new-quote", "block": "dictate", "values": {"client": f"{marker} quoted"}},
    )
    assert started.status_code == 201, started.text
    found.named.update(quote=started.json()["item"], key=f"key-{marker}-start")
    found.ids.update(
        {
            found["upload"],
            found["session"],
            found["phone_session"],
            found["subscription"],
            found["invitation"],
            found["quote"],
            scene.project_id,
            scene.installation_id,
            scene.user_id,
        }
    )
    return found


async def _draw_the_card(client: AsyncClient, found: Customer) -> None:
    """What the card of the reminder shows once everything is written: what a decision on it names."""
    drawn = await client.get(
        found.url(f"/items/{found['reminder']}"),
        headers=await fresh_headers(found),
        params={"screen": "reminders", "block": "to-send"},
    )
    assert drawn.status_code == 200, drawn.text
    found.named.update(seen=drawn.json()["seen"], file=drawn.json()["documents"][0]["id"])
    found.ids.add(found["file"])
    spare = await client.get(
        found.url(f"/items/{found['spare']}"),
        headers=await fresh_headers(found),
        params={"screen": "reminders", "block": "to-send"},
    )
    assert spare.status_code == 200, spare.text
    found.named["spare_seen"] = spare.json()["seen"]


def _sha(value: str) -> str:
    import hashlib

    return hashlib.sha256(value.encode()).hexdigest()


def _event(event: str, number: str, text: str) -> dict[str, Any]:
    return {
        "id": event,
        "kind": "message",
        "number": number,
        "text": text,
        "at": datetime.now(UTC).isoformat(),
    }


#: What a row needs to be one of its customer's, on top of what `every_table` gives it.
def _overrides(customer: Customer) -> dict[str, dict[str, Any]]:
    slug = f"c-{customer.scene.app}"
    return {
        "knowledge_bases": {"owner_project": slug},
        "budget_alerts": {"subject": slug},
        "agent_sessions": {"app_installation_id": customer.scene.installation_id},
        # A random text in force would be no policy at all.
        "policies": {"is_active": False},
    }


@contextmanager
def _marked(marker: str) -> Iterator[None]:
    """Every string and every JSON `every_table` makes up carries `marker`."""
    plain = every_table._plain

    def marked(column: Any) -> Any:
        value = plain(column)
        if value == {}:
            return {"about": f"{marker} kept"}
        if isinstance(value, str):
            length = getattr(getattr(column.type, "impl", column.type), "length", None)
            said = f"{marker}{value}"
            return said[-length:] if length else said
        return value

    every_table._plain = marked
    try:
        yield
    finally:
        every_table._plain = plain


def walled_tables() -> list[str]:
    """The tables a session limited to a project reads rows of: those that must hold each customer's."""
    return sorted(
        t
        for t, wall in WALLS.items()
        if wall.verdict not in {"none", "closed", "appended"}
        # What the organisation holds and a project only reads has no customer.
        and (wall.verdict not in {"read", "trigger"} or "project_id" in Base.metadata.tables[t].c)
    )


async def _found(session: Any, table: str, column: str, value: str) -> list[dict[str, Any]]:
    model = Base.metadata.tables[table]
    rows = await session.execute(select(model).where(model.c[column] == value))
    return [dict(row) for row in rows.mappings()]


async def _fill(customers: list[Customer], world: World) -> None:
    """A row of every walled table for each of `customers`, of one organisation."""
    from tranibor_api.db.session import name_the_outpost, session_scope

    async with session_scope(orgs="*") as session:
        kit = every_table.World(org=customers[0].scene.org_id)
        for customer in customers:
            side, scene = customer.name, customer.scene
            kit.project[side], kit.user[side] = scene.project_id, scene.user_id
            known = [
                ("users", "id", scene.user_id),
                ("projects", "id", scene.project_id),
                ("app_installations", "id", scene.installation_id),
                ("app_grants", "installation_id", scene.installation_id),
                ("work_items", "project_id", scene.project_id),
                ("human_requests", "project_id", scene.project_id),
                ("app_invitations", "installation_id", scene.installation_id),
                ("app_devices", "installation_id", scene.installation_id),
                ("app_uploads", "installation_id", scene.installation_id),
                ("app_requests", "installation_id", scene.installation_id),
                ("push_subscriptions", "installation_id", scene.installation_id),
                ("user_sessions", "user_id", scene.user_id),
                ("work_item_messages", "project_id", scene.project_id),
                ("workflow_defs", "project_id", scene.project_id),
                ("actions", "project_id", scene.project_id),
                ("app_phone_messages", "installation_id", scene.installation_id),
            ]
            for table, column, value in known:
                if found := await _found(session, table, column, value):
                    kit.rows[table, side] = found
        for table in every_table.order(set(walled_tables()) - {"users", "projects"}):
            for customer in customers:
                side = customer.name
                if (table.name, side) in kit.rows:
                    continue
                extra = _overrides(customer).get(table.name, {})
                make = every_table.OVERRIDES.get(table.name, every_table._one(lambda w, s: {}))
                written = []
                with _marked(customer.marker):
                    for more in make(kit, side):
                        values = every_table._values(kit, table, side, {**more, **extra})
                        await name_the_outpost(session, values.get("outpost_id"))
                        result = await session.execute(
                            table.insert().values(**values).returning(*table.columns)
                        )
                        written.append(dict(result.mappings().one()))
                        if table.name == "org_secrets" and values["name"].startswith("outpost/"):
                            written[-1]["outpost_id"] = values["name"].split("/")[1]
                kit.rows[table.name, side] = written
        for (table, side), rows in kit.rows.items():
            customer = next(c for c in customers if c.name == side)
            world.tables.setdefault(side, set()).add(table)
            customer.ids.update(
                str(row["id"]) for row in rows if isinstance(row.get("id"), str) and len(row["id"]) >= 8
            )


def _with_an_assistant() -> dict[str, Any]:
    """The test app with a `conversation` block on its first screen."""
    document = app_scenes._manifest()
    document["screens"][0]["blocks"].append({"id": "ask", "type": "conversation", "assistant": "secretary"})
    return document


def ship_assistant(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """The assistant that block names, as the files of the pinned version."""
    from tranibor_api.services import plugin_files

    shipped = {
        "apiVersion": "tranibor/v1",
        "kind": "Assistant",
        "metadata": {"name": "secretary", "display_name": "Your secretary"},
        "agent": "secretary",
    }
    (root / "plugin.yaml").write_text(
        yaml.safe_dump({"contents": {"assistants": ["secretary.yaml"]}}), encoding="utf-8"
    )
    (root / "secretary.yaml").write_text(yaml.safe_dump(shipped), encoding="utf-8")

    async def root_of(*_args: Any) -> Path:
        return root

    monkeypatch.setattr(plugin_files, "root_of", root_of)


async def _secretary(client: AsyncClient) -> None:
    spec = {
        "instructions": "You answer about the business of the person. Be brief.",
        "runtime": {"kind": "prompt"},
    }
    created = await client.post(
        "/api/v1/orgs/northwind/agents",
        json={"slug": "secretary", "display_name": "secretary", "spec": spec},
    )
    assert created.status_code == 201, created.text


#: The marker of each installation, in the question an extension asks its people; and what was answered.
QUESTION_MARKS: Final[dict[str, str]] = {}
ANSWERED: Final[list[tuple[str, str, str]]] = []


async def questions_of(session: Any, installation: Any, grant: Any) -> list[Any]:
    """An extension's `list`: one question, about the installation it is given."""
    from tranibor_api.extensions import AppQuestion

    mark = QUESTION_MARKS[installation.id]
    return [
        AppQuestion(
            id=f"q-{installation.id}",
            title=f"{mark} question",
            text=f"{mark} may we",
            yes="Yes",
            no="No",
            asked_at=datetime.now(UTC),
        )
    ]


async def answer_of(session: Any, installation: Any, grant: Any, id: str, choice: str) -> None:
    ANSWERED.append((installation.id, id, choice))


async def _discussions(client: AsyncClient, world: World) -> None:
    """Each customer's person has said something to the assistant. The first two open theirs by the route;
    the third, in the other organisation, is a copy of the first's with its own ids."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _secretary(client)
    for customer in (world.a, world.b):
        opened = await client.post(
            customer.url("/conversations"),
            headers=await fresh_headers(customer),
            json={"screen": "today", "block": "ask"},
        )
        assert opened.status_code == 201, opened.text
        client.cookies.clear()
        customer.named["talk"] = opened.json()["id"]
    (first,) = await _rows(AgentSessionRecord, AgentSessionRecord.id == world.a["talk"])
    columns = {c.key: getattr(first, c.key) for c in AgentSessionRecord.__table__.columns}
    scene = world.c.scene
    columns.pop("id")
    columns.update(
        org_id=scene.org_id,
        project_id=scene.project_id,
        app_installation_id=scene.installation_id,
        user_id=scene.user_id,
    )
    world.c.named["talk"] = await app_scenes._add(AgentSessionRecord(**columns))
    for customer in world.all:
        said = [{"role": "person", "text": f"{customer.marker} said", "at": datetime.now(UTC).isoformat()}]
        async with session_scope(orgs="*") as session:
            record = await session.get(AgentSessionRecord, customer["talk"])
            assert record is not None
            record.context = {**record.context, "app": {**record.context["app"], "said": said}}
            record.title = f"{customer.marker} talk"
        customer.ids.add(customer["talk"])
        customer.named["question"] = f"ext:q-{customer.scene.installation_id}"
        QUESTION_MARKS[customer.scene.installation_id] = customer.marker


async def build(client: AsyncClient) -> World:
    a = await _realistic(client, "a", "northwind", "acme")
    b = await _realistic(client, "b", "northwind", "bravo")
    c = await _realistic(client, "c", "globex", "acme")
    world = World(a, b, c)
    await _discussions(client, world)
    await _fill([a, b], world)
    await _fill([c], world)
    for customer in world.all:
        await _draw_the_card(client, customer)
    shared = a.ids & (b.ids | c.ids)
    assert not shared, f"an id is two customers': {shared}"
    return world


# ───────────────────────────── reading an answer ─────────────────────────────


_B64 = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _decoded_bytes(raw: bytes) -> str:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    elif raw[:1] == b"\x78":
        with suppress(zlib.error):
            raw = zlib.decompress(raw)
    return raw.decode("utf-8", "replace")


def decoded(text: str) -> str:
    """`text`, and everything it holds once percent-, JSON-, base64- and gzip-decoded."""
    said = [text, unquote(text)]
    with suppress(ValueError):
        said.append(json.dumps(json.loads(text), ensure_ascii=False))
    for found in _B64.findall(text):
        for padded in (found + "=" * (-len(found) % 4),):
            for alphabet in (base64.b64decode, base64.urlsafe_b64decode):
                try:
                    said.append(_decoded_bytes(alphabet(padded)))
                except (ValueError, OSError, zlib.error):
                    continue
    return "\n".join(said)


def heard(answer: Response) -> str:
    """Everything an answer says: its headers and its body, decoded."""
    headers = "\n".join(f"{k}: {v}" for k, v in answer.headers.items())
    return decoded(headers) + "\n" + decoded(_decoded_bytes(answer.content))


def leaks(said: str, of: Iterable[Customer], sent: Iterable[str] = ()) -> list[str]:
    """Which markers and ids of `of` are in `said`, what the caller sent aside."""
    haystack = said.lower()
    for value in sorted({str(v).lower() for v in sent if v}, key=len, reverse=True):
        haystack = haystack.replace(value, "")
    return sorted(
        f"{customer.name}: {needle}"
        for customer in of
        for needle in (*customer.words, *customer.ids)
        if needle.lower() in haystack
    )


_VOLATILE: Final = frozenset({"instance", "correlation_id", "request-id", "trace_id", "read_at"})


def shape(answer: Response, sent: Iterable[str]) -> tuple[int, str]:
    """What tells one answer from another, the ids that were sent aside."""
    try:
        body: Any = answer.json()
    except ValueError:
        return answer.status_code, ""
    if isinstance(body, dict):
        body = {k: v for k, v in body.items() if k not in _VOLATILE}
    said = json.dumps(body, sort_keys=True)
    for value in sorted({str(v) for v in sent if v}, key=len, reverse=True):
        said = said.replace(value, "<sent>")
    return answer.status_code, said


@dataclass
class Report:
    calls: int = 0
    routes: set[str] = field(default_factory=set)
    findings: list[str] = field(default_factory=list)

    def found(self, what: str) -> None:
        if what not in self.findings:
            self.findings.append(what)


# ───────────────────────────── the routes of an app ─────────────────────────────


def nothing() -> dict[str, str]:
    """Ids of nothing, shaped like a customer's."""
    made = {
        key: str(uuid.uuid4())
        for key in (
            "item",
            "reminder",
            "spare",
            "request",
            "spare_request",
            "file",
            "upload",
            "session",
            "phone_session",
            "subscription",
            "quote",
            "invitation",
            "claimed",
            "talk",
        )
    }
    ghost = uuid.uuid4().hex[:8]
    made["question"] = f"ext:q-{uuid.uuid4()}"
    made.update(
        cursor="no-such-cursor",
        key=f"key-{ghost}-start",
        seen="0" * 64,
        event=f"event-{ghost}-0001",
        endpoint=f"https://push.example/send/{ghost}",
        token=f"token-{ghost}",
        number="+33699999999",
        marker=ghost,
    )
    return made


def target_of(customer: Customer) -> dict[str, str]:
    return {**customer.named, "number": NUMBERS[customer.name], "marker": customer.marker}


@dataclass(frozen=True, slots=True)
class Call:
    method: str
    path: str
    kwargs: Mapping[str, Any] = field(default_factory=dict)
    headers: Mapping[str, str] = field(default_factory=dict)
    #: Sent with the customer's registered phone, not a new browser's session.
    phone: bool = False
    #: A success answers the same whoever's ids were sent.
    same_body: bool = False
    #: What the control answers.
    control: int = 200


Make = Callable[[Customer, Mapping[str, str]], Call]


def _query(t: Mapping[str, str]) -> dict[str, str]:
    """Ids of another in a query nothing reads."""
    return {"project_id": t["item"], "installation_id": t["quote"], "work_item_id": t["item"]}


def _decide(own_item: str | None, own_request: str | None, *, control: int = 202) -> Make:
    """A decision on a card: the item and the request named are the target's, or the caller's own. With
    nothing of another's (the control), each pair still names one card."""

    def make(me: Customer, t: Mapping[str, str]) -> Call:
        item = me[own_item] if own_item else t["reminder"]
        request = me[own_request] if own_request else t["spare_request" if own_item else "request"]
        seen = me["spare_seen"] if own_item else t["seen"]
        return Call(
            "POST",
            f"/items/{item}/decisions",
            {
                "json": {
                    "screen": "reminders",
                    "block": "to-send",
                    "choice": "send",
                    "request_id": request,
                    "seen": seen,
                }
            },
            headers={"Idempotency-Key": f"decide-{uuid.uuid4()}"},
            control=control,
        )

    return make


def _start(*, their_key: bool) -> Make:
    """A start under their `Idempotency-Key` with what I once sent under mine, or with their upload."""

    def make(me: Customer, t: Mapping[str, str]) -> Call:
        said = f"{me.marker} quoted"
        body: dict[str, Any] = {"screen": "new-quote", "block": "dictate", "values": {"client": said}}
        if not their_key:
            body["uploads"] = [t["upload"]]
        key = t["key"] if their_key else f"start-{uuid.uuid4()}"
        return Call("POST", "/starts", {"json": body}, headers={"Idempotency-Key": key}, control=201)

    return make


def _file(item: str | None, screen: str, block: str) -> Make:
    def make(me: Customer, t: Mapping[str, str]) -> Call:
        named = me[item] if item else t["reminder"]
        return Call(
            "GET", f"/items/{named}/files/{t['file']}", {"params": {"screen": screen, "block": block}}
        )

    return make


#: Every served operation, by the calls that try it. A test compares the keys with the application's routes.
CALLS: Final[Mapping[str, tuple[Make, ...]]] = {
    "getMyApp": (lambda me, t: Call("GET", "", {"params": _query(t)}),),
    "readAppScreen": (
        lambda me, t: Call("GET", "/screens/today", {"params": _query(t)}),
        lambda me, t: Call("GET", "/screens/reminders", {"params": _query(t)}),
    ),
    "readAppBlock": (
        lambda me, t: Call("GET", "/screens/today/blocks/requests", {"params": {"cursor": t["cursor"]}}),
        lambda me, t: Call("GET", "/screens/today/blocks/due", {"params": _query(t)}),
    ),
    "readAppItem": (
        lambda me, t: Call(
            "GET", f"/items/{t['item']}", {"params": {"screen": "today", "block": "requests"}}
        ),
        lambda me, t: Call(
            "GET", f"/items/{t['reminder']}", {"params": {"screen": "reminders", "block": "to-send"}}
        ),
    ),
    "readAppItemFile": (
        _file(None, "reminders", "to-send"),
        _file("reminder", "reminders", "to-send"),
    ),
    "openAppPage": (lambda me, t: Call("POST", "/screens/new-quote/page", {"params": _query(t)}),),
    "decideInApp": (
        _decide("spare", None),  # my card, their request
        _decide(None, "request"),  # their card, my request
        _decide(None, None, control=409),  # everything theirs; my own card was just decided
    ),
    "startFromApp": (
        _start(their_key=True),
        _start(their_key=False),
    ),
    "uploadToApp": (
        lambda me, t: Call(
            "POST",
            "/uploads",
            {"files": {"file": (f"{t['upload']}.png", PNG + b"mine", "image/png")}},
            control=201,
        ),
    ),
    "transcribeInApp": (
        lambda me, t: Call(
            "POST",
            "/transcriptions",
            {"files": {"file": (f"{t['upload']}.webm", b"\x1a\x45\xdf\xa3said", "audio/webm")}},
        ),
    ),
    "listMyAppPushSubscriptions": (lambda me, t: Call("GET", "/push-subscriptions", {"params": _query(t)}),),
    "registerMyAppPushSubscription": (
        lambda me, t: Call(
            "POST",
            "/push-subscriptions",
            {
                "json": {
                    "endpoint": f"https://push.example/send/new-{uuid.uuid4()}",
                    "keys": PUSH_KEYS,
                    "device_name": t["subscription"][:36],
                }
            },
            control=201,
        ),
    ),
    "deleteMyAppPushSubscription": (
        lambda me, t: Call("DELETE", f"/push-subscriptions/{t['subscription']}", control=204),
    ),
    "registerMyAppDevice": (
        lambda me, t: Call(
            "PUT",
            "/device",
            {"json": {"name": t["upload"][:36], "messages": True, "missed_calls": True, "sends": True}},
            phone=True,
        ),
    ),
    "claimPhoneMessages": (
        # It names nothing: what comes back is mine, and theirs stays theirs.
        lambda me, t: Call("POST", "/device/outbox/claims", {"params": _query(t)}, phone=True),
    ),
    "reportPhoneMessage": (
        lambda me, t: Call(
            "POST",
            f"/device/outbox/{t['claimed']}/report",
            {"json": {"outcome": "sent"}},
            phone=True,
            control=204,
        ),
    ),
    "listMyAppQuestions": (lambda me, t: Call("GET", "/questions", {"params": _query(t)}),),
    "answerMyAppQuestion": (
        lambda me, t: Call("POST", f"/questions/{t['question']}", {"json": {"choice": "yes"}}, control=204),
    ),
    "startAppConversation": (
        lambda me, t: Call(
            "POST",
            "/conversations",
            {"params": _query(t), "json": {"screen": "today", "block": "ask"}},
            control=201,
        ),
    ),
    "readAppConversation": (lambda me, t: Call("GET", f"/conversations/{t['talk']}"),),
    "sendAppMessage": (
        lambda me, t: Call(
            "POST",
            f"/conversations/{t['talk']}/messages",
            {"json": {"text": f"{me.marker} asks"}},
            control=202,
        ),
    ),
    "readMyAppAccount": (lambda me, t: Call("GET", "/account", {"params": _query(t)}),),
    "reportPhoneEvents": (
        # Their event's id and their caller's number: mine all the same, never a duplicate of theirs.
        lambda me, t: Call(
            "POST",
            "/device/events",
            {"json": {"events": [_event(t["event"], t["number"], "hello")]}},
            phone=True,
            same_body=True,
        ),
    ),
    "endMyAppSession": (
        lambda me, t: Call("DELETE", f"/sessions/{t['session']}", control=204),
        lambda me, t: Call("DELETE", f"/sessions/{t['phone_session']}", control=204),
    ),
    "signOutOfApp": (lambda me, t: Call("POST", "/sign-out", {"params": _query(t)}, control=204),),
}


def served_operations(app: Any) -> set[str]:
    from tranibor_api.deps import APP_OPERATIONS

    served = set()
    for route in routing.iter_route_contexts(app.routes):
        operation = getattr(route.original_route, "operation_id", None)
        if operation in APP_OPERATIONS:
            served.add(str(operation))
    return served


def _sent(call: Call, t: Mapping[str, str]) -> list[str]:
    """What this call carries of `t`: only that may come back. An id of theirs it never named is a leak."""
    said = unquote(call.path) + json.dumps(call.kwargs, default=str, ensure_ascii=False)
    # A marker is never set aside, even one the call carries: it is what the sweep listens for.
    carried = [v for k, v in t.items() if k != "marker" and len(v) >= 4 and v in said]
    return carried + [str(v) for v in call.headers.values()]


async def _send(client: AsyncClient, base: str, call: Call, person: Mapping[str, str]) -> Response:
    answer = await asyncio.wait_for(
        client.request(call.method, base + call.path, headers={**person, **call.headers}, **call.kwargs), 30
    )
    client.cookies.clear()
    return answer


async def sweep_app_routes(client: AsyncClient, world: World) -> Report:
    """Each call, as `a` at its own address, with the ids of `b`, of `c`, of nothing, then of `a`."""
    me, report = world.a, Report()
    others = (world.b, world.c)

    async def person(call: Call) -> dict[str, str]:
        return bearer(me["phone"]) if call.phone else await fresh_headers(me)

    for operation, makes in CALLS.items():
        report.routes.add(operation)
        for number, make in enumerate(makes):
            name = f"{operation}#{number}"
            ghost_ids = nothing()
            ghost_call = make(me, ghost_ids)
            ghost = await _send(client, me.url(), ghost_call, await person(ghost_call))
            report.calls += 1
            expected = shape(ghost, _sent(ghost_call, ghost_ids))
            # What a call takes, it takes once: the first answer is the one that could hold theirs.
            for found in leaks(heard(ghost), others, _sent(ghost_call, ghost_ids)):
                report.found(f"{name} with ids of nothing: {found}")
            for other in others:
                ids = target_of(other)
                call = make(me, ids)
                answer = await _send(client, me.url(), call, await person(call))
                report.calls += 1
                for found in leaks(heard(answer), others, _sent(call, ids)):
                    report.found(f"{name} with the ids of {other.name}: {found}")
                got = shape(answer, _sent(call, ids))
                told = got != expected if call.same_body or got[0] >= 400 else got[0] != expected[0]
                if told:
                    report.found(
                        f"{name} tells the ids of {other.name} from nothing: {got} against {expected}"
                    )
            own = make(me, target_of(me))
            answer = await _send(client, me.url(), own, await person(own))
            report.calls += 1
            if answer.status_code != own.control:
                report.found(f"{name}: the control answered {answer.status_code} {answer.text[:200]}")
    return report


async def sweep_other_addresses(client: AsyncClient, world: World) -> Report:
    """`a`'s session at the address of `b`'s app and of `c`'s, with their ids: the answer of no app."""
    me, report = world.a, Report()
    for operation, makes in CALLS.items():
        report.routes.add(operation)
        for number, make in enumerate(makes):
            for other in (world.b, world.c):
                name = f"{operation}#{number} at {other.scene.org}/{other.scene.app}"
                ids = target_of(other)
                call = make(other, ids)
                session = bearer(me["phone"]) if call.phone else await fresh_headers(me)
                answer = await _send(client, other.url(), call, session)
                nowhere = other.url().replace(f"/{other.scene.app}", "/nothing-here")
                unknown = await _send(
                    client, nowhere, call, bearer(me["phone"]) if call.phone else await fresh_headers(me)
                )
                report.calls += 2
                sent = [*_sent(call, ids), other.scene.app, other.scene.org, "nothing-here"]
                for found in leaks(heard(answer), (world.b, world.c), sent):
                    report.found(f"{name}: {found}")
                got, expected = shape(answer, sent), shape(unknown, sent)
                if got[0] not in (404, 422) or got != expected:
                    report.found(f"{name}: {got} against {expected}")
    return report


# ───────────────────────────── every route of the application ─────────────────────────────


def _named_after(path: str, name: str, ids: Mapping[str, str]) -> str:
    """The id of `ids` that fits the path parameter `name` of `path`."""
    before = path.split("{" + name + "}", maxsplit=1)[0].rstrip("/").rsplit("/", 1)[-1]
    by_segment = {
        "projects": "project",
        "runs": "run",
        "sessions": "session",
        "work-items": "item",
        "items": "item",
        "exports": "export",
        "push-subscriptions": "subscription",
        "conversations": "conversation",
        "uploads": "upload",
        "files": "file",
        "people": "user",
        "invitations": "invitation",
        "apps": "app",
    }
    by_name = {
        "org": "org",
        "organisation": "org",
        "app": "app",
        "project": "slug",
        "project_id": "project",
        "slug": "slug",
        "item": "item",
        "work_item_id": "item",
        "run_id": "run",
        "session_id": "session",
        "conversation_id": "conversation",
        "message": "claimed",
        "user_id": "user",
    }
    if name in by_name:
        return ids[by_name[name]]
    return ids.get(by_segment.get(before, "item"), ids["item"])


def _everywhere(customer: Customer, rows: Mapping[str, str]) -> dict[str, str]:
    """The ids of a customer by what they name, for any route."""
    return {
        **target_of(customer),
        "org": customer.scene.org,
        "app": customer.scene.app,
        "slug": f"c-{customer.scene.app}",
        "project": customer.scene.project_id,
        "user": customer.scene.user_id,
        **rows,
    }


async def _generic_ids(customer: Customer) -> dict[str, str]:
    from tranibor_api.db.models import AgentSessionRecord, Run
    from tranibor_api.db.models.app_work import AppExport

    (run,) = (await _rows(Run, Run.project_id == customer.scene.project_id))[:1]
    (talk,) = (await _rows(AgentSessionRecord, AgentSessionRecord.project_id == customer.scene.project_id))[
        :1
    ]
    (export,) = (await _rows(AppExport, AppExport.installation_id == customer.scene.installation_id))[:1]
    return {"run": str(run.id), "conversation": str(talk.id), "export": str(export.id)}


async def sweep_every_route(
    app: Any, client: AsyncClient, world: World, *, only: str | None = None
) -> Report:
    """Every route of the application, as `a`, by its bearer and by its cookie, with `b`'s ids in the path,
    the query and the body, against the same call with ids of nothing. An app's own routes are
    `sweep_app_routes`' (those the list above calls, whatever the platform's own list opens to an app); the
    public pages of an app are tried by hand."""
    called = set(CALLS) | set(BY_HAND)
    me, other, report = world.a, world.b, Report()
    theirs = _everywhere(other, await _generic_ids(other))
    ghost = {key: str(uuid.uuid4()) for key in theirs}
    ghost.update(org=theirs["org"], slug="c-nothing", app="nothing-here", marker="nomark")
    _, session = await open_session(me)
    credentials = (
        bearer(session),
        {"Cookie": f"tranibor_app={session.removeprefix('cha_')}", "Origin": "http://localhost:3000"},
    )
    for route in routing.iter_route_contexts(app.routes):
        path, methods = route.path, route.methods
        if path is None or not methods or path.startswith(PUBLIC_APP_ROUTES):
            continue
        if getattr(route.original_route, "operation_id", None) in called or (only and path != only):
            continue
        for method in sorted(set(methods) - {"HEAD", "OPTIONS"}):
            report.routes.add(f"{method} {path}")
            for credential in credentials:
                shapes = []
                for ids in (ghost, theirs):
                    url = re.sub(r"\{(\w+)[^}]*\}", lambda m, i=ids, p=path: _named_after(p, m[1], i), path)
                    query = {
                        "project": ids["slug"],
                        "project_id": ids["project"],
                        "work_item_id": ids["item"],
                        "installation_id": ids["quote"],
                        "q": ids["item"],
                    }
                    body = {}
                    if method in {"POST", "PUT", "PATCH", "DELETE"}:
                        body = {
                            "json": {
                                "project_id": ids["project"],
                                "project": ids["slug"],
                                "work_item_id": ids["item"],
                                "request_id": ids["request"],
                                "session_id": ids["session"],
                                "uploads": [ids["upload"]],
                            }
                        }
                    answer = await asyncio.wait_for(
                        client.request(method, url, params=query, headers=credential, **body), 30
                    )
                    client.cookies.clear()
                    report.calls += 1
                    sent = _sent(Call(method, url, {**body, "params": query}), ids)
                    shapes.append(shape(answer, sent))
                    if ids is theirs:
                        for found in leaks(heard(answer), (world.b, world.c), sent):
                            report.found(f"{method} {path}: {found}")
                if shapes[0][0] != shapes[1][0] or (shapes[1][0] >= 400 and shapes[0] != shapes[1]):
                    report.found(f"{method} {path} tells the ids apart: {shapes[1]} against {shapes[0]}")
    return report


# ───────────────────────────── the data of a customer, unchanged ─────────────────────────────


async def state_of(customer: Customer) -> str:
    """Every row of `customer` a gesture of an app could change, as one string."""
    from tranibor_api.db.models import (
        Action,
        AppDevice,
        AppInvitation,
        AppRequest,
        AppUpload,
        ArtifactRecord,
        HumanRequest,
        PushSubscription,
        UserSession,
        WorkItem,
        WorkItemMessage,
    )

    scene = customer.scene
    queries: tuple[tuple[Any, Any], ...] = (
        (WorkItem, WorkItem.project_id == scene.project_id),
        (HumanRequest, HumanRequest.project_id == scene.project_id),
        (Action, Action.project_id == scene.project_id),
        (WorkItemMessage, WorkItemMessage.project_id == scene.project_id),
        (ArtifactRecord, ArtifactRecord.work_item_id.in_(customer.ids)),
        (AppUpload, AppUpload.installation_id == scene.installation_id),
        (AppRequest, AppRequest.installation_id == scene.installation_id),
        (AppInvitation, AppInvitation.installation_id == scene.installation_id),
        (AppDevice, AppDevice.installation_id == scene.installation_id),
        (PushSubscription, PushSubscription.installation_id == scene.installation_id),
        (UserSession, UserSession.user_id == scene.user_id),
    )
    said = []
    for model, where in queries:
        for row in sorted(await _rows(model, where), key=lambda r: str(r.id)):
            said.append(
                repr(
                    {
                        column.name: getattr(row, column.key, None)
                        for column in model.__table__.columns
                        if column.name != "last_seen_at"
                    }
                )
            )
    return "\n".join(said)


# ───────────────────────────── an open screen ─────────────────────────────


class Stream:
    """One `streamAppEvents` as a proxy sees it, read chunk by chunk."""

    def __init__(self, app: Any, customer: Customer, headers: Mapping[str, str]) -> None:
        self.chunks: asyncio.Queue[str] = asyncio.Queue()
        self.status = 0
        self.said = ""
        self._left = asyncio.Event()
        self._asked = False
        path = customer.url("/events/stream")
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "server": ("test", 80),
            "client": ("127.0.0.1", 1),
            "headers": [(b"host", b"test"), *((k.lower().encode(), v.encode()) for k, v in headers.items())],
        }
        self.project_id = customer.scene.project_id
        self.task = asyncio.create_task(app(scope, self._receive, self._send))

    async def _receive(self) -> dict[str, Any]:
        if not self._asked:
            self._asked = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await self._left.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            self.status = message["status"]
        else:
            chunk = message.get("body", b"").decode()
            self.said += chunk
            self.chunks.put_nowait(chunk)

    async def changes(self, wait: float = 1.5) -> list[str]:
        """The data of every `changed` message heard in `wait` seconds."""
        heard_: list[str] = []
        text_ = ""
        try:
            async with asyncio.timeout(wait):
                while True:
                    text_ += await self.chunks.get()
                    while "\r\n\r\n" in text_:
                        block, text_ = text_.split("\r\n\r\n", 1)
                        lines = dict(line.split(": ", 1) for line in block.split("\r\n") if ": " in line)
                        if lines.get("event") == "changed":
                            heard_.append(lines["data"])
        except TimeoutError:
            return heard_

    async def listening(self) -> None:
        from tranibor_api.events import get_bus

        async with asyncio.timeout(10):
            while not (self.status and get_bus().subscriber_count(f"project-id:{self.project_id}")):
                assert not self.task.done(), "the stream ended before it listened"
                await asyncio.sleep(0.01)
        assert self.status == 200, self.said

    async def close(self) -> None:
        self._left.set()
        async with asyncio.timeout(10):
            await self.task


# ───────────────────────────── a mailbox for each (S112-73) ─────────────────────────────


async def takes_files(scene: Scene, workflow: str = "request") -> None:
    """`workflow` of this customer takes files, as one a mail attaches them to does."""
    from tranibor_api.db.models import WorkflowDef

    (row,) = await _rows(WorkflowDef, WorkflowDef.id == scene.workflows[workflow])
    document = dict(row.json_doc)
    attachments = {"accept": ["text", "html", "png", "svg", "csv"], "min": 0, "max": 10}
    document["metadata"] = {**document["metadata"], "attachments": attachments}
    await app_scenes._set(WorkflowDef, row.id, json_doc=document)


async def mail_trigger(scene: Scene, connector: str) -> None:
    """What `connector` receives opens a request of this customer, as an app's template would."""
    from tranibor_api.db.models import Project

    (row,) = await _rows(Project, Project.id == scene.project_id)
    trigger = {
        "name": "mail",
        "title": "{/subject}",
        "body": "{/text}",
        "fields": {"name": "/from/name", "number": "/from/email", "text": "/text"},
        "connector": connector,
        "workflow": "request",
        "when_open": "append",
    }
    await app_scenes._set(Project, row.id, config={**row.config, "triggers": [trigger]})


# ───────────────────────── what a customer is answered, and leaves with (S112-73) ─────────────────────────


async def answered(client: AsyncClient, customer: Customer) -> None:
    """The turn of the customer's discussion has ended."""
    for _ in range(600):
        got = await client.get(
            customer.url(f"/conversations/{customer['talk']}"), headers=await fresh_headers(customer)
        )
        client.cookies.clear()
        assert got.status_code == 200, got.text
        if not got.json()["answering"]:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the assistant never answered")


async def taken_away(client: AsyncClient, app: str) -> zipfile.ZipFile:
    """The archive of the customer `app`, asked by the administrator signed in on `client`, then made."""
    from tranibor_api.config import get_settings
    from tranibor_api.services.apps import exports
    from tranibor_core import utcnow

    at = f"/api/v1/orgs/northwind/apps/{app}/exports"
    asked = await client.post(at)
    assert asked.status_code == 202, asked.text
    assert await exports.run(get_settings(), now=utcnow()) == 1
    got = await client.get(f"{at}/{asked.json()['id']}/file")
    assert got.status_code == 200, got.text
    return zipfile.ZipFile(io.BytesIO(got.content))


def text_of(archive: zipfile.ZipFile) -> str:
    return "\n".join(
        f"{name}\n{archive.read(name).decode('utf-8', 'replace')}" for name in archive.namelist()
    )
