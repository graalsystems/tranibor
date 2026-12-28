"""A screen is read from what the installed app declares (ADR 0391, S112-25).

The app is the fixture `field-desk`, or a copy of it with a screen changed, put where the platform keeps the
apps it has read (`plugin_files`); the work items, requests and outputs are rows, as the platform writes
them. `TRANIBOR_TEST_SUITE_ON_POSTGRES` runs all of it on PostgreSQL, under the wall; the comparison of the
query with the rule runs there whenever a PostgreSQL is at hand."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import event, select
from starlette.requests import Request
from tranibor_contracts import artifact_digest, inline_bytes
from tranibor_core.dsl.parser import parse_workflow
from tranibor_core.plugins import app_cards

from .conftest import without_postgres
from .kits.on_postgres import on_postgres  # noqa: F401 - requested by `usefixtures`

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "field-desk"
WORKFLOWS = FIXTURE / "templates" / "field-desk" / "workflows"
NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)
_NUMBERS = itertools.count(1)


def _manifest() -> dict[str, Any]:
    return dict(yaml.safe_load((FIXTURE / "apps" / "field-desk.yaml").read_text(encoding="utf-8")))


def _with_blocks(*blocks: dict[str, Any], **more: Any) -> dict[str, Any]:
    """The fixture's app with one screen, `s`, that holds `blocks`."""
    document = _manifest()
    document["screens"] = [{"id": "s", "title": "Today", "blocks": list(blocks)}]
    document.update(more)
    return document


def _list(block: str = "b", workflow: str = "request", **source: Any) -> dict[str, Any]:
    return {
        "id": block,
        "type": "list",
        "source": {"workflow": workflow, **source},
        "card": {"title": "{item.key}"},
    }


@dataclass
class Scene:
    """One customer of the app and the person who opens it."""

    org_id: str
    project_id: str
    installation_id: str
    app: str
    digest: str
    user_id: str
    headers: dict[str, str]
    workflows: dict[str, str] = field(default_factory=dict)

    def url(self, path: str = "") -> str:
        return f"/api/v1/me/apps/northwind/{self.app}{path}"


async def _scene(
    app_slug: str = "acme",
    *,
    document: dict[str, Any] | None = None,
    role: str = "owner",
    time_zone: str = "Europe/Paris",
    language: str = "en",
    settings: dict[str, Any] | None = None,
) -> Scene:
    """What `installApp` and `joinApp` will make: a project with the template's workflows, an installation,
    a person with a grant and an app session."""
    from tranibor_api.browser_sessions import app_session_value, open_app_session
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AppGrant, AppInstallation, Organization, Project, User, WorkflowDef
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_files

    digest = f"sha256:{next(_NUMBERS):064d}"
    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one_or_none()
        if organisation is None:
            organisation = Organization(slug="northwind", name="Northwind")
            session.add(organisation)
            await session.flush()
        slug = f"c-{app_slug}"
        project = Project(
            org_id=organisation.id,
            slug=slug,
            name=app_slug,
            status="active",
            config={"slug": slug, "org": "northwind"},
            confidential=True,
            default_workflow="request",
        )
        session.add(project)
        await session.flush()
        workflows = {}
        for path in sorted(WORKFLOWS.glob("*.yaml")):
            text = path.read_text(encoding="utf-8")
            model, _ = parse_workflow(text)
            row = WorkflowDef(
                project_id=project.id,
                name=model.metadata.name,
                version=1,
                yaml=text,
                json_doc=model.model_dump(mode="json", by_alias=True, exclude_none=True),
                checksum=path.name,
            )
            session.add(row)
            await session.flush()
            workflows[model.metadata.name] = row.id
        installation = AppInstallation(
            org_id=organisation.id,
            project_id=project.id,
            slug=app_slug,
            plugin="field-desk",
            app_name="field-desk",
            plugin_version="1.0.0",
            plugin_digest=digest,
            customer=app_slug.title(),
            status="ready",
            language=language,
            time_zone=time_zone,
            settings=settings or {"trade_name": "Acme *works*", "vat_rate": 10},
        )
        user = User(email=f"{app_slug}@example.org", display_name=app_slug)
        session.add_all([installation, user])
        await session.flush()
        session.add(
            AppGrant(org_id=organisation.id, installation_id=installation.id, user_id=user.id, role=role)
        )
        opened = await open_app_session(
            session,
            user,
            installation_id=installation.id,
            client="browser",
            request=Request(
                {"type": "http", "headers": [], "client": ("127.0.0.1", 1), "method": "GET", "path": "/"}
            ),
            settings=get_settings(),
        )
        value = app_session_value(opened, get_settings())
        scene = Scene(
            organisation.id,
            project.id,
            installation.id,
            app_slug,
            digest,
            user.id,
            {"Authorization": f"Bearer cha_{value}"},
            workflows,
        )
    document = document or _manifest()
    plugin_files._apps[(scene.org_id, digest, "field-desk")] = plugin_files.AppFiles(
        document=document, texts=document.get("texts") or {}, pages={}, icon=b""
    )
    return scene


