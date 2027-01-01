# SPDX-License-Identifier: Apache-2.0
"""What a template ships that opens work items by itself: `defaults.schedules` and `defaults.triggers`
(S112-74, ADR 0393). One reader for `tranibor plugin validate` and for the API, so that what is refused at
publication is refused at installation too.

Each entry is the project configuration's own (`ScheduleConfig`, `TriggerConfig`), with less: one template
serves many customers, so a trigger names the `connector` that feeds it. A trigger without one has a public
address and a token made for one project, and nothing of that can be shipped.

Also here: the keys a YAML file holds with nothing after them (`empty_keys`), which a person writes without
meaning to (`{ title: When, and why }` is two keys)."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import yaml
from pydantic import ValidationError
from tranibor_contracts import ScheduleConfig, TriggerConfig

from ..cron import parse as parse_cron

#: What a template says of a trigger's way in and may not: each is one project's own.
_ONE_PROJECT_S = ("auth", "responsible")


@dataclass(frozen=True, slots=True)
class Openings:
    schedules: tuple[ScheduleConfig, ...] = ()
    triggers: tuple[TriggerConfig, ...] = ()
    #: why it cannot be shipped, each a sentence that starts with where
    problems: tuple[str, ...] = ()


def read(defaults: Mapping[str, Any], workflows: Collection[str] | None = None) -> Openings:
    """The schedules and triggers of a template's `defaults`. `workflows`: the names the template ships,
    when the caller knows them; one an entry names and the template does not ship is a problem."""
    problems: list[str] = []
    schedules = _entries(defaults, "schedules", ScheduleConfig, problems)
    triggers = _entries(defaults, "triggers", TriggerConfig, problems)
    for where, schedule in schedules:
        if problem := _cron_problem(schedule.cron):
            problems.append(f"{where}: {problem}")
    entries: list[tuple[str, ScheduleConfig | TriggerConfig]] = [*schedules, *triggers]
    for where, entry in entries:
        if workflows is not None and entry.workflow is not None and entry.workflow not in workflows:
            problems.append(f"{where}: the workflow `{entry.workflow}` is not one the template ships")
    return Openings(
        tuple(s for _, s in schedules), tuple(t for _, t in triggers), tuple(dict.fromkeys(problems))
    )


def _entries[Entry: (ScheduleConfig, TriggerConfig)](
    defaults: Mapping[str, Any], section: str, model: type[Entry], problems: list[str]
) -> list[tuple[str, Entry]]:
    found: list[tuple[str, Entry]] = []
    names: set[str] = set()
    for index, raw in enumerate(defaults.get(section) or []):
        where = f"defaults/{section}/{index}"
        if section == "triggers" and isinstance(raw, Mapping):
            if not raw.get("connector"):
                problems.append(
                    f"{where}: name the `connector` that feeds it: without one it has a public address and "
                    "a secret made for one project, which a template cannot ship"
                )
                continue
            if said := [key for key in _ONE_PROJECT_S if key in raw]:
                problems.append(f"{where}: `{'`, `'.join(said)}` is one project's own, not a template's")
                continue
        try:
            entry = model.model_validate(raw)
        except ValidationError as invalid:
            problems.extend(f"{where}{_at(e['loc'])}: {e['msg']}" for e in invalid.errors())
            continue
        if entry.name in names:
            problems.append(f"{where}: two {section} are named `{entry.name}`")
        names.add(entry.name)
        found.append((where, entry))
    return found


def _at(loc: Sequence[int | str]) -> str:
    return "".join(f"/{part}" for part in loc)


def _cron_problem(expression: str) -> str | None:
    """Why the scheduler would not read this cron. It reads fewer forms than `tranibor_core.cron` does
    (`activities/schedules.py`, `cron_due`): a step follows `*` alone, names are those of the days, and
    Sunday is 0."""
    try:
        parse_cron(expression)
    except ValueError as error:
        return f"the cron does not parse: {error}"
    minute, hour, day, month, weekday = expression.split()
    parts = [part for field in (minute, hour, day, month, weekday) for part in field.split(",")]
    if any("/" in part and not part.startswith("*/") for part in parts):
        return f"the cron `{expression}` does not parse: a step is written `*/n`"
    if any(c.isalpha() for field in (minute, hour, day, month) for c in field):
        return f"the cron `{expression}` does not parse: only a day of the week is written by its name"
    if "7" in weekday.replace("*/7", "").replace("-", ",").split(","):
        return f"the cron `{expression}` does not parse: Sunday is `0` or `sun`"
    return None


def warnings(defaults: Mapping[str, Any]) -> list[str]:
    """What loads and may not do what its author meant."""
    return [
        f"the trigger `{raw.get('name')}` says no `when_open`: a mail that answers a work item still open "
        "is left out of it (`append` joins it, `ignore` says this is meant)"
        for raw in defaults.get("triggers") or []
        if isinstance(raw, Mapping) and "when_open" not in raw
    ]


def empty_keys(text: str) -> list[str]:
    """The keys of a YAML text that hold nothing at all, or that are `null`: `name (line n)`. A value
    written `null` or `~` was meant, and is not one. A text that does not parse says so elsewhere."""
    try:
        documents = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
    except (yaml.YAMLError, RecursionError):
        return []
    found: list[str] = []
    seen: set[int] = set()
    left: list[yaml.Node] = [d for d in documents if d is not None]
    while left:
        node = left.pop()
        if id(node) in seen:  # an alias: read once
            continue
        seen.add(id(node))
        if isinstance(node, yaml.SequenceNode):
            left.extend(node.value)
        elif isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                null_key = key.tag == "tag:yaml.org,2002:null"
                nothing = isinstance(value, yaml.ScalarNode) and value.tag.endswith(":null")
                if null_key or (nothing and value.value == ""):
                    name = str(key.value) if isinstance(key, yaml.ScalarNode) else "?"
                    found.append(f"`{name[:80] or 'null'}` (line {key.start_mark.line + 1})")
                left.extend((key, value))
    return sorted(found, key=lambda said: int(said.rsplit(" ", 1)[1].rstrip(")")))


__all__ = ["Openings", "empty_keys", "read", "warnings"]
