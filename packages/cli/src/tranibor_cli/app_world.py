# SPDX-License-Identifier: Apache-2.0
"""The example data of an app, answering the app's routes (S112-42): what `tranibor app preview` draws.

Every rule that makes a card, a list, a sum or a condition is `tranibor_core.plugins.app_cards`', the API's
own; this module brings made-up rows and rights, as `tranibor_api.services.apps.cards` brings real ones
(a test compares both). No code of the plugin is executed: its YAML is read by the validator's readers."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any

import yaml
from jsonschema import Draft202012Validator
from tranibor_contracts import ARTIFACT_TYPES, HumanActor, Workflow, artifact_digest, inline_bytes
from tranibor_core.dsl.engine import WorkflowEngine
from tranibor_core.dsl.groups import group_for
from tranibor_core.plugins import PluginError, app_cards, load_directory
from tranibor_core.plugins import apps as app_files

#: The organisation and the project of the example customer: what the addresses and `{project}` name.
ORG = "preview"
#: Screen widths a person may ask for, in pixels.
WIDTHS = (360, 390, 768)
LANGUAGES = ("en", "fr")
_NOTE = "This is what a dictated note looks like."

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNoaGgAAAMEAYFL09IQAAAAAElFTkSuQmCC"
)
PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"
)
_IMAGE_TYPES = {".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}

_ITEM = {
    "type": "object",
    "additionalProperties": False,
    "required": ["workflow", "state"],
    "properties": {
        "workflow": {"type": "string"},
        "state": {"type": "string"},
        "title": {"type": "string"},
        "fields": {"type": "object"},
        "outputs": {"type": "object"},
        "files": {"type": "object", "additionalProperties": {"enum": sorted(ARTIFACT_TYPES)}},
        "photos": {"type": "array", "items": {"type": "string"}},
        "created_at": {"type": "string"},
    },
}
EXAMPLE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "customer": {"type": "string"},
        "partner": {"type": "string"},
        "time_zone": {"type": "string"},
        "colour": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"},
        "settings": {"type": "object"},
        "items": {"type": "array", "maxItems": 500, "items": _ITEM},
    },
}


def example_ref(app: str) -> str:
    return f"examples/apps/{app}.yaml"


# -- what is wrong, and where -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Problem:
    file: str
    line: int
    message: str


class ProblemsError(Exception):
    def __init__(self, problems: list[Problem]) -> None:
        super().__init__("\n".join(f"{p.file}:{p.line}: {p.message}" for p in problems))
        self.problems = problems


_FILE = re.compile(r"(?P<file>[^:\s]+\.(?:ya?ml|html|json|png))(?::\s?(?P<rest>.*))?", re.DOTALL)
_LINE = re.compile(r"line (\d+): ")
_AT = re.compile(r"([A-Za-z0-9_.\[\]-]+(?:/[A-Za-z0-9_.\[\]-]+)*): ")
_POINTER = re.compile(r"\(/?([A-Za-z0-9_./-]+)\)$")


def _line_at(node: yaml.Node | None, path: str) -> int:
    """The line of the deepest part of `path` found: a key, an index, or the item of that `id` or `name`."""
    line = 1
    for part in path.split("/"):
        found: yaml.Node | None = None
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                if str(key.value) == part:
                    found, line = value, key.start_mark.line + 1
        elif isinstance(node, yaml.SequenceNode):
            if part.isdigit() and int(part) < len(node.value):
                found = node.value[int(part)]
            else:
                found = next((item for item in node.value if _named(item, part)), None)
            if found is not None:
                line = found.start_mark.line + 1
        if found is None:
            break
        node = found
    return line


def _named(node: yaml.Node, name: str) -> bool:
    return isinstance(node, yaml.MappingNode) and any(
        k.value in ("id", "name") and getattr(v, "value", None) == name for k, v in node.value
    )


def located(root: Path, message: str) -> Problem:
    """A refusal of the validator, with the file and the line it speaks of."""
    found = _FILE.fullmatch(message)
    if found is None:
        return Problem("plugin.yaml", 1, message)
    file, rest = found["file"], (found["rest"] or "").strip()
    if at := _LINE.match(rest):
        return Problem(file, int(at[1]), rest[at.end() :])
    node: yaml.Node | None = None
    if file.endswith((".yaml", ".yml")):
        try:
            node = yaml.compose(app_files._bytes_of(root, file, app_files.MAX_DOCUMENT_BYTES).decode())
        except yaml.MarkedYAMLError as broken:
            mark = broken.problem_mark or broken.context_mark
            return Problem(file, mark.line + 1 if mark else 1, f"{broken.problem or rest}")
        except (app_files.AppFileError, yaml.YAMLError, UnicodeDecodeError, RecursionError):
            node = None
    path = _AT.match(rest) or _POINTER.search(rest)
    return Problem(file, _line_at(node, path[1]) if path and node is not None else 1, rest or message)


# -- the plugin and its example data ----------------------------------------------------------------------


@dataclass
class Artifact:
    """One output of an example work item, or a photo handed with it, as the platform would keep it."""

    id: str
    name: str
    type: str
    media_type: str
    data: bytes
    content: Any = None
    #: a file a step wrote is stored: nothing reads its value
    stored: bool = False
    sent: bool = False
    version: int = 1

    @property
    def digest(self) -> str:
        return artifact_digest(self.data)


@dataclass
class ExampleItem:
    id: str
    workflow: str
    facts: dict[str, Any]
    artifacts: list[Artifact] = field(default_factory=list)
    request: int = 1

    def outputs(self) -> dict[str, Any]:
        return {a.name: a.content for a in self.artifacts if not (a.stored or a.sent)}

    @property
    def request_id(self) -> str:
        return f"example-request-{self.id[-4:]}-{self.request}"


class RefusedError(Exception):
    """An answer of the app's routes that is no success, as a problem document."""

    def __init__(self, status: int, detail: str, code: str | None = None, **more: Any) -> None:
        super().__init__(detail)
        self.status = status
        self.problem = {"status": status, "title": detail, "detail": detail, **more}
        if code:
            self.problem["code"] = code


