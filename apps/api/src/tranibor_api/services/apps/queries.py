# SPDX-License-Identifier: Apache-2.0
"""Which work items a block of an app shows (ADR 0391, S112-25).

What is asked comes from the installed manifest and the installation, never from the request: its project,
its workflow, the states, `open`, `since_days`, `where`, the order. `where` and the order are the rules of
`tranibor_core.plugins.app_cards` written in SQL, so that a page reads its own rows only; a test compares
both.

Every query here names the installation's project itself: PostgreSQL's wall holds it too (ADR 0392), SQLite
has no wall. A trial is never shown, nor a work item marked by restricted knowledge (ADR 0114).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Float,
    Numeric,
    String,
    Text,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    literal_column,
    or_,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.domain import TRIAL_STATE
from tranibor_core.plugins import app_cards

from ...config import get_settings
from ...db.models import ArtifactRecord, WorkflowDef, WorkItem
from ...errors import unprocessable
from ...security import read_session, sign_session
from ..artifacts import SENT_BY_A2A, SENT_BY_PERSON

_CURSOR = "app-cursor"
_CURSOR_SECONDS = 24 * 3600
_INVALID = "invalid cursor: pass back the next_cursor of the previous page of this block"
#: What an item's reference reads, beside the instants.
_WORDS = {"key": WorkItem.tracker_key, "title": WorkItem.title, "state": WorkItem.state}
_INSTANTS = {
    "created_at": WorkItem.created_at,
    "updated_at": WorkItem.updated_at,
    "closed_at": WorkItem.closed_at,
}


@dataclass(frozen=True, slots=True)
class Workflows:
    """The names of a project's workflows: which definitions bear one, and which is the default."""

    project_id: str
    #: name → the ids of its versions
    ids: Mapping[str, tuple[str, ...]]
    #: name → the id of its active version
    active: Mapping[str, str]
    default: str | None


async def workflows_of(session: AsyncSession, project_id: str, default_name: str | None) -> Workflows:
    rows = (
        await session.execute(
            select(WorkflowDef.id, WorkflowDef.name, WorkflowDef.version, WorkflowDef.is_active)
            .where(WorkflowDef.project_id == project_id)
            .order_by(WorkflowDef.version, WorkflowDef.id)
        )
    ).all()
    ids: dict[str, list[str]] = {}
    active: dict[str, str] = {}
    newest: tuple[int, str] | None = None
    for row_id, name, version, is_active in rows:
        ids.setdefault(name, []).append(row_id)
        if is_active:
            active[name] = row_id
            if newest is None or version >= newest[0]:
                newest = version, name
    # A project without a named default: its highest active version (`definitions.default_workflow`).
    default = default_name or (newest[1] if newest else None)
    return Workflows(project_id, {n: tuple(found) for n, found in ids.items()}, active, default)


@dataclass(frozen=True, slots=True)
class Scope:
    """What every query of one block of one installation needs."""

    workflows: Workflows
    zone: str
    now: datetime


@dataclass(frozen=True, slots=True)
class _Value:
    """A reference as SQL: its JSON kind (`string`, `number`, `boolean`, `null`, …) and its text."""

    kind: ColumnElement[Any]
    text: ColumnElement[Any]


def _sqlite() -> bool:
    return get_settings().is_sqlite


def _binary(expression: ColumnElement[Any]) -> ColumnElement[Any]:
    """Compared code point by code point, as Python does: PostgreSQL's own collation is another order."""
    return expression if _sqlite() else expression.collate("C")


def _sqlite_value(column: Any, path: str) -> _Value:
    raw = func.json_type(column, path)
    kind = case(
        (raw == "text", "string"),
        (raw.in_(("integer", "real")), "number"),
        (raw.in_(("true", "false")), "boolean"),
        else_=raw,
    )
    said = case(
        (raw.in_(("true", "false")), raw), else_=cast(func.json_extract(column, path), Text)
    )  # `json_extract` gives 1 for true
    return _Value(func.coalesce(kind, "null"), func.coalesce(said, ""))


def _latest(name: str, expression: Any) -> Any:
    """`expression` of the latest revision of the output `name` of the outer work item: what a step wrote,
    never a file somebody sent under the same name."""
    sent = [ArtifactRecord.run_id.startswith(by, autoescape=True) for by in (SENT_BY_PERSON, SENT_BY_A2A)]
    return (
        select(expression)
        .where(ArtifactRecord.work_item_id == WorkItem.id, ArtifactRecord.name == name, ~or_(*sent))
        .order_by(ArtifactRecord.version.desc())
        .limit(1)
        .correlate(WorkItem)
        .scalar_subquery()
    )


