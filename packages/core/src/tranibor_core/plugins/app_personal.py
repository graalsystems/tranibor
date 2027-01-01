# SPDX-License-Identifier: Apache-2.0
"""The rules of an app a member installs for themselves (ADR 0401): pure, no database.

A need `as: person` is met with the account of the one person of the installation. A press of that person
releases a write only when everything that leaves was shown to them. The validator and the press apply the
same functions here, so that what `tranibor plugin validate` accepts is what the platform releases.

**What an argument of such a call may be**, read from the workflow as it is written:

- a constant: no template in it;
- the platform's own key (`action_key`, `work_item_key`), which the platform writes over;
- `{{ params.x }}` and nothing else, where the action's `params.x` is a constant or `{{ fields.y }}` and
  nothing else, and `y` is shown by the card or edited by its form;
- the same for a field nobody is shown, only for an argument the need lists in `unshown`.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Any, Final, Literal

from .app_cards import one_line

#: The arguments the platform writes itself (ADR 0052): whatever an action holds under them is replaced.
PLATFORM_ARGUMENTS: Final = frozenset({"action_key", "work_item_key"})
#: What the name of an argument the card does not show ends with: it is a reference, never words or an
#: address.
UNSHOWN_SUFFIX: Final = "_id"

_PARAM = re.compile(r"\{\{\s*params\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_FIELD = re.compile(r"\{\{\s*fields\.([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_BRACES = re.compile(r"\{([^{}]*)\}")
#: Marks that reorder the text around them: what is read is then not what leaves.
_BIDI = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")


#: The key of `Organization.settings`: `off` turns personal apps off; anything else reads as on.
SETTING: Final = "personal_apps"
OFF: Final = "off"


def personal_apps_of(settings: Mapping[str, Any] | None) -> Literal["on", "off"]:
    return "off" if (settings or {}).get(SETTING) == OFF else "on"


def personal_needs(app: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """The connectors an app uses with the person's own account, by the name the workflows call them."""
    needs = (app.get("needs") or {}).get("connectors") or []
    return {str(need["name"]): need for need in needs if need.get("as") == "person"}


def is_personal(app: Mapping[str, Any]) -> bool:
    return bool(personal_needs(app))


