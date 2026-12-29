# SPDX-License-Identifier: Apache-2.0
"""The step outputs a workflow's action sends (ADR 0380): the values `{{ outputs.<name> }}` renders.

The value is the one the next step would be given: the work item's document, else its latest revision, a
text file's content included. A file that is no text is a reference (`action_files`, ADR 0397). Only the
outputs the action names are read, each of the work item's present pass, and nothing from a work item that
read a restricted knowledge base: an action leaves the platform, and that content stays with the base's
readers (ADR 0114)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import TransitionAction
from tranibor_core.dsl.action_outputs import UnnamedOutput, outputs_read

from ..db.models import ArtifactRecord, WorkItem
from ..object_store import object_store
from .action_files import is_file, reference
from .artifacts import ArtifactCorruptedError, latest, read_content

#: The most characters one output brings into an action: its parameters are stored and shown to the approver.
MAX_CHARS = 200_000


def _refused(message: str) -> Exception:
    from ..effects import EffectRefused

    return EffectRefused(message)


def _utc(moment: datetime) -> datetime:
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)  # SQLite gives naive times


class _Object(dict[str, Any]):
    """An object a template reads into, and writes whole as JSON rather than as Python."""

    def __str__(self) -> str:
        return json.dumps(self, ensure_ascii=False)


class _List(list[Any]):
    def __str__(self) -> str:
        return json.dumps(self, ensure_ascii=False)


def _readable(value: Any) -> Any:
    if isinstance(value, dict):
        return _Object({key: _readable(v) for key, v in value.items()})
    if isinstance(value, list):
        return _List(_readable(v) for v in value)
    return value


def _structured(value: Any) -> Any:
    """An object or a list kept as its JSON text reads as one, as in a fan-out; any other text stays text."""
    if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
        try:
            return _readable(json.loads(value))
        except json.JSONDecodeError:
            return value
    return _readable(value)


async def _file_text(row: ArtifactRecord) -> str:
    if is_file(row):
        return reference(row)
    if row.size > MAX_CHARS * 4:
        raise _refused(f"output `{row.name}` is {row.size} bytes: too large for an action")
    try:
        return (await read_content(object_store(), row)).decode("utf-8")
    except UnicodeDecodeError:
        return reference(row)
    except ArtifactCorruptedError as corrupted:
        raise _refused(str(corrupted)) from corrupted


async def _value(session: AsyncSession, item: WorkItem, name: str) -> Any:
    row = await latest(session, item.id, name)
    documents = item.documents or {}
    if row is not None and item.recurred_at is not None and _utc(row.created_at) < _utc(item.recurred_at):
        raise _refused(
            f"output `{name}` was written before the work item came back: no step has written it since"
        )
    if row is not None and row.storage_key is not None:
        value: Any = await _file_text(row)
    elif name in documents:
        value = documents[name]
    elif row is not None:
        value = row.content
    else:
        raise _refused(f"output `{name}` has no value: no step of this work item has written it")
    size = len(value) if isinstance(value, str) else len(json.dumps(value, ensure_ascii=False, default=str))
    if size > MAX_CHARS:
        raise _refused(f"output `{name}` is {size} characters: an action takes {MAX_CHARS} at most")
    return _structured(value)


async def outputs_for(session: AsyncSession, item: WorkItem, action: TransitionAction) -> dict[str, Any]:
    """The values of the outputs `action` reads; `EffectRefused` when one cannot be sent, which fails the
    transition with that reason. An action that reads none loads nothing."""
    try:
        names = outputs_read([action.title, action.justification, action.params])
    except UnnamedOutput as unnamed:
        raise _refused(str(unnamed)) from unnamed
    if names and item.restricted_knowledge:
        raise _refused(
            "this work item read restricted knowledge ("
            + ", ".join(item.restricted_knowledge)
            + "): its outputs are not sent by an action"
        )
    return {name: await _value(session, item, name) for name in sorted(names)}