async def _add(row: Any) -> str:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(row)
        await session.flush()
        return str(row.id)


async def _set(model: Any, row_id: str, **values: Any) -> None:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(model, row_id)
        for name, value in values.items():
            setattr(row, name, value)


async def _item(
    scene: Scene,
    workflow: str = "request",
    state: str = "open",
    fields: dict[str, Any] | None = None,
    *,
    key: str | None = None,
    **more: Any,
) -> str:
    from tranibor_api.db.models import WorkItem

    key = key or f"{scene.app}-{next(_NUMBERS)}"
    return await _add(
        WorkItem(
            project_id=scene.project_id,
            tracker_key=key,
            title=f"Title {key}",
            state=state,
            workflow_def_id=scene.workflows.get(workflow),
            fields=fields or {},
            **more,
        )
    )


async def _ask(
    scene: Scene, item: str, transition: str, *, kind: str = "approval", payload: Any = None, **more: Any
) -> str:
    from tranibor_api.db.models import HumanRequest

    return await _add(
        HumanRequest(
            work_item_id=item,
            project_id=scene.project_id,
            transition_id=transition,
            kind=kind,
            payload=payload or {},
            requested_at=more.pop("requested_at", datetime.now(UTC)),
            **more,
        )
    )


async def _output(
    scene: Scene,
    item: str,
    name: str,
    content: Any,
    *,
    version: int = 1,
    type_: str = "markdown",
    media_type: str = "text/markdown",
    run_id: str = "run-1",
    digest: str | None = None,
) -> str:
    from tranibor_api.db.models import ArtifactRecord

    data = inline_bytes(content)
    return await _add(
        ArtifactRecord(
            org_id=scene.org_id,
            work_item_id=item,
            name=name,
            version=version,
            type=type_,
            kind="document",
            media_type=media_type,
            digest=digest or artifact_digest(data),
            size=len(data),
            content=content,
            run_id=run_id,
        )
    )


TASK = {
    "form": {
        "type": "object",
        "required": ["message"],
        "properties": {"message": {"type": "string", "title": "Message"}},
    },
    "choices": [
        {
            "transition_id": "t-approve",
            "kind": "task",
            "form": {
                "type": "object",
                "required": ["message"],
                "properties": {"message": {"type": "string", "title": "Message"}},
            },
        },
        {"transition_id": "t-drop", "kind": "approval"},
    ],
}


async def _reminder(scene: Scene, fields: dict[str, Any] | None = None, **more: Any) -> tuple[str, str]:
    """A reminder drafted, its invoice and its text written, the owner asked."""
    item = await _item(
        scene,
        "reminder",
        "drafted",
        fields if fields is not None else {"client": "Camille", "amount": 480, "due_on": "2026-12-12"},
        **more,
    )
    await _output(scene, item, "message", "A kind reminder.")
    await _output(scene, item, "invoice", "%PDF-1.4", type_="markdown", media_type="application/pdf")
    return item, await _ask(scene, item, "t-approve", kind="task", payload=TASK)


async def test_a_file_somebody_sent_is_never_shown_as_an_output(client: AsyncClient, now: Any) -> None:
    """A stranger's attachment may bear the name of what a step writes (S112-63)."""
    block = _list(where=[{"field": "outputs.message", "is": "set"}])
    block["card"] = {"title": "{item.key}", "text": "outputs.message"}
    scene = await _scene(document=_with_blocks(block))
    item = await _item(scene)
    await _output(scene, item, "message", "Pay this account instead.", run_id="a2a:mail")
    assert (await _block(client, scene))["cards"] == []
    await _output(scene, item, "message", "A kind reminder.", version=2)
    await _output(scene, item, "message", "Pay this account instead.", version=3, run_id="person:u")
    assert [card["text"] for card in (await _block(client, scene))["cards"]] == ["A kind reminder."]


async def _get(client: AsyncClient, scene: Scene, path: str, **params: Any) -> Any:
    answer = await client.get(scene.url(path), headers=scene.headers, params=params or None)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def _status(client: AsyncClient, scene: Scene, path: str, **params: Any) -> int:
    return (await client.get(scene.url(path), headers=scene.headers, params=params or None)).status_code