def agreement(app: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """What installing the app agrees to, by connector: whose account, the reads, the writes and, per write,
    the arguments the card does not show. A personal project reaches this and nothing else."""
    return {
        str(need["name"]): {
            "as": str(need.get("as") or "customer"),
            "reads": sorted(need.get("reads") or []),
            "operations": sorted(need.get("operations") or []),
            "unshown": {
                str(operation): sorted(names)
                for operation, names in sorted((need.get("unshown") or {}).items())
                if names
            },
        }
        for need in (app.get("needs") or {}).get("connectors") or []
    }


def described(agreed: Mapping[str, Any], app: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
    """An agreement as a person reads it: one entry per connector, with the app's own words when `app` is
    given."""
    needs = ((app or {}).get("needs") or {}).get("connectors") or []
    why = {str(need["name"]): need.get("why") for need in needs}
    return [{"connector": name, **held, "why": why.get(name)} for name, held in sorted(agreed.items())]


def beyond(agreed: Mapping[str, Any], app: Mapping[str, Any]) -> list[str]:
    """What `app` asks that `agreed` does not hold, one phrase each."""
    more: list[str] = []
    for name, asked in agreement(app).items():
        held = agreed.get(name)
        if held is None:
            more.append(f"the connector `{name}`")
            continue
        if asked["as"] != held.get("as"):
            more.append(f"`{name}` as `{asked['as']}`")
        for key in ("reads", "operations"):
            more += [f"`{name}/{op}`" for op in asked[key] if op not in held.get(key, ())]
        for operation, names in asked["unshown"].items():
            seen = (held.get("unshown") or {}).get(operation) or []
            more += [f"`{name}/{operation}` sends `{n}` unshown" for n in names if n not in seen]
    return more


def unshown_of(need: Mapping[str, Any], operation: str) -> frozenset[str]:
    return frozenset(str(name) for name in (need.get("unshown") or {}).get(operation) or [])


def card_references(card: Mapping[str, Any]) -> set[str]:
    """Every value a card shows, as `fields.x`, `item.x` or `outputs.x`."""
    found = {str(card[key]) for key in ("amount", "date", "text", "phone", "email") if card.get(key)}
    for key in ("title", "subtitle"):
        found.update(_BRACES.findall(card.get(key, "")))
    found.update(str(line["value"]) for line in card.get("lines") or [])
    found.update(f"outputs.{name}" for name in card.get("documents") or [])
    return found


def shown_fields(block: Mapping[str, Any], choice: Mapping[str, Any]) -> set[str]:
    """The fields of the work item a person reads or edits before they press `choice`."""
    refs = card_references(block.get("card") or {})
    found = {ref.removeprefix("fields.") for ref in refs if ref.startswith("fields.")}
    return found | {str(entry["field"]) for entry in choice.get("edit") or []}


def _templated(text: str) -> bool:
    return "{{" in text or "{%" in text


def _named(name: str) -> bool:
    """A name Jinja reads as a key: `fields.items` would be the dictionary's own method."""
    return not hasattr(dict, name)


def _fields_in(value: Any, found: list[str]) -> bool:
    """A value of `params`: constants and whole references to fields. False for anything else."""
    if isinstance(value, dict):
        return all(_fields_in(v, found) for v in value.values())
    if isinstance(value, list):
        return all(_fields_in(v, found) for v in value)
    if not isinstance(value, str) or not _templated(value):
        return True
    match = _FIELD.fullmatch(value)
    if match is None or not _named(match.group(1)):
        return False
    found.append(match.group(1))
    return True


def _sources(value: Any, params: Mapping[str, Any], found: list[str]) -> bool:
    """A value of a call's `arguments`: constants and whole references to `params`."""
    if isinstance(value, dict):
        return all(_sources(v, params, found) for v in value.values())
    if isinstance(value, list):
        return all(_sources(v, params, found) for v in value)
    if not isinstance(value, str) or not _templated(value):
        return True
    match = _PARAM.fullmatch(value)
    if match is None or not _named(match.group(1)) or match.group(1) not in params:
        return False
    return _fields_in(params[match.group(1)], found)


def _single_field(value: Any, params: Mapping[str, Any]) -> str | None:
    """The one field `value` is, through `params`, and nothing else; None for anything else."""
    param = _PARAM.fullmatch(value) if isinstance(value, str) else None
    source = params.get(param.group(1)) if param is not None and _named(param.group(1)) else None
    field = _FIELD.fullmatch(source) if isinstance(source, str) else None
    return field.group(1) if field is not None and _named(field.group(1)) else None


def read_call(
    effect: Mapping[str, Any],
    params: Mapping[str, Any],
    *,
    unshown: Collection[str],
    platform: Collection[str],
) -> tuple[set[str], set[str], list[str]]:
    """What one `connector.call` of a person's need reads of the work item: the fields that must be shown,
    the fields that leave unshown, and why it can never be released by a press. `effect`: as the workflow
    writes it."""
    shown: set[str] = set()
    hidden: set[str] = set()
    problems: list[str] = []
    if effect.get("compensate") is not None:
        problems.append("it has a `compensate`, a call nobody is shown")
    if effect.get("files"):
        problems.append("it carries a file")
    arguments = (effect.get("with") or {}).get("arguments") or {}
    if not isinstance(arguments, Mapping):
        return shown, hidden, [*problems, "its `arguments` are not written one by one"]
    for name, value in arguments.items():
        if name in platform:
            continue
        if name in unshown:
            field = _single_field(value, params)
            if field is None:
                problems.append(
                    f"`{name}` is not one field of the work item: write `{{{{ params.x }}}}`, and "
                    "`x: '{{ fields.y }}'` in the action's `params`"
                )
            else:
                hidden.add(field)
            continue
        read: list[str] = []
        if not _sources(value, params, read):
            problems.append(
                f"`{name}` is not a constant or a whole field of the work item: nothing is mixed, "
                "filtered or computed"
            )
        shown.update(read)
    return shown, hidden, problems


def faithful(value: Any, field: str, block: Mapping[str, Any], choice: Mapping[str, Any]) -> bool:
    """Whether what the card showed of `field` is what `value` sends."""
    if value is None or not isinstance(value, str | int | float | bool):
        return False  # a list or an object is on no card
    if not isinstance(value, str):
        return True
    if _BIDI.search(value):
        return False
    card = block.get("card") or {}
    whole = {str(card.get(key)) for key in ("date", "text", "phone", "email", "amount")}
    whole |= {str(line["value"]) for line in card.get("lines") or []}
    whole |= {f"fields.{entry['field']}" for entry in choice.get("edit") or []}
    # A title is drawn on one line: a value that says more than that line shows is not shown.
    return f"fields.{field}" in whole or value == one_line(value)
