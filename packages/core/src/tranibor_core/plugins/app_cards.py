# SPDX-License-Identifier: Apache-2.0
"""What a block of an app shows of a work item (ADR 0391): every rule that needs no database.

The API brings the rows and the rights, `tranibor app preview` (S112-42) brings made-up ones: both draw with
this module, so that the preview shows what the app will. Everything takes plain dictionaries. A work item is
`{"id", "key", "title", "state", "created_at", "updated_at", "closed_at", "fields"}` (the three instants are
`datetime`s, or `None`), its outputs a map from a name to the value the output holds. No value is made into
HTML or into a link here: the app's words are a partner's, a work item's are a stranger's.

`where` and the order of `source.sort` are written a second time in SQL (`services/apps/queries.py`) for the
size; a test compares both on the same rows. Change one, change the other.
"""

from __future__ import annotations

import hashlib
import json
import re
from calendar import month_name
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from decimal import Decimal
from typing import Any, Final
from zoneinfo import ZoneInfo

from tranibor_contracts import ARTIFACT_TYPES, HumanActor, Workflow

Item = Mapping[str, Any]
Outputs = Mapping[str, Any]
Words = Callable[[str], str]

#: Cards of one page of a block.
PAGE: Final = 20
#: Characters of an output a card or a form holds, at most.
OUTPUT_CHARS: Final = 20_000
#: Characters of a value the order looks at, and a cursor carries.
SORT_CHARS: Final = 200
#: Values a sum reads, at most.
SUM_VALUES: Final = 2_000
#: A badge of waiting cards counts no further.
WAITING_MOST: Final = 99
#: A value is a day when it begins like one: the day as the text writes it, never converted.
DAY: Final = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
#: The order without `source.sort`.
NEWEST_FIRST: Final[Mapping[str, Any]] = {"by": "item.created_at", "descending": True}
#: What a work item closed outside a terminal state reads as (ADR 0308 §6).
STOPPED_DISPLAY: Final = "Stopped"
#: Keys of a setting's schema that keep its value off every screen.
_NEVER_DRAWN: Final = ("writeOnly", "x-secret", "x-private")

_DAY = re.compile(rf"({DAY})(?:[T ].*)?", re.DOTALL)
_REFERENCE = re.compile(
    r"\{(fields\.[A-Za-z_][A-Za-z0-9_]{0,62}|outputs\.[a-z0-9][a-z0-9_-]{0,62}"
    r"|item\.(?:key|title|state|created_at|updated_at|closed_at))\}"
)
_SETTING = re.compile(r"\{settings\.([^{}]*)\}")
#: Marks that reorder the text around them.
_BIDI = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_SEPARATORS = " \t-\u2013\u2014\u00b7\u2022,;:|/"
_IMAGES: Final = ("image/png", "image/jpeg", "image/gif", "image/webp")


# -- words ------------------------------------------------------------------------------------------------


def translator(texts: Mapping[str, Mapping[str, str]] | None, language: str) -> Words:
    """The app's own words in `language`; a text with no entry is shown as written (ADR 0032's rule)."""
    found = (texts or {}).get(language) or {}
    return lambda text: found.get(text, text)


def one_line(text: str) -> str:
    """A title: no mark that reorders what stands around it, no line break."""
    return " ".join(_BIDI.sub("", text).split())


# -- values -----------------------------------------------------------------------------------------------


def value_of(item: Item, outputs: Outputs, ref: str) -> Any:
    """`fields.x`, `item.x` or `outputs.x`; `None` when there is none."""
    head, _, name = ref.partition(".")
    if head == "fields":
        return (item.get("fields") or {}).get(name)
    if head == "outputs":
        value = outputs.get(name)
        return value[:OUTPUT_CHARS] if isinstance(value, str) else value
    return item.get(name)


def is_set(value: Any) -> bool:
    return value is not None and value not in ("", [], {})


def is_number(value: Any) -> bool:
    return isinstance(value, int | float | Decimal) and not isinstance(value, bool)