def _value(ref: str) -> _Value:
    head, _, name = ref.partition(".")
    if head == "item":
        return _Value(literal_column("'string'"), _WORDS[name].expression)
    if head == "fields":
        if _sqlite():
            return _sqlite_value(WorkItem.fields, f'$."{name}"')
        return _Value(
            func.coalesce(func.jsonb_typeof(func.jsonb_extract_path(WorkItem.fields, name)), "null"),
            func.coalesce(func.jsonb_extract_path_text(WorkItem.fields, name), ""),
        )
    content = ArtifactRecord.content
    if _sqlite():
        found = _sqlite_value(content, "$")
        kind, said = found.kind, found.text
    else:
        kind = func.jsonb_typeof(content)
        said = content.op("#>>", return_type=Text)(literal_column("'{}'"))
    return _Value(func.coalesce(_latest(name, kind), "null"), func.coalesce(_latest(name, said), ""))


def _number(said: ColumnElement[Any]) -> ColumnElement[Any]:
    return cast(said, Float if _sqlite() else Numeric)


def _bound_number(value: Decimal) -> ColumnElement[Any]:
    return literal(float(value), Float) if _sqlite() else literal(value, Numeric)


def _is_set(value: _Value) -> ColumnElement[bool]:
    return and_(
        value.kind != "null",
        ~and_(value.kind == "string", value.text == ""),
        ~and_(value.kind.in_(("array", "object")), value.text.in_(("[]", "{}"))),
    )


def _is_day(value: _Value) -> ColumnElement[bool]:
    said = value.text
    day = func.substr(said, 1, 10)
    if _sqlite():
        digit = "[0-9]"
        shaped = day.op("GLOB")(f"{digit * 4}-{digit * 2}-{digit * 2}")
    else:
        shaped = day.op("~")(f"^{app_cards.DAY}$")
    return and_(
        value.kind == "string",
        shaped,
        or_(func.length(said) == 10, func.substr(said, 11, 1).in_(("T", " "))),
    )


def _condition(condition: Mapping[str, Any], scope: Scope) -> ColumnElement[bool]:
    test, ref = condition["is"], str(condition["field"])
    today = app_cards.today_in(scope.zone, scope.now)
    head, _, name = ref.partition(".")
    if head == "item" and name in _INSTANTS:
        column = _INSTANTS[name]
        start, end = app_cards.day_bounds(scope.zone, today)
        if test == "set":
            return column.is_not(None)
        if test == "unset":
            return column.is_(None)
        if test == "past":
            return and_(column.is_not(None), column < start)
        if test == "coming":
            return and_(column.is_not(None), column >= end)
        if test == "today":
            return and_(column.is_not(None), column >= start, column < end)
        return false()
    value = _value(ref)
    if test == "set":
        return _is_set(value)
    if test == "unset":
        return ~_is_set(value)
    if test == "equals":
        wanted = condition.get("value")
        if isinstance(wanted, bool):
            return and_(value.kind == "boolean", value.text == ("true" if wanted else "false"))
        if isinstance(wanted, str):
            return and_(value.kind == "string", value.text == wanted)
        # The number is cast only where it is one: a `case` is evaluated in order, an `and` is not.
        number = case((value.kind == "number", _number(value.text)), else_=None)
        return and_(value.kind == "number", number == _bound_number(Decimal(str(wanted))))
    day = _binary(func.substr(value.text, 1, 10))
    said = today.isoformat()
    compared = day < said if test == "past" else day > said if test == "coming" else day == said
    return and_(_is_day(value), compared)


def _filters(scope: Scope, source: Mapping[str, Any]) -> list[ColumnElement[bool]]:
    """The conditions of `source`, the project and the states first: there is no index on `fields`."""
    workflows = scope.workflows
    name = str(source["workflow"])
    bears = [WorkItem.workflow_def_id.in_(workflows.ids.get(name, ()))]
    if name == workflows.default:
        bears.append(WorkItem.workflow_def_id.is_(None))
    marked = cast(WorkItem.restricted_knowledge, String)
    found: list[ColumnElement[bool]] = [WorkItem.project_id == workflows.project_id]
    if states := source.get("states"):
        found.append(WorkItem.state.in_(list(states)))
    found += [
        WorkItem.state != TRIAL_STATE,
        or_(*bears),
        or_(WorkItem.restricted_knowledge.is_(None), marked.in_(("null", "[]"))),
    ]
    if (opened := source.get("open")) is not None:
        found.append(WorkItem.closed_at.is_(None) if opened else WorkItem.closed_at.is_not(None))
    if days := source.get("since_days"):
        found.append(WorkItem.created_at >= scope.now - timedelta(days=int(days)))
    found += [_condition(condition, scope) for condition in source.get("where") or []]
    return found


#: (the expression, whether it descends)
_Keys = list[tuple[ColumnElement[Any], bool]]