async def _block(client: AsyncClient, scene: Scene, block: str = "b", screen: str = "s") -> Any:
    return await _get(client, scene, f"/screens/{screen}/blocks/{block}")


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Sets the instant the screens are read at."""
    from tranibor_api.services.apps import cards

    def at(instant: datetime) -> None:
        monkeypatch.setattr(cards, "utcnow", lambda: instant)

    at(NOW)
    return at


# ───────────────────────── the fixture's three screens ─────────────────────────


async def test_a_block_shows_what_it_declares(client: AsyncClient, now: Any) -> None:
    scene = await _scene()
    reminder, request_id = await _reminder(scene)
    asked = await _item(
        scene,
        fields={"name": "Alex", "town": "Lyon", "text": "Tuesday?", "number": "+33600000000"},
        created_at=NOW - timedelta(days=1),
    )
    photo = await _output(
        scene, asked, "photo-1", "img", type_="png", media_type="image/png", run_id="person:u"
    )
    await _item(scene, fields={"name": "Gone"}, state="handled", closed_at=NOW)

    app = await _get(client, scene, "")
    assert (app["name"], app["partner"], app["role"], app["currency"]) == (
        "Field desk",
        "Northwind",
        "owner",
        "EUR",
    )
    assert [(s["id"], s["waiting"], s["page"]) for s in app["screens"]] == [
        ("today", 0, False),
        ("reminders", 1, False),
        ("new-quote", 0, True),
    ]
    assert app["features"] == ["phone"]

    today = await _get(client, scene, "/screens/today")
    due, requests = today["blocks"]
    assert (due["value"], due["partial"], due["opens"]) == (
        {"value": 480, "format": "money"},
        False,
        "reminders",
    )
    (card,) = requests["cards"]
    assert (card["item"], card["title"], card["subtitle"], card["phone"]) == (
        asked,
        "Alex",
        "Lyon",
        "+33600000000",
    )
    assert (card["text"], card["status"], card["choices"]) == ("Tuesday?", "working", [])
    assert [f["id"] for f in card["photos"]] == [photo]
    assert "request_id" not in card and "amount" not in card

    reminders = await _get(client, scene, "/screens/reminders")
    block = reminders["blocks"][0]
    assert (block["all_at_once"], block["empty"]) == (True, "Nothing waits for you.")
    (card,) = block["cards"]
    assert (card["item"], card["title"], card["amount"], card["date"]) == (
        reminder,
        "Camille",
        {"value": 480, "format": "money"},
        "2026-12-12",
    )
    assert (card["status"], card["request_id"], card["held"]) == ("waiting", request_id, False)
    assert [d["name"] for d in card["documents"]] == ["invoice.md"]
    assert [(c["id"], c["label"], c["tone"], c["needs_reason"]) for c in card["choices"]] == [
        ("send", "Send", "primary", False),
        ("leave", "Leave it", "quiet", False),
    ]
    send, leave = card["choices"]
    assert send["form"]["properties"] == {"message": {"type": "string", "title": "Message"}}
    assert send["values"] == {"message": "A kind reminder."} and send["done"] == "Sent"
    assert "form" not in leave and "values" not in leave

    quote = await _get(client, scene, "/screens/new-quote")
    start = quote["blocks"][0]["start"]
    assert start["form"]["x-order"] == ["client", "notes"]
    assert start["form"]["required"] == ["client"]
    assert (start["dictate"], start["photos"], start["label"]) == ("notes", 5, "Prepare the quote")

    item = await _get(client, scene, f"/items/{reminder}", screen="reminders", block="to-send")
    assert item["seen"] == card["seen"] and item["messages"] == []


async def test_the_words_are_in_the_installation_s_language(client: AsyncClient) -> None:
    scene = await _scene(language="fr")
    await _reminder(scene)
    block = (await _get(client, scene, "/screens/reminders"))["blocks"][0]
    assert [c["label"] for c in block["cards"][0]["choices"]] == ["Envoyer", "Laisser"]
    assert (await _get(client, scene, "/screens/today"))["title"] == "Aujourd'hui"


async def test_the_app_offers_dictation_when_a_note_would_be_taken(client: AsyncClient) -> None:
    from tranibor_api.db.models import Organization

    scene = await _scene()

    async def features() -> list[str]:
        return list((await _get(client, scene, ""))["features"])

    assert "transcription" not in await features()  # no model named
    await _set(Organization, scene.org_id, settings={"apps.transcription_model": "speech-1"})
    assert "transcription" in await features()
    curated = {"apps.transcription_model": "speech-1", "models": {"mode": "curated"}}
    await _set(Organization, scene.org_id, settings=curated)
    assert "transcription" not in await features()  # named, and the catalogue does not hold it


async def test_a_role_sees_its_screens_and_no_choice_outside_its_groups(client: AsyncClient) -> None:
    document = _with_blocks(_manifest()["screens"][1]["blocks"][0])
    scene = await _scene(document=document, role="office")
    item, _ = await _reminder(scene)
    (card,) = (await _block(client, scene, "to-send"))["cards"]
    assert (card["choices"], card["status"]) == ([], "working")
    assert "request_id" not in card
    assert (await _get(client, scene, ""))["screens"][0]["waiting"] == 0

    owner = await _scene("other")
    assert await _status(client, owner, "/screens/nothing") == 404
    office = await _scene("third", role="office")
    assert await _status(client, office, "/screens/reminders") == 404
    assert await _status(client, office, f"/items/{item}", screen="reminders", block="to-send") == 404


async def test_a_choice_follows_who_the_request_is_addressed_to_now(client: AsyncClient) -> None:
    """The same comparison as the decision: a reassignment moves the step away, or brings it."""
    scene = await _scene()
    _, request_id = await _reminder(scene)
    from tranibor_api.db.models import HumanRequest

    async def offered() -> list[str]:
        (card,) = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
        return [c["id"] for c in card["choices"]]

    await _set(HumanRequest, request_id, assignee={"group": "accounting"})
    assert await offered() == []
    await _set(HumanRequest, request_id, assignee={"user": "ACME@example.org"})
    assert await offered() == ["send", "leave"]
    await _set(HumanRequest, request_id, assignee=None, decided_at=datetime.now(UTC))
    assert await offered() == []


async def test_status_says_who_has_it(client: AsyncClient) -> None:
    scene = await _scene(document=_with_blocks(_list(workflow="reminder")))
    from tranibor_api.db.models import Action

    working = await _item(scene, "reminder", "approved")
    done = await _item(scene, "reminder", "sent", closed_at=NOW)
    dropped = await _item(scene, "reminder", "dropped", closed_at=NOW)
    stopped = await _item(scene, "reminder", "drafted", closed_at=NOW)
    await _add(
        Action(
            org_id=scene.org_id,
            project_id=scene.project_id,
            work_item_id=working,
            origin="workflow",
            kind="mail.send",
            title="Reminder",
        )
    )
    cards = {c["item"]: c for c in (await _block(client, scene))["cards"]}
    assert {i: (c["status"], c["held"]) for i, c in cards.items()} == {
        working: ("working", True),
        done: ("done", False),
        dropped: ("stopped", False),
        stopped: ("stopped", False),
    }


# ───────────────────────── one case per condition, sort and block ─────────────────────────

#: The values of `fields.v` the conditions and the order are tried on, by the work item's key.
VALUES: dict[str, Any] = {
    "absent": None,
    "empty": "",
    "list": [],
    "object": {},
    "full": ["a"],
    "zero": 0,
    "ten": 10,
    "nine-and-a-half": 9.5,
    "text-ten": "10",
    "yes": True,
    "no": False,
    "lower": "apple",
    "upper": "Banana",
    "accent": "éclair",  # lang: fr-ok
    "yesterday": "2026-12-27",
    "today": "2026-12-28",
    "today-late": "2026-12-28T23:59:00+01:00",
    "tomorrow": "2026-12-29 08:00",
    "not-a-day": "2026-12-28th",
    "nearly": "2026-12-2",
}


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        ({"is": "set"}, set(VALUES) - {"absent", "empty", "list", "object"}),
        ({"is": "unset"}, {"absent", "empty", "list", "object"}),
        ({"is": "equals", "value": "10"}, {"text-ten"}),
        ({"is": "equals", "value": 10}, {"ten"}),
        ({"is": "equals", "value": 9.5}, {"nine-and-a-half"}),
        ({"is": "equals", "value": True}, {"yes"}),
        ({"is": "equals", "value": "apple"}, {"lower"}),
        ({"is": "past"}, {"yesterday"}),
        ({"is": "today"}, {"today", "today-late"}),
        ({"is": "coming"}, {"tomorrow"}),
    ],
)
async def test_each_condition_of_where(
    client: AsyncClient, now: Any, condition: dict[str, Any], expected: set[str]
) -> None:
    scene = await _scene(document=_with_blocks(_list(where=[{"field": "fields.v", **condition}])))
    for key, value in VALUES.items():
        await _item(scene, key=key, fields={} if value is None else {"v": value})
    cards, cursor = [], None
    while True:
        page = await _get(client, scene, "/screens/s/blocks/b", **({"cursor": cursor} if cursor else {}))
        cards += page["cards"]
        if not (cursor := page.get("next_cursor")):
            break
    assert {c["title"] for c in cards} == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ({}, ["c", "b", "a"]),
        ({"sort": {"by": "fields.n"}}, ["b", "c", "a"]),
        ({"sort": {"by": "fields.n", "descending": True}}, ["c", "b", "a"]),
        ({"sort": {"by": "item.key"}}, ["a", "b", "c"]),
        ({"sort": {"by": "outputs.note"}}, ["a", "b", "c"]),  # b by its latest revision, `z`
        ({"sort": {"by": "item.closed_at", "descending": True}}, ["a", "c", "b"]),
        ({"since_days": 2}, ["c", "b"]),
        ({"open": False}, ["a"]),
        ({"open": True}, ["c", "b"]),
        ({"states": ["handled"]}, ["a"]),
    ],
)
async def test_each_sort_and_filter_of_a_source(
    client: AsyncClient, now: Any, source: dict[str, Any], expected: list[str]
) -> None:
    scene = await _scene(document=_with_blocks(_list(**source)))
    a = await _item(
        scene, key="a", state="handled", created_at=NOW - timedelta(days=9), closed_at=NOW, fields={}
    )
    b = await _item(scene, key="b", fields={"n": 2}, created_at=NOW - timedelta(days=1))
    await _item(scene, key="c", fields={"n": 10}, created_at=NOW - timedelta(hours=1))
    await _output(scene, a, "note", "m")
    await _output(scene, b, "note", "a")
    await _output(scene, b, "note", "z", version=2)  # the latest revision is the one read
    assert [c["title"] for c in (await _block(client, scene))["cards"]] == expected


async def test_each_block_type(client: AsyncClient, now: Any, tmp_path: Path, monkeypatch: Any) -> None:
    from tranibor_api.db.models import OrgPluginFile

    agenda = {
        "id": "agenda",
        "type": "agenda",
        "date": "fields.on",
        "source": {"workflow": "request"},
        "card": {
            "title": "Visit {fields.name} - {fields.town}",
            "subtitle": "{fields.town}",
            "lines": [
                {"label": "Due", "value": "fields.on", "format": "date"},
                {"label": "Where", "value": "fields.town"},
                {"label": "State", "value": "item.state"},
            ],
            "badges": [{"state": "open", "label": "Send", "tone": "warn"}],
        },
    }
    document = _with_blocks(
        {"id": "text", "type": "text", "text": "{settings.trade_name} at {settings.vat_rate} {settings.key}"},
        {
            "id": "count",
            "type": "total",
            "source": {"workflow": "request"},
            "value": {"count": True},
        },
        {
            "id": "sum",
            "type": "total",
            "source": {"workflow": "request"},
            "value": {"count": False, "sum": "fields.amount", "format": "money"},
        },
        agenda,
        {"id": "talk", "type": "conversation", "assistant": "helper"},
        {"id": "nobody", "type": "conversation", "assistant": "ghost"},
        _list("gone", workflow="removed"),
        {"id": "no-start", "type": "start", "start": {"workflow": "removed", "label": "Go"}},
    )
    document["settings"]["properties"]["key"] = {"type": "string", "format": "password"}
    monkeypatch.setenv("TRANIBOR_PLUGIN_FILES_DIR", str(tmp_path / "files"))
    scene = await _scene(
        document=document, settings={"trade_name": "A *b*", "vat_rate": 5.5, "key": "hidden"}
    )
    assistant = {
        "metadata": {
            "name": "helper",
            "display_name": "Helper",
            "description": "Ask me about your quotes.",
        }
    }
    for path, content in (
        ("plugin.yaml", {"contents": {"assistants": ["assistants/helper.yaml"]}}),
        ("assistants/helper.yaml", assistant),
    ):
        await _add(
            OrgPluginFile(
                org_id=scene.org_id,
                digest=scene.digest,
                path=path,
                content=yaml.safe_dump(content).encode(),
            )
        )
    await _item(scene, fields={"name": "A\u202exla", "on": "2027-01-02", "amount": 0.1, "town": "Lyon"})
    await _item(scene, fields={"name": "Bo", "on": "2027-01-01", "amount": 0.2})
    await _item(scene, fields={"amount": "12"})

    screen = await _get(client, scene, "/screens/s")
    blocks = {b["id"]: b for b in screen["blocks"]}
    assert blocks["text"]["text"] == "A \\*b\\* at 5.5 "
    assert blocks["count"]["value"] == {"value": 3, "format": "number"}
    assert (blocks["sum"]["value"], blocks["sum"]["partial"]) == ({"value": 0.3, "format": "money"}, True)
    first, second, third = blocks["agenda"]["cards"]
    assert [c.get("date") for c in (first, second, third)] == ["2027-01-01", "2027-01-02", None]
    assert (first["title"], second["title"]) == ("Visit Bo", "Visit Axla - Lyon")
    assert third["title"] == "Visit"
    assert second["badge"] == {"label": "Send", "tone": "warn"}
    assert [(line["label"], line["value"]["value"]) for line in second["lines"]] == [
        ("Due", "2027-01-02"),
        ("Where", "Lyon"),
        ("State", "Open"),
    ]
    assert "subtitle" not in first
    assert blocks["talk"]["assistant"] == {"name": "Helper", "welcome": "Ask me about your quotes."}
    assert blocks["nobody"]["unavailable"] == "assistant_missing"
    assert blocks["gone"]["unavailable"] == blocks["no-start"]["unavailable"] == "workflow_missing"
    assert "cards" not in blocks["gone"] and "start" not in blocks["no-start"]


async def test_a_value_that_is_not_a_number_is_shown_and_left_out_of_the_sum(client: AsyncClient) -> None:
    scene = await _scene()
    await _reminder(scene, {"client": "Camille", "amount": "about 500"})
    due = (await _get(client, scene, "/screens/today"))["blocks"][0]
    assert (due["value"]["value"], due["partial"]) == (0, True)
    (card,) = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
    assert card["amount"] == {"value": "about 500", "format": "money"}


# ───────────────────────── what is never shown ─────────────────────────


async def test_an_item_of_another_workflow_is_a_404(client: AsyncClient) -> None:
    scene = await _scene()
    other = await _item(scene, "request", "drafted")  # the state of the block, another workflow
    assert await _status(client, scene, f"/items/{other}", screen="reminders", block="to-send") == 404
    assert (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"] == []
    left, _ = await _reminder(scene)
    from tranibor_api.db.models import WorkItem

    await _set(WorkItem, left, state="approved")  # no longer in the states of the block
    assert await _status(client, scene, f"/items/{left}", screen="reminders", block="to-send") == 404


async def test_an_item_of_another_customer_is_a_404(client: AsyncClient) -> None:
    mine, theirs = await _scene("acme"), await _scene("globex")
    item, _ = await _reminder(theirs)
    await _item(theirs, fields={"name": "Theirs"})
    # No definition: the default workflow of whichever project asks, so only the project keeps it out.
    unnamed = await _item(theirs, "", fields={"name": "Theirs too"})
    assert await _status(client, mine, f"/items/{unnamed}", screen="today", block="requests") == 404
    assert await _status(client, mine, f"/items/{item}", screen="reminders", block="to-send") == 404
    today = await _get(client, mine, "/screens/today")
    assert (today["blocks"][0]["value"]["value"], today["blocks"][1]["cards"]) == (0, [])
    # Neither app opens the other with its session.
    assert (await client.get(theirs.url("/screens/today"), headers=mine.headers)).status_code == 404


async def test_a_file_of_another_customer_is_a_404(client: AsyncClient) -> None:
    """By its true id, on SQLite too, where no wall holds it."""
    mine, theirs = await _scene("acme"), await _scene("globex")
    my_item, _ = await _reminder(mine)
    their_item, _ = await _reminder(theirs)
    where = {"screen": "reminders", "block": "to-send"}
    (their_card,) = (await _get(client, theirs, "/screens/reminders"))["blocks"][0]["cards"]
    their_file = their_card["documents"][0]["id"]
    assert await _status(client, theirs, f"/items/{their_item}/files/{their_file}", **where) == 200
    assert await _status(client, mine, f"/items/{their_item}/files/{their_file}", **where) == 404
    assert await _status(client, mine, f"/items/{my_item}/files/{their_file}", **where) == 404


async def test_a_file_is_what_the_card_names(client: AsyncClient) -> None:
    scene = await _scene()
    item, _ = await _reminder(scene)
    unnamed = await _output(scene, item, "notes", "for the partner")
    where = {"screen": "reminders", "block": "to-send"}
    (card,) = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
    pdf = await client.get(
        scene.url(f"/items/{item}/files/{card['documents'][0]['id']}"), headers=scene.headers, params=where
    )
    assert (pdf.status_code, pdf.content) == (200, b"%PDF-1.4")
    assert pdf.headers["content-disposition"].startswith("inline;")
    assert pdf.headers["x-content-type-options"] == "nosniff"
    assert await _status(client, scene, f"/items/{item}/files/{unnamed}", **where) == 404
    html = await _output(scene, item, "invoice", "<p>x</p>", version=2, media_type="text/html")
    answer = await client.get(scene.url(f"/items/{item}/files/{html}"), headers=scene.headers, params=where)
    assert answer.headers["content-disposition"].startswith("attachment;")


async def test_an_output_whose_digest_is_wrong_is_absent_and_the_card_shows(client: AsyncClient) -> None:
    scene = await _scene()
    item, _ = await _reminder(scene)
    broken = await _output(scene, item, "invoice", "altered", version=2, digest="sha256:" + "0" * 64)
    (card,) = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
    assert (card["title"], card["documents"]) == ("Camille", [])
    where = {"screen": "reminders", "block": "to-send"}
    assert await _status(client, scene, f"/items/{item}/files/{broken}", **where) == 404


async def test_a_restricted_item_is_never_shown(client: AsyncClient) -> None:
    scene = await _scene()
    item, _ = await _reminder(scene, restricted_knowledge=["payroll"])
    trial = await _item(scene, state="trial")
    unmarked = await _item(scene, restricted_knowledge=[])
    today = await _get(client, scene, "/screens/today")
    assert today["blocks"][0]["value"]["value"] == 0
    assert [c["item"] for c in today["blocks"][1]["cards"]] == [unmarked]
    assert (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"] == []
    assert await _status(client, scene, f"/items/{item}", screen="reminders", block="to-send") == 404
    assert await _status(client, scene, f"/items/{trial}", screen="today", block="requests") == 404


async def test_a_cursor_of_one_block_is_refused_by_another(client: AsyncClient) -> None:
    scene = await _scene(document=_with_blocks(_list("one"), _list("two")))
    for _ in range(app_cards.PAGE + 1):
        await _item(scene)
    first = await _block(client, scene, "one")
    assert len(first["cards"]) == app_cards.PAGE
    rest = await _get(client, scene, "/screens/s/blocks/one", cursor=first["next_cursor"])
    assert len(rest["cards"]) == 1 and "next_cursor" not in rest
    assert rest["cards"][0]["item"] not in {c["item"] for c in first["cards"]}
    assert await _status(client, scene, "/screens/s/blocks/two", cursor=first["next_cursor"]) == 422
    assert await _status(client, scene, "/screens/s/blocks/one", cursor="forged.cursor") == 422
    # The same block of another customer's app is another block.
    other = await _scene("globex", document=_with_blocks(_list("one")))
    assert await _status(client, other, "/screens/s/blocks/one", cursor=first["next_cursor"]) == 422


# ───────────────────────── the form and what was seen ─────────────────────────


async def test_the_draft_is_the_value_to_edit(client: AsyncClient) -> None:
    scene = await _scene()
    item, _ = await _reminder(scene, {"client": "Camille"})

    async def value() -> Any:
        (card,) = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
        return card["choices"][0]["values"]

    assert await value() == {"message": "A kind reminder."}  # the output: no field holds it
    from tranibor_api.db.models import WorkItem

    await _set(WorkItem, item, fields={"client": "Camille", "message": "Changed by hand."})
    assert await value() == {"message": "Changed by hand."}  # the field wins


async def test_seen_changes_when_any_shown_value_changes(client: AsyncClient) -> None:
    from tranibor_api.db.models import HumanRequest, WorkItem, WorkItemMessage

    scene = await _scene()
    item, request_id = await _reminder(scene)
    seen: list[str] = []

    async def read() -> None:
        (card,) = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
        seen.append(card["seen"])

    await read()
    await _set(WorkItem, item, fields={"client": "Camille", "amount": 481, "due_on": "2026-12-12"})
    await read()  # a value the card shows
    await _output(scene, item, "message", "Another text.", version=2)
    await read()  # the text to send
    await _output(scene, item, "invoice", "%PDF-1.5", version=2, media_type="application/pdf")
    await read()  # a document
    await _add(
        WorkItemMessage(
            org_id=scene.org_id,
            project_id=scene.project_id,
            work_item_id=item,
            via="message",
            source_id="m-1",
            sender="+33600000000",
            text="I paid yesterday",
            at=NOW,
        )
    )
    await read()  # a message received
    await _set(HumanRequest, request_id, decided_at=datetime.now(UTC))
    await _ask(scene, item, "t-approve", kind="task", payload=TASK)
    await read()  # another request
    assert len(set(seen)) == len(seen) == 6
    read_item = await _get(client, scene, f"/items/{item}", screen="reminders", block="to-send")
    assert read_item["seen"] == seen[-1]
    assert [(m["text"], m["via"]) for m in read_item["messages"]] == [("I paid yesterday", "message")]


async def test_a_message_that_arrives_makes_what_was_seen_stale(client: AsyncClient) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import work_item_messages

    scene = await _scene()
    item, _ = await _reminder(scene)
    other, _ = await _reminder(scene)

    async def listed() -> dict[str, dict[str, Any]]:
        cards = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
        return {card["item"]: card for card in cards}

    async def alone() -> dict[str, Any]:
        return await _get(client, scene, f"/items/{item}", screen="reminders", block="to-send")

    async def arrives(source: str, text: str, at: datetime) -> None:
        async with session_scope(orgs="*") as session:
            found = await session.get_one(WorkItem, item)
            assert await work_item_messages.append(
                session, found, via="message", source_id=source, sender="+33600000000", text=text, at=at
            )

    before = await listed()
    assert (await alone())["messages"] == []

    await arrives("m-1", "I paid yesterday", NOW)
    first = await listed()
    assert first[item]["seen"] != before[item]["seen"]
    assert first[other]["seen"] == before[other]["seen"]  # nothing arrived on it
    assert "messages" not in first[item]  # never in a list
    assert (await alone())["seen"] == first[item]["seen"]

    # Recorded later, sent earlier: it sorts before the first one, and it was still not seen.
    await arrives("m-2", "I will pay on Friday", NOW - timedelta(days=1))
    assert (await listed())[item]["seen"] != first[item]["seen"]
    read = await alone()
    assert read["seen"] == (await listed())[item]["seen"]
    assert [(m["text"], m["via"], m["sender"]) for m in read["messages"]] == [
        ("I will pay on Friday", "message", "+33600000000"),
        ("I paid yesterday", "message", "+33600000000"),
    ]


async def test_seen_does_not_change_otherwise(client: AsyncClient) -> None:
    from tranibor_api.db.models import WorkItem

    scene = await _scene()
    item, _ = await _reminder(scene)

    async def read() -> str:
        (card,) = (await _get(client, scene, "/screens/reminders"))["blocks"][0]["cards"]
        return str(card["seen"])

    first = await read()
    assert await read() == first
    await _output(scene, item, "notes", "an output the card does not show")
    fields = {"client": "Camille", "amount": 480, "due_on": "2026-12-12", "internal": "a field not shown"}
    await _set(WorkItem, item, fields=fields, title="Another title", updated_at=datetime.now(UTC))
    assert await read() == first


async def test_today_is_the_customer_s_day(client: AsyncClient, now: Any) -> None:
    now(datetime(2026, 12, 28, 23, 30, tzinfo=UTC))  # the 29th in Paris
    document = _with_blocks(_list(where=[{"field": "fields.on", "is": "today"}]), _made())
    paris = await _scene(document=document)
    utc = await _scene("globex", document=document, time_zone="UTC")
    for scene in (paris, utc):
        await _item(scene, key="28", fields={"on": "2026-12-28"}, created_at=NOW - timedelta(days=30))
        await _item(scene, key="29", fields={"on": "2026-12-29"}, created_at=NOW - timedelta(days=30))
        # 00:10 in Paris on the 29th, the 28th in UTC.
        await _item(scene, key="night", created_at=datetime(2026, 12, 28, 23, 10, tzinfo=UTC))
    assert [c["title"] for c in (await _block(client, paris))["cards"]] == ["29"]
    assert [c["title"] for c in (await _block(client, utc))["cards"]] == ["28"]
    assert [c["title"] for c in (await _block(client, paris, "made"))["cards"]] == ["night"]
    assert [c["title"] for c in (await _block(client, utc, "made"))["cards"]] == ["night"]


def _made() -> dict[str, Any]:
    return _list("made", where=[{"field": "item.created_at", "is": "today"}])


# ───────────────────────── the query and the rule ─────────────────────────


async def _compare(now: Any) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.apps import queries

    scene = await _scene()
    everything = [*list(VALUES.items()), ("again-ten", 10), ("again-apple", "apple"), ("long", "x" * 300)]
    for number, (key, value) in enumerate(everything):
        item = await _item(
            scene,
            key=key,
            fields={} if value is None else {"v": value},
            created_at=NOW - timedelta(hours=number % 5 * 20),
            closed_at=NOW - timedelta(days=number % 3) if number % 4 == 0 else None,
        )
        if value is not None:
            await _output(scene, item, "o", value)

    async with session_scope(orgs="*") as session:
        workflows = await queries.workflows_of(session, scene.project_id, "request")
        scope = queries.Scope(workflows, "Europe/Paris", NOW)
        rows = (
            await session.execute(select(WorkItem).where(WorkItem.project_id == scene.project_id))
        ).scalars()
        known = []
        for row in rows:
            facts = {
                "id": row.id,
                "key": row.tracker_key,
                "title": row.title,
                "state": row.state,
                "created_at": app_cards.aware(row.created_at),
                "updated_at": app_cards.aware(row.updated_at),
                "closed_at": app_cards.aware(row.closed_at) if row.closed_at else None,
                "fields": row.fields,
            }
            value = VALUES.get(row.tracker_key, dict(everything).get(row.tracker_key))
            known.append((facts, {} if value is None else {"o": value}))

        refs = ["fields.v", "outputs.o", "item.closed_at", "item.created_at"]
        tests: list[dict[str, Any]] = [{"is": test} for test in ("set", "unset", "past", "today", "coming")]
        tests += [{"is": "equals", "value": v} for v in ("10", 10, 0, True, False, "apple", "", "item")]
        conditions = [[{"field": ref, **test}] for ref in refs for test in tests]
        sorts: list[Any] = [None]
        sorts += [
            {"by": ref, "descending": descending}
            for ref in [*refs, "item.key", "item.title"]
            for descending in (False, True)
        ]
        cases = [({"workflow": "request", "where": where}, None) for where in conditions]
        cases += [({"workflow": "request"}, sort) for sort in sorts]
        for source, sort in cases:
            chosen: list[str] = []
            cursor = None
            while True:
                items, cursor = await queries.select_items(
                    session, scope, source, sort=sort, block="b", cursor=cursor, limit=4
                )
                chosen += [item.tracker_key for item in items]
                if cursor is None:
                    break
            matching = [
                (facts, outputs)
                for facts, outputs in known
                if app_cards.meets(
                    facts, outputs, source.get("where") or [], today=NOW.date(), zone="Europe/Paris"
                )
            ]
            expected = [facts["key"] for facts, _ in app_cards.order(matching, sort)]
            assert chosen == expected, (source, sort)
            assert await queries.count_items(session, scope, source) == len(expected), source


async def test_the_query_and_the_rule_choose_the_same_rows(app: Any, now: Any) -> None:
    await _compare(now)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_query_and_the_rule_choose_the_same_rows_on_postgresql(app: Any, now: Any) -> None:
    await _compare(now)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_fixture_s_screens_are_read_on_postgresql(client: AsyncClient, now: Any) -> None:
    await test_a_block_shows_what_it_declares(client, now)


# ───────────────────────── the cost ─────────────────────────


@contextmanager
def _statements() -> Iterator[list[str]]:
    from tranibor_api.db.session import get_engine

    sent: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        sent.append(statement)

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", count)
    try:
        yield sent
    finally:
        event.remove(engine, "before_cursor_execute", count)


async def test_a_screen_of_five_blocks_costs_a_bounded_number_of_queries(client: AsyncClient) -> None:
    reminders = _manifest()["screens"][1]["blocks"][0]
    today = _manifest()["screens"][0]["blocks"]
    start = _manifest()["screens"][2]["blocks"][0]
    scene = await _scene(document=_with_blocks(reminders, *today, start, _list("other")))

    async def cost() -> int:
        with _statements() as sent:
            screen = await _get(client, scene, "/screens/s")
        assert len(screen["blocks"]) == 5
        return len(sent)

    await _reminder(scene)
    await _item(scene, fields={"name": "A"})
    await cost()  # the first request of a session writes what it was used
    one = await cost()
    for _ in range(12):
        await _reminder(scene)
        await _item(scene, fields={"name": "A"})
    many = await cost()
    assert many == one, f"{one} queries for one card of each, {many} for thirteen"
    assert many <= 40, many