def _not_found(what: str) -> RefusedError:
    return RefusedError(404, f"{what} not found", "not_found")


@dataclass
class World:
    """One example customer of one app, in memory."""

    root: Path
    app: dict[str, Any]
    plugin_version: str
    workflows: dict[str, Workflow]
    assistants: Mapping[str, Any]
    role: str
    language: str
    example: dict[str, Any]
    items: list[ExampleItem]
    clock: Callable[[], datetime]
    uploads: dict[str, Artifact] = field(default_factory=dict)

    # ── who and where ──

    @property
    def slug(self) -> str:
        return str(self.app["metadata"]["name"])

    @property
    def zone(self) -> str:
        return str(self.example.get("time_zone") or "UTC")

    @property
    def words(self) -> app_cards.Words:
        return app_cards.translator(self.app.get("texts"), self.language)

    @property
    def answers_for(self) -> set[str]:
        declared = self.app["roles"].get(self.role) or {}
        return {group_for(str(g), ORG) for g in declared.get("answers_for") or []}

    def _screens(self) -> list[Mapping[str, Any]]:
        return app_cards.screens_of(self.app, self.role)

    def screen_of(self, screen_id: str) -> Mapping[str, Any]:
        for screen in self._screens():
            if screen["id"] == screen_id:
                return screen
        raise _not_found("Screen")

    def block_of(self, screen_id: str, block_id: str) -> Mapping[str, Any]:
        blocks: list[Mapping[str, Any]] = self.screen_of(screen_id)["blocks"]
        for block in blocks:
            if block["id"] == block_id:
                return block
        raise _not_found("Block")

    # ── which work items ──

    def shown(self, source: Mapping[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        now = self.clock()
        return [
            (item.facts, item.outputs())
            for item in self.items
            if item.workflow == source["workflow"]
            and app_cards.in_source(item.facts, item.outputs(), source, now=now, zone=self.zone)
        ]

    def item(self, item_id: str) -> ExampleItem:
        for item in self.items:
            if item.id == item_id:
                return item
        raise _not_found("Item")

    # ── a card ──

    def _may(self, actor: HumanActor) -> bool:
        user = actor.user.strip().lower() if actor.user else None
        group = group_for(actor.group, ORG) if actor.group and actor.group.strip() else None
        return app_cards.may_answer(user, group, email=None, answers_for=self.answers_for, after_sla=False)

    def waiting(self, item: ExampleItem) -> tuple[str, dict[str, Any], dict[str, Mapping[str, Any]]] | None:
        """The request the item waits on, as the platform opens one: (its id, its payload, what this role
        may take); `None` when no person is asked, or not this one."""
        workflow = self.workflows[item.workflow]
        if item.facts["closed_at"] is not None:
            return None
        engine, state = WorkflowEngine(workflow), item.facts["state"]
        chosen = engine.select_transition(state, outputs=item.outputs())
        actor = engine.human_of(chosen) if chosen else None
        if chosen is None or actor is None or not self._may(actor):
            return None
        offered = [
            {
                "transition_id": t.key,
                "form": t.task.form if t.task else None,
                "attest": t.task.attest if t.task else None,
            }
            for t in engine.human_choices(state, chosen, item.outputs())
        ]
        payload = {"choices": offered} if len(offered) > 1 else dict(offered[0])
        allowed = app_cards.takeable(workflow, chosen.key, payload, may_other=self._may)
        return (item.request_id, payload, allowed) if allowed else None

    def draw(self, block: Mapping[str, Any], item: ExampleItem) -> dict[str, Any]:
        workflow = self.workflows[item.workflow]
        current = item.facts["state"]
        state = workflow.states.get(current)
        display, outcome = app_cards.state_read(current, state, closed=item.facts["closed_at"] is not None)
        asked = self.waiting(item) if block.get("choices") else None
        names = app_cards.outputs_named(block)
        photos = bool((block.get("card") or {}).get("photos"))
        values, documents, images, revisions = {}, {}, [], {}
        for one in sorted(item.artifacts, key=lambda a: a.name):
            listed = {
                "id": one.id,
                "name": app_cards.file_name(one.name, one.type),
                "media_type": one.media_type,
                "bytes": len(one.data),
            }
            if one.sent:
                if photos and app_cards.is_image(one.media_type):
                    images.append(listed)
                    revisions[one.name] = (one.version, one.digest)
            elif one.name in names:
                revisions[one.name] = (one.version, one.digest)
                if not one.stored:
                    values[one.name] = one.content
                documents[one.name] = listed
        choices = (
            app_cards.choices(
                block,
                item.facts,
                values,
                words=self.words,
                language=self.language,
                request_payload=asked[1],
                takeable=asked[2],
            )
            if asked
            else []
        )
        request_id = asked[0] if asked and choices else None
        card = app_cards.card(
            block,
            item.facts,
            values,
            words=self.words,
            state_display=self.words(display),
            outcome=outcome,
            documents=documents,
            photos=images,
            # An action waits for an approval only once something tried to leave: nothing does here.
            held=False,
            request_id=request_id,
            choices=choices,
        )
        card["seen"] = app_cards.seen(
            card, state=current, request_id=request_id, revisions=revisions, last_message=None
        )
        return card

    def read_card(self, screen_id: str, block_id: str, item_id: str) -> dict[str, Any]:
        block = self.block_of(screen_id, block_id)
        item = self.item(item_id)
        if "source" not in block or item.id not in {i["id"] for i, _ in self.shown(block["source"])}:
            raise _not_found("Item")
        return {**self.draw(block, item), "messages": []}

    # ── the blocks ──

    def read_block(
        self, screen_id: str, block: Mapping[str, Any], *, cursor: str | None = None
    ) -> dict[str, Any]:
        words, kind = self.words, str(block["type"])
        opened = {s["id"] for s in self._screens()}
        drawn = app_cards.block_head(block, words=words, opened=opened)
        if kind == "text":
            settings = self.example.get("settings") or {}
            drawn["text"] = app_cards.settings_text(words(block["text"]), settings, self.app.get("settings"))
        elif kind == "conversation":
            if document := self.assistants.get(block["assistant"]):
                drawn["assistant"] = app_cards.assistant_card(document, self.language)
            else:
                drawn["unavailable"] = "assistant_missing"
        elif kind == "start":
            metadata = self.workflows[block["start"]["workflow"]].metadata
            attachments = metadata.attachments.model_dump(mode="json") if metadata.attachments else None
            drawn["start"] = app_cards.start_form(block["start"], metadata.inputs, attachments, words=words)
        elif kind == "total":
            drawn["value"], drawn["partial"] = self._total(block)
        else:
            rows = app_cards.order(self.shown(block["source"]), app_cards.sort_of(block))
            if cursor and not cursor.isdigit():
                raise RefusedError(422, "invalid cursor")
            start = int(cursor or 0)
            end = start + app_cards.PAGE
            drawn["cards"] = [self.draw(block, self.item(row["id"])) for row, _ in rows[start:end]]
            drawn["next_cursor"] = str(end) if end < len(rows) else None
            drawn["all_at_once"] = bool(block.get("all_at_once"))
        return drawn

    def _total(self, block: Mapping[str, Any]) -> tuple[dict[str, Any], bool]:
        declared = block["value"]
        rows = sorted(self.shown(block["source"]), key=lambda row: str(row[0]["id"]))
        values = []
        for item, outputs in rows[: app_cards.SUM_VALUES + 1] if "sum" in declared else []:
            value = app_cards.value_of(item, outputs, declared["sum"])
            values.append(Decimal(str(value)) if app_cards.is_number(value) else value)
        return app_cards.total_value(declared, count=len(rows), values=values)

    def read_screen(self, screen_id: str) -> dict[str, Any]:
        screen = self.screen_of(screen_id)
        return {
            "id": screen["id"],
            "title": self.words(screen["title"]),
            "read_at": self.clock().isoformat(),
            "blocks": [self.read_block(screen_id, block) for block in screen["blocks"]],
        }

    def _waiting_on(self, screen: Mapping[str, Any]) -> int:
        waiting = []
        for block in screen["blocks"]:
            if block["type"] != "decisions":
                continue
            for item, _ in self.shown(block["source"]):
                asked = self.waiting(self.item(item["id"]))
                if asked and app_cards.waits(block, asked[2]):
                    waiting.append((block["id"], item["id"]))
        return app_cards.waiting_most(waiting)

    def me(self) -> dict[str, Any]:
        words, metadata = self.words, self.app["metadata"]
        screens = [
            app_cards.screen_entry(screen, words=words, waiting=self._waiting_on(screen))
            for screen in self._screens()
        ]
        needed = (self.app.get("needs") or {}).get("features") or []
        said: dict[str, Any] = {
            "org": ORG,
            "slug": self.slug,
            "name": words(metadata["display"]),
            "customer": self.example.get("customer") or "Example customer",
            "partner": self.example.get("partner") or "Your company",
            "look": {"colour": self.example["colour"]} if self.example.get("colour") else {},
            "language": self.language,
            "currency": metadata.get("currency", "EUR"),
            "time_zone": self.zone,
            "version": self.plugin_version,
            "role": self.role,
            "features": [name for name in ("transcription", "phone") if name in needed],
        }
        said["digest"] = app_cards.seen(said, state="", request_id=None, revisions={}, last_message=None)
        said["screens"] = screens
        return said

    def account(self) -> dict[str, Any]:
        return {
            "email": "person@example.com",
            "display_name": "Example person",
            "role": self.role,
            "sessions": [
                {
                    "id": "example-session",
                    "name": "This browser",
                    "current": True,
                    "client": "browser",
                    "opened_at": self.clock().isoformat(),
                }
            ],
            "partner": {"name": self.me()["partner"], "people": ["Example colleague"]},
        }

    def file(self, screen_id: str, block_id: str, item_id: str, file_id: str) -> Artifact:
        card = self.read_card(screen_id, block_id, item_id)
        if file_id in {f["id"] for f in (*card["documents"], *card["photos"])}:
            return next(a for a in self.item(item_id).artifacts if a.id == file_id)
        raise _not_found("File")

    # ── gestures, in memory ──

    def decide(self, item_id: str, body: Mapping[str, Any]) -> dict[str, Any]:
        """A decision moves the example item to the next state; nothing leaves."""
        screen_id, block_id = str(body.get("screen")), str(body.get("block"))
        card = self.read_card(screen_id, block_id, item_id)
        block, item = self.block_of(screen_id, block_id), self.item(item_id)
        choice = next((c for c in card["choices"] if c["id"] == body.get("choice")), None)
        if choice is None or body.get("request_id") != card["request_id"]:
            raise RefusedError(409, "Already decided", "already_decided")
        if body.get("seen") != card["seen"]:
            raise RefusedError(409, "Changed since it was shown", "changed_since", card=card)
        declared = next(c for c in block["choices"] if c["id"] == choice["id"])
        workflow = self.workflows[item.workflow]
        transition = next(t for t in workflow.transitions if t.key == declared["transition"])
        form = (transition.task.form if transition.task else None) or {}
        properties = form.get("properties") or {}
        values = {name: spec["default"] for name, spec in properties.items() if "default" in spec}
        values.update(body.get("values") or {})
        if form:
            _check(form, values)
        item.facts["fields"] = {**item.facts["fields"], **values}
        self._move(item, transition.to)
        return {"card": {**self.draw(block, item), "messages": []}}

    def _move(self, item: ExampleItem, state: str) -> None:
        now = self.clock()
        item.facts.update(state=state, updated_at=now)
        declared = self.workflows[item.workflow].states.get(state)
        item.facts["closed_at"] = now if declared is not None and declared.terminal else None
        item.request += 1

    def upload(self, name: str, media_type: str) -> dict[str, Any]:
        one = Artifact(f"example-upload-{len(self.uploads) + 1:04d}", name, "", media_type, PNG, sent=True)
        self.uploads[one.id] = one
        return {
            "id": one.id,
            "name": name,
            "media_type": media_type,
            "bytes": len(one.data),
            "expires_at": (self.clock() + timedelta(hours=1)).isoformat(),
        }

    def start(self, body: Mapping[str, Any]) -> dict[str, Any]:
        block = self.block_of(str(body.get("screen")), str(body.get("block")))
        if block["type"] != "start":
            raise _not_found("Block")
        declared = block["start"]
        workflow = self.workflows[declared["workflow"]]
        form = self.read_block(str(body.get("screen")), block)["start"]["form"]
        values = dict(body.get("values") or {})
        _check(form, values)
        now, number = self.clock(), len(self.items) + 1
        facts: dict[str, Any] = {
            "id": f"example-item-{number:04d}",
            "key": f"EX-{number}",
            "title": app_cards.phrase(declared.get("title", ""), {"fields": values}, {})
            or self.words(declared["label"]),
            "state": workflow.initial_state,
            "created_at": now,
            "updated_at": now,
            "closed_at": None,
            "fields": values,
        }
        sent = [self.uploads[u] for u in body.get("uploads") or [] if u in self.uploads]
        self.items.append(ExampleItem(facts["id"], declared["workflow"], facts, sent))
        done = self.words(declared["done"]) if "done" in declared else None
        return {"item": facts["id"], "done": done}

    def transcribe(self) -> dict[str, Any]:
        return {"text": _NOTE, "language": "en"}


def _check(form: Mapping[str, Any], values: Mapping[str, Any]) -> None:
    errors = [
        {"loc": ["values", *map(str, e.path)], "msg": e.message}
        for e in Draft202012Validator(form).iter_errors(values)
    ]
    errors += [
        {"loc": ["values", name], "msg": "not in the form"}
        for name in values
        if name not in (form.get("properties") or {})
    ]
    if errors:
        raise RefusedError(422, "the form is not filled in", "validation", errors=errors)


# -- loading ----------------------------------------------------------------------------------------------


def app_of(root: Path, name: str | None) -> tuple[Any, dict[str, Any]]:
    """The plugin at `root` and its app `name` (its only or first one), checked."""
    try:
        plugin = load_directory(root)
    except PluginError as refused:
        raise ProblemsError([located(root, said) for said in refused.problems]) from None
    if not plugin.apps:
        raise ProblemsError([Problem("plugin.yaml", 1, "the plugin ships no app (`contents.apps`)")])
    if name is not None and name not in plugin.apps:
        shipped = ", ".join(sorted(plugin.apps))
        raise ProblemsError([Problem("plugin.yaml", 1, f"no app `{name}`: the plugin ships {shipped}")])
    return plugin, plugin.apps[name or next(iter(plugin.apps))]


def _example(root: Path, ref: str, workflows: Mapping[str, Workflow]) -> dict[str, Any]:
    if not (root / ref).is_file():
        return {}
    try:
        document = app_files.read_app(root, ref)
    except app_files.AppFileError as refused:
        raise ProblemsError([located(root, said) for said in refused.problems]) from None
    found = [
        located(root, f"{ref}:{'/'.join(map(str, e.absolute_path))}: {e.message[:200]}")
        for e in Draft202012Validator(EXAMPLE_SCHEMA).iter_errors(document)
    ]
    if found:
        raise ProblemsError(found)
    for index, item in enumerate(document.get("items") or []):
        workflow = workflows.get(item["workflow"])
        if workflow is None:
            said = f"items/{index}/workflow: `{item['workflow']}` is not a workflow of the app's template"
        elif item["state"] not in workflow.states:
            said = f"items/{index}/state: `{item['state']}` is not a state of `{item['workflow']}`"
        else:
            continue
        found.append(located(root, f"{ref}:{said}"))
    if found:
        raise ProblemsError(found)
    return dict(document or {})


def _items(
    root: Path, ref: str, example: Mapping[str, Any], workflows: Mapping[str, Workflow], now: datetime
) -> list[ExampleItem]:
    items = []
    files = 0
    for number, declared in enumerate(example.get("items") or [], start=1):
        workflow = workflows[declared["workflow"]]
        created = now - timedelta(minutes=number)
        if "created_at" in declared:
            try:
                created = app_cards.aware(datetime.fromisoformat(declared["created_at"]))
            except ValueError:
                said = f"{ref}:items/{number - 1}/created_at: not an ISO 8601 date and time"
                raise ProblemsError([located(root, said)]) from None
        state = workflow.states[declared["state"]]
        facts: dict[str, Any] = {
            "id": f"example-item-{number:04d}",
            "key": f"EX-{number}",
            "title": declared.get("title") or f"{declared['workflow']} {number}",
            "state": declared["state"],
            "created_at": created,
            "updated_at": created,
            "closed_at": created if state.terminal else None,
            "fields": declared.get("fields") or {},
        }
        typed: dict[str, str] = {}
        for transition in workflow.transitions:
            typed.update({k: str(v) for k, v in (transition.output_types or {}).items()})
        made: list[tuple[str, str, str, bytes, Any, bool, bool]] = []
        for name, content in (declared.get("outputs") or {}).items():
            kind = typed.get(name) or ("markdown" if isinstance(content, str) else "json")
            media = ARTIFACT_TYPES[kind].media_type if kind in ARTIFACT_TYPES else "text/plain"
            made.append((name, kind, media, inline_bytes(content), content, False, False))
        for name, kind in (declared.get("files") or {}).items():
            media = ARTIFACT_TYPES[kind].media_type
            data = PDF if kind == "pdf" else b"Example file.\n"
            made.append((name, kind, media, data, None, True, False))
        for name in declared.get("photos") or []:
            media = _IMAGE_TYPES.get(Path(name).suffix.lower(), "image/jpeg")
            made.append((name, media.removeprefix("image/"), media, PNG, None, True, True))
        artifacts = []
        for name, kind, media, data, content, stored, sent in made:
            files += 1
            artifacts.append(
                Artifact(f"example-file-{files:04d}", name, kind, media, data, content, stored, sent)
            )
        items.append(ExampleItem(facts["id"], declared["workflow"], facts, artifacts))
    return items


def load(
    root: Path,
    *,
    app: str | None = None,
    role: str | None = None,
    language: str | None = None,
    clock: Callable[[], datetime] = partial(datetime.now, UTC),
) -> World:
    """The plugin and its example data, checked; `ProblemsError` says what is wrong, by file and line."""
    root = root.resolve()
    plugin, document = app_of(root, app)
    try:
        workflows = app_files.template_workflows(plugin, root, document["template"]) or {}
    except app_files.AppFileError as refused:
        raise ProblemsError([located(root, said) for said in refused.problems]) from None
    ref = example_ref(document["metadata"]["name"])
    roles = list(document["roles"])
    if role is not None and role not in roles:
        raise ProblemsError([Problem("plugin.yaml", 1, f"no role `{role}`: the app has {', '.join(roles)}")])
    example = _example(root, ref, workflows)
    spoken = language or str(document["metadata"].get("language") or "en")
    return World(
        root=root,
        app=document,
        plugin_version=str(plugin.version),
        workflows=workflows,
        assistants=plugin.assistants,
        role=role or roles[0],
        language=spoken if spoken in LANGUAGES else "en",
        example=example,
        items=_items(root, ref, example, workflows, clock()),
        clock=clock,
    )