def aware(moment: datetime) -> datetime:
    """SQLite gives back an instant without its zone: every instant of the platform is in UTC."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def written(value: Any) -> str | None:
    """A value as words; `None` for none, and for a list or an object, which no card shows."""
    if not is_set(value) or isinstance(value, list | dict):
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, datetime):
        return aware(value).isoformat()
    return str(value)


def phrase(template: str, item: Item, outputs: Outputs) -> str:
    """`template` with its `{fields.x}` replaced. No other syntax. A missing value gives nothing, and the
    separators it leaves at an end are trimmed."""
    missing = False

    def put(match: re.Match[str]) -> str:
        nonlocal missing
        found = written(value_of(item, outputs, match.group(1)))
        missing = missing or found is None
        return found or ""

    said = _REFERENCE.sub(put, template)
    return one_line(said.strip(_SEPARATORS) if missing else said)


def day_said(value: str, language: str) -> str:
    """A day as a person writes it in a message; as it is held in a language this module does not know."""
    day = date.fromisoformat(value)
    if language == "en":
        return f"{day.day} {month_name[day.month]} {day.year}"
    return day.strftime("%d/%m/%Y") if language == "fr" else value


def letter(template: str, item: Item, outputs: Outputs, language: str) -> str:
    """The words a person starts from: `template`, its lines kept, its `{fields.x}` replaced, a day written
    out. A value stays on one line; a missing one gives nothing, and the person reads the gap."""

    def put(match: re.Match[str]) -> str:
        found = written(value_of(item, outputs, match.group(1))) or ""
        try:
            return day_said(found, language) if re.fullmatch(DAY, found) else one_line(found)
        except ValueError:  # shaped like a day, and none
            return found

    return _REFERENCE.sub(put, template)


def settings_text(template: str, settings: Mapping[str, Any], schema: Mapping[str, Any] | None) -> str:
    """The text of a `text` block, `{settings.x}` replaced. A setting the schema does not declare, or marks
    as secret or private, gives nothing."""
    properties = (schema or {}).get("properties") or {}

    def put(match: re.Match[str]) -> str:
        declared = properties.get(match.group(1))
        if not isinstance(declared, Mapping) or declared.get("format") == "password":
            return ""
        if any(declared.get(key) for key in _NEVER_DRAWN):
            return ""
        value = written(settings.get(match.group(1), declared.get("default")))
        # A customer's value must not write Markdown into the partner's text.
        return re.sub(r"([\\`*_\[\]<>#|~!])", r"\\\1", one_line(value)) if value else ""

    return _SETTING.sub(put, template)


# -- which work items -------------------------------------------------------------------------------------


def zone_of(name: str | None) -> tzinfo:
    try:
        return ZoneInfo(name or "UTC")
    except Exception:  # an unknown or malformed name: the schedule's own rule refuses it where it is saved
        return UTC


def today_in(zone: str | None, now: datetime) -> date:
    return aware(now).astimezone(zone_of(zone)).date()


def day_bounds(zone: str | None, today: date) -> tuple[datetime, datetime]:
    """The instants, in UTC, the customer's day `today` begins and ends at."""
    tz = zone_of(zone)
    start, end = (datetime.combine(day, time(), tz) for day in (today, today + timedelta(days=1)))
    return start.astimezone(UTC), end.astimezone(UTC)


def _meets(value: Any, condition: Mapping[str, Any], today: date, zone: str | None) -> bool:
    test = condition["is"]
    if test in ("set", "unset"):
        return is_set(value) is (test == "set")
    if test == "equals":
        wanted = condition.get("value")
        if isinstance(wanted, bool):
            return isinstance(value, bool) and value is wanted
        if isinstance(wanted, str):
            return isinstance(value, str) and bool(value == wanted)
        return is_number(value) and Decimal(str(value)) == Decimal(str(wanted))
    if isinstance(value, datetime):
        start, end = day_bounds(zone, today)
        moment = aware(value)
        if test == "past":
            return moment < start
        return moment >= end if test == "coming" else start <= moment < end
    found = _DAY.fullmatch(value) if isinstance(value, str) else None
    if found is None:
        return False
    day, now = found.group(1), today.isoformat()
    return day < now if test == "past" else day > now if test == "coming" else day == now


def meets(
    item: Item,
    outputs: Outputs,
    conditions: Iterable[Mapping[str, Any]],
    *,
    today: date,
    zone: str | None,
) -> bool:
    """Every condition of `source.where`."""
    return all(_meets(value_of(item, outputs, c["field"]), c, today, zone) for c in conditions)