def _keys(sort: Mapping[str, Any] | None) -> _Keys:
    """What the cards are ordered by (`app_cards.order`): those with the value first, the value, the id."""
    by = sort or app_cards.NEWEST_FIRST
    descending = bool(by.get("descending"))
    head, _, name = str(by["by"]).partition(".")
    if head == "item" and name in _INSTANTS:
        column = _INSTANTS[name]
        rank = case((column.is_(None), literal_column("2")), else_=literal_column("0"))
        # Those without the instant are ordered by their id: they all stand at one same instant.
        nothing = literal(datetime(1970, 1, 1, tzinfo=UTC), WorkItem.created_at.type)
        return [
            (rank, False),
            (func.coalesce(column, nothing), descending),
            (WorkItem.id.expression, descending),
        ]
    value = _value(str(by["by"]))
    words = and_(value.kind.in_(("string", "boolean")), value.text != "")
    rank = case(
        (value.kind == "number", literal_column("0")),
        (words, literal_column("1")),
        else_=literal_column("2"),
    )
    number = case((value.kind == "number", _number(value.text)), else_=literal_column("0"))
    said = case((words, func.substr(value.text, 1, app_cards.SORT_CHARS)), else_=literal_column("''"))
    return [
        (rank, False),
        (number, descending),
        (_binary(said), descending),
        (WorkItem.id.expression, descending),
    ]


def _write_cursor(block: str, values: list[Any]) -> str:
    said = [v.isoformat() if isinstance(v, datetime) else str(v) for v in values]
    exp = int(datetime.now().timestamp()) + _CURSOR_SECONDS
    return sign_session({"b": block, "k": said, "exp": exp}, purpose=_CURSOR)


def _read_cursor(cursor: str, block: str, keys: _Keys) -> list[ColumnElement[Any]]:
    """The key a cursor of THIS block carries, as bound values; 422 for anything else."""
    found = read_session(cursor, purpose=_CURSOR)
    said = found.get("k") if found and found.get("b") == block else None
    if not isinstance(said, list) or len(said) != len(keys):
        raise unprocessable(_INVALID)
    try:
        rank, item = literal(int(said[0])), literal(str(said[-1]))
        if len(said) == 3:  # an instant
            instant = literal(datetime.fromisoformat(said[1]), WorkItem.created_at.type)
            return [rank, instant, item]
        return [rank, _bound_number(Decimal(said[1])), literal(str(said[2])), item]
    except (ValueError, TypeError, InvalidOperation) as error:
        raise unprocessable(_INVALID) from error


def _after(keys: _Keys, values: list[ColumnElement[Any]]) -> ColumnElement[bool]:
    clauses = []
    for index, (key, descending) in enumerate(keys):
        beyond = key < values[index] if descending else key > values[index]
        level = [keys[before][0] == values[before] for before in range(index)]
        clauses.append(and_(*level, beyond))
    return or_(*clauses)


async def select_items(
    session: AsyncSession,
    scope: Scope,
    source: Mapping[str, Any],
    *,
    sort: Mapping[str, Any] | None,
    block: str,
    cursor: str | None = None,
    limit: int = app_cards.PAGE,
) -> tuple[list[WorkItem], str | None]:
    """A page of the work items of `source`, in order. `block` names what the cursor belongs to: a cursor of
    another block is refused."""
    keys = _keys(sort or source.get("sort"))
    query = select(WorkItem, *[key.label(f"_key_{i}") for i, (key, _) in enumerate(keys)]).where(
        *_filters(scope, source)
    )
    if cursor:
        query = query.where(_after(keys, _read_cursor(cursor, block, keys)))
    ordered = query.order_by(*[key.desc() if down else key.asc() for key, down in keys])
    rows = (await session.execute(ordered.limit(limit + 1))).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return [row[0] for row in rows], _write_cursor(block, list(rows[-1])[1:]) if more else None


async def shown_item(
    session: AsyncSession, scope: Scope, source: Mapping[str, Any], item_id: str
) -> WorkItem | None:
    """The work item `item_id` when `source` shows it now: the same query, with its id."""
    query = select(WorkItem).where(*_filters(scope, source), WorkItem.id == item_id)
    return (await session.execute(query)).scalar_one_or_none()


async def count_items(session: AsyncSession, scope: Scope, source: Mapping[str, Any]) -> int:
    query = select(func.count()).select_from(WorkItem).where(*_filters(scope, source))
    return int((await session.execute(query)).scalar_one())


async def values_of(session: AsyncSession, scope: Scope, source: Mapping[str, Any], ref: str) -> list[Any]:
    """The value `ref` of each work item of `source`, for a sum: one more than a sum reads, at most."""
    head, _, name = ref.partition(".")
    value = _value(ref) if not (head == "item" and name in _INSTANTS) else None
    columns = [value.kind, value.text] if value else [literal_column("'string'"), literal_column("'-'")]
    query = (
        select(*columns)
        .select_from(WorkItem)
        .where(*_filters(scope, source))
        .order_by(WorkItem.id)
        .limit(app_cards.SUM_VALUES + 1)
    )
    found: list[Any] = []
    for kind, said in (await session.execute(query)).all():
        if kind == "number":
            found.append(Decimal(said))
        else:
            found.append(said if kind == "string" else None if kind == "null" else {"kind": kind})
    return found