def in_source(
    item: Item, outputs: Outputs, source: Mapping[str, Any], *, now: datetime, zone: str | None
) -> bool:
    """Whether `source` shows this work item of its workflow: the states, `open`, `since_days`, `where`."""
    if (states := source.get("states")) and item.get("state") not in states:
        return False
    if (opened := source.get("open")) is not None and (item.get("closed_at") is None) is not opened:
        return False
    if (days := source.get("since_days")) and aware(item["created_at"]) < aware(now) - timedelta(
        days=int(days)
    ):
        return False
    return meets(item, outputs, source.get("where") or [], today=today_in(zone, now), zone=zone)


def sort_of(block: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """What orders a block's cards: `source.sort`; an agenda without one is ordered by its `date`."""
    declared: Mapping[str, Any] | None = block["source"].get("sort")
    if declared is None and block["type"] == "agenda":
        return {"by": block["date"]}
    return declared


def sort_key(value: Any) -> tuple[int, Decimal, str]:
    """(numbers then texts then nothing, the number, the text): what `source.sort` orders by."""
    if isinstance(value, datetime):
        return 0, Decimal(0), aware(value).astimezone(UTC).isoformat(timespec="microseconds")
    if is_number(value):
        return 0, Decimal(str(value)), ""
    if isinstance(value, bool):
        return 1, Decimal(0), "true" if value else "false"
    if isinstance(value, str) and value:
        return 1, Decimal(0), value[:SORT_CHARS]
    return 2, Decimal(0), ""


def order(rows: Sequence[tuple[Item, Outputs]], sort: Mapping[str, Any] | None) -> list[tuple[Item, Outputs]]:
    """The cards' order: the reference, then the id. A work item without the value comes last either way."""
    by = sort or NEWEST_FIRST
    descending = bool(by.get("descending"))
    keyed = [(sort_key(value_of(item, outputs, by["by"])), item, outputs) for item, outputs in rows]
    keyed.sort(key=lambda row: (row[0][1], row[0][2], str(row[1]["id"])), reverse=descending)
    keyed.sort(key=lambda row: row[0][0])
    return [(item, outputs) for _, item, outputs in keyed]


# -- a total ----------------------------------------------------------------------------------------------


def total(values: Sequence[Any]) -> tuple[int | float, bool]:
    """The sum of the numbers among the first `SUM_VALUES`, and whether something was left out: more values
    than that, or one that is not a number. A work item without the value leaves nothing out."""
    partial = len(values) > SUM_VALUES
    found = Decimal(0)
    for value in values[:SUM_VALUES]:
        if is_number(value):
            found += Decimal(str(value))
        elif is_set(value):
            partial = True
    return (int(found) if found == found.to_integral_value() else float(found)), partial


def total_value(
    declared: Mapping[str, Any], *, count: int | None = None, values: Sequence[Any] | None = None
) -> tuple[dict[str, Any], bool]:
    """What a `total` block shows, from its `value`: `count` when it counts, else the sum of `values`;
    nothing when it asks for neither. The second result says something was left out."""
    shown = declared.get("format", "number")
    if declared["count"]:
        return {"value": count, "format": shown}, False
    if "sum" not in declared:
        return {"value": None, "format": shown}, False
    value, partial = total(values or ())
    return {"value": value, "format": shown}, partial


# -- a card -----------------------------------------------------------------------------------------------


def status(choices: Sequence[Mapping[str, Any]], outcome: str | None) -> str:
    """`waiting` with something to decide; `done` or `stopped` once ended (`outcome`: the state's, or
    `cancelled` for a work item closed outside a final state); else `working`."""
    if choices:
        return "waiting"
    if outcome is None:
        return "working"
    return "done" if outcome == "success" else "stopped"


def state_read(current: str, state: Any, *, closed: bool, imported: bool = False) -> tuple[str, str | None]:
    """How a work item's state reads: its display, and its outcome when it ended (`success`, `declined`,
    `cancelled`). `state` is what its workflow declares for `current`, or `None`. A work item closed outside a
    terminal state was stopped (ADR 0308 §6): it reads `Stopped`, `cancelled`, not as the step it waited in.
    A demonstration import (ADR 0216) reads as it was written."""
    if state is not None and state.terminal:
        return state.display, str(state.outcome)
    if closed and not imported:
        return STOPPED_DISPLAY, "cancelled"
    return (state.display if state else current), None


def file_name(name: str, artifact_type: str | None) -> str:
    """The file name a revision is downloaded and mounted under: its name, with its type's extension."""
    declared = ARTIFACT_TYPES.get(artifact_type or "")
    extension = declared.extension if declared else ""
    if not extension or name.lower().endswith(f".{extension}"):
        return name
    return f"{name}.{extension}"


def _shown(item: Item, outputs: Outputs, ref: str | None, state_display: str) -> Any:
    """A value as a card holds it: the state by its name, a number as a number, else words."""
    if ref is None:
        return None
    if ref == "item.state":
        return state_display
    value = value_of(item, outputs, ref)
    return value if is_number(value) else written(value)


def file_of(row: Mapping[str, Any]) -> dict[str, Any]:
    return {key: row[key] for key in ("id", "name", "media_type", "bytes")}


def is_image(media_type: str) -> bool:
    return media_type in _IMAGES


def card(  # noqa: PLR0913 - what was read of one work item, each thing by its name
    block: Mapping[str, Any],
    item: Item,
    outputs: Outputs,
    *,
    words: Words,
    state_display: str,
    outcome: str | None,
    documents: Mapping[str, Mapping[str, Any]],
    photos: Sequence[Mapping[str, Any]],
    held: bool,
    request_id: str | None,
    choices: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """What `block` shows of one work item, without `seen`. `documents` are the files by output name,
    `photos` the images handed with the work item. A key with no value is left out."""
    declared = block["card"]
    found: dict[str, Any] = {
        "item": str(item["id"]),
        "title": phrase(declared["title"], item, outputs) or str(item.get("key") or ""),
        "status": status(choices, outcome),
        "held": held,
    }
    if "subtitle" in declared and (subtitle := phrase(declared["subtitle"], item, outputs)):
        found["subtitle"] = subtitle
    amount = _shown(item, outputs, declared.get("amount"), state_display)
    if amount is not None:
        found["amount"] = {"value": amount, "format": "money"}
    # An agenda places its cards by its own `date`, which is the one the card then carries.
    placed = block.get("date") if block.get("type") == "agenda" else declared.get("date")
    for key, ref in (
        ("date", placed),
        ("text", declared.get("text")),
        ("phone", declared.get("phone")),
        ("email", declared.get("email")),
    ):
        value = _shown(item, outputs, ref, state_display)
        if value is not None:
            found[key] = str(value)
    for badge in declared.get("badges") or []:
        if badge["state"] == item.get("state"):
            found["badge"] = {"label": words(badge["label"]), "tone": badge.get("tone", "neutral")}
            break
    lines = []
    for line in declared.get("lines") or []:
        value = _shown(item, outputs, line["value"], state_display)
        if value is not None:
            shown = {"value": value, "format": line.get("format", "text")}
            lines.append({"label": words(line["label"]), "value": shown})
    found["lines"] = lines
    found["documents"] = [
        file_of(documents[name]) for name in declared.get("documents") or [] if name in documents
    ]
    found["photos"] = [file_of(p) for p in photos] if declared.get("photos") else []
    found["request_id"] = request_id if choices else None
    found["choices"] = [dict(c) for c in choices]
    return found


def outputs_named(block: Mapping[str, Any]) -> set[str]:
    """The outputs a block reads: to choose its work items, to order them, to draw and fill their cards."""
    declared = block.get("card") or {}
    source = block.get("source") or {}
    refs: list[Any] = [declared.get(k) for k in ("amount", "date", "text", "phone", "email")]
    refs += [line.get("value") for line in declared.get("lines") or []]
    refs += [block.get("date"), (block.get("value") or {}).get("sum"), (source.get("sort") or {}).get("by")]
    refs += [condition.get("field") for condition in source.get("where") or []]
    refs += [e.get("from") for choice in block.get("choices") or [] for e in choice.get("edit") or []]
    written_first = [
        e.get("write") for choice in block.get("choices") or [] for e in choice.get("edit") or []
    ]
    for template in (declared.get("title"), declared.get("subtitle"), *written_first):
        refs += _REFERENCE.findall(template or "")
    names = {ref.partition(".")[2] for ref in refs if isinstance(ref, str) and ref.startswith("outputs.")}
    return names | set(declared.get("documents") or [])


def seen(
    drawn: Mapping[str, Any],
    *,
    state: str,
    request_id: str | None,
    revisions: Mapping[str, tuple[int, str]],
    last_message: str | None,
) -> str:
    """What a card showed, as a digest: a decision sends it back, and it changes with anything the person
    could have read, pressed or sent. `revisions`: each output's version and digest."""
    shown = {key: value for key, value in drawn.items() if key not in ("seen", "messages")}
    canonical = json.dumps(
        {
            "card": shown,
            "state": state,
            "request": request_id,
            "outputs": {name: list(found) for name, found in revisions.items()},
            "message": last_message,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8", "replace")).hexdigest()


# -- the choices ------------------------------------------------------------------------------------------


def offered(transition_id: str | None, payload: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """The transitions a waiting request offers, each with what it asks: `payload.choices[]` when it has
    them (ADR 0320), else its own transition with the request's payload."""
    listed = [c for c in payload.get("choices") or [] if isinstance(c, Mapping)]
    if listed:
        return {str(c.get("transition_id")): c for c in listed}
    return {transition_id: payload} if transition_id else {}


def actor_of_step(workflow: Workflow, transition_id: str | None) -> HumanActor | None:
    """The human actor of the transition a request belongs to, or `None`."""
    if not transition_id:
        return None
    for transition in workflow.transitions:
        if transition.key == transition_id:
            actor = workflow.actor_of(transition)
            return actor if isinstance(actor, HumanActor) else None
    return None


def may_answer(
    user: str | None,
    group: str | None,
    *,
    email: str | None,
    answers_for: Collection[str],
    after_sla: bool,
) -> bool:
    """Whether a person of an app may answer a step addressed to `user` and `group`: it names them, or its
    group is one their role answers for. A step that asks a person first opens to its group after the SLA
    (ADR 0153). `group` and `answers_for` are both resolved for the project."""
    if user and (email or "").strip().lower() == user:
        return True
    return group is not None and (user is None or after_sla) and group in answers_for


def takeable(
    workflow: Workflow,
    transition_id: str | None,
    payload: Mapping[str, Any],
    *,
    may_other: Callable[[HumanActor], bool] | None,
) -> dict[str, Mapping[str, Any]]:
    """Of the transitions a waiting request offers, those this person may take. The caller has checked the
    request itself; `may_other` checks the group of each OTHER transition, `None` when the request was
    reassigned."""
    found = {}
    for offered_id, asks in offered(transition_id, payload).items():
        actor = actor_of_step(workflow, offered_id)
        if actor is None:
            continue
        if offered_id != transition_id and may_other is not None and not may_other(actor):
            continue
        found[offered_id] = asks
    return found


def waits(block: Mapping[str, Any], allowed: Collection[str]) -> bool:
    """Whether a card of this `decisions` block waits for the person who may take `allowed`."""
    return bool({choice["transition"] for choice in block["choices"]} & set(allowed))


def choices(
    block: Mapping[str, Any],
    item: Item,
    outputs: Outputs,
    *,
    words: Words,
    language: str,
    request_payload: Mapping[str, Any],
    takeable: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """The choices `block` declares among `takeable`, the transitions the request offers that this person may
    take, in the order of the manifest. The form is the task's, limited to `edit`; a value comes from the
    request's defaults, then the work item's field, then `from` or `write`."""
    found = []
    for declared in block.get("choices") or []:
        asked = takeable.get(declared["transition"])
        if asked is None:
            continue
        choice: dict[str, Any] = {
            "id": declared["id"],
            "label": words(declared["label"]),
            "tone": declared.get("tone", "quiet"),
            "needs_reason": False,
        }
        for key in ("confirm", "done"):
            if key in declared:
                choice[key] = words(declared[key])
        if asked.get("attest"):
            choice["attest"] = str(asked["attest"])
        if filled := _form(declared, asked, item, outputs, words, language, request_payload):
            choice["form"], choice["values"] = filled
        found.append(choice)
    return found


def _form(
    declared: Mapping[str, Any],
    asked: Mapping[str, Any],
    item: Item,
    outputs: Outputs,
    words: Words,
    language: str,
    request_payload: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    form = asked.get("form")
    properties = form.get("properties") if isinstance(form, Mapping) else None
    if not isinstance(form, Mapping) or not isinstance(properties, Mapping):
        return None
    edit = [e for e in declared.get("edit") or [] if e["field"] in properties]
    if not edit:
        return None
    names = [e["field"] for e in edit]
    defaults = request_payload.get("defaults") or {}
    values = {}
    for entry in edit:
        name = entry["field"]
        value = defaults.get(name)
        if not is_set(value):
            value = (item.get("fields") or {}).get(name)
        if not is_set(value) and "from" in entry:
            value = value_of(item, outputs, entry["from"])
        if not is_set(value) and "write" in entry:
            value = letter(words(entry["write"]), item, outputs, language)
        if is_set(value):
            values[name] = written(value) if isinstance(value, datetime) else value
    limited = {
        "type": "object",
        "properties": {name: _titled(properties[name], words) for name in names},
        "required": [name for name in form.get("required") or [] if name in names],
        "x-order": names,
    }
    return limited, values


def _titled(declared: Any, words: Words) -> Any:
    if isinstance(declared, Mapping) and isinstance(declared.get("title"), str):
        return {**declared, "title": words(declared["title"])}
    return declared


# -- the other blocks -------------------------------------------------------------------------------------


def start_form(
    start: Mapping[str, Any],
    inputs: Mapping[str, Any] | None,
    attachments: Mapping[str, Any] | None,
    *,
    words: Words,
) -> dict[str, Any]:
    """The form of a `start` block: the workflow's inputs (`metadata.inputs`) limited to `fields` and the
    dictated one, in that order, with their defaults; photos only when the workflow takes them
    (`metadata.attachments`)."""
    schema = inputs or {}
    properties = schema.get("properties") or {}
    wanted = list(start.get("fields") or schema.get("x-order") or properties)
    if start.get("dictate") and start["dictate"] not in wanted:
        wanted.append(start["dictate"])
    names = [name for name in wanted if name in properties]
    photos = 0
    accepted = (attachments or {}).get("accept") or []
    if {"jpeg", "png"} & set(accepted):
        photos = min(int(start.get("photos") or 0), int((attachments or {}).get("max") or 10))
    found: dict[str, Any] = {
        "label": words(start["label"]),
        "form": {
            "type": "object",
            "properties": {name: _titled(properties[name], words) for name in names},
            "required": [name for name in schema.get("required") or [] if name in names],
            "x-order": names,
        },
        "photos": photos,
    }
    if start.get("dictate") in names:
        found["dictate"] = start["dictate"]
    if "done" in start:
        found["done"] = words(start["done"])
    return found


def block_head(block: Mapping[str, Any], *, words: Words, opened: Collection[str]) -> dict[str, Any]:
    """What every block says of itself; `opened` are the screens the person's role opens."""
    drawn: dict[str, Any] = {"id": block["id"], "type": str(block["type"])}
    for key in ("title", "help", "empty"):
        if key in block:
            drawn[key] = words(block[key])
    if block.get("opens") in opened:
        drawn["opens"] = block["opens"]
    return drawn


def assistant_card(document: Mapping[str, Any], language: str) -> dict[str, Any]:
    """The name and first words of an assistant of the app's plugin, in `language`."""
    metadata = document["metadata"]
    said = (metadata.get("i18n") or {}).get(language) or {}
    return {
        "name": said.get("display_name") or metadata["display_name"],
        "welcome": said.get("description") or metadata.get("description"),
    }


def screen_entry(screen: Mapping[str, Any], *, words: Words, waiting: int) -> dict[str, Any]:
    """One screen as the app's frame lists it."""
    return {
        "id": screen["id"],
        "title": words(screen["title"]),
        "icon": screen.get("icon"),
        "tab": screen.get("tab", True),
        "page": "page" in screen,
        "waiting": waiting,
    }


def screens_of(app: Mapping[str, Any], role: str) -> list[Mapping[str, Any]]:
    """The screens `role` opens, in the order of the tabs."""
    return [screen for screen in app["screens"] if role in (screen.get("roles") or [role])]


def waiting_most(cards: Collection[Any]) -> int:
    return min(len(cards), WAITING_MOST)
