# SPDX-License-Identifier: Apache-2.0
"""The step outputs a workflow's action sends (ADR 0380): the values `{{ outputs.<name> }}` renders.

The value is the one the next step would be given: the work item's document, else its latest revision, a
text file's content included. A file that is no text is a reference (`action_files`, ADR 0397). Only the
outputs the action names are read, each of the work item's present pass, and nothing from a work item that
read a restricted knowledge base: an action leaves the platform, and that content stays with the base's
readers (ADR 0114).

A second way to send a file, for a server that takes one by its name (ADR 0395 point 5): an argument the
operation's schema types `{ type: object, format: artifact }`, or a list of such. Whoever writes an action
gives `{ artifact: <name> }`; the platform resolves it when the action is proposed (`resolve_files`) into
`{ artifact, version, digest, name, media_type, bytes }`, which is what the approver reads and what the action
stores, and names the argument under `effects.FILES` on the effect. The bytes are read at the delivery alone
(`with_content`), held to that reference, and are written nowhere.

`{ artifact: <name> }` means a revision a STEP produced, and never a file a caller sent, whatever it is
named: a person, an application, the attachment of a mail may hand a file under the name the workflow gives an
output, before the step that writes it has run. A name alone cannot say which of the two is meant, so this
version attaches no handed file at all, and takes no older revision when a caller's came after a step's. A
step's revision is told by its attempt, which only a run gives: a producer added later is refused until it
is a run. A step that wrote the very bytes a caller had already sent under that name made no revision of its
own: that one is refused too."""

from __future__ import annotations

import base64
import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ARTIFACT_NAME_PATTERN, TransitionAction
from tranibor_core.dsl.action_outputs import UnnamedOutput, outputs_read

from ..db.models import Action, ArtifactRecord, ConnectorOperation, OrgConnector, WorkItem
from ..object_store import object_store
from .action_files import is_file, reference
from .artifacts import ArtifactCorruptedError, filename_of, handed, latest, read_content, revision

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


async def _a_step_wrote(session: AsyncSession, item: WorkItem, name: str) -> bool:
    """Whether a run wrote output `name` in this pass: a file handed in since replaces what a step wrote, and
    one handed in under the name of an output nobody wrote yet is no output."""
    if name in (item.documents or {}):
        return True
    written = select(ArtifactRecord.id).where(
        ArtifactRecord.work_item_id == item.id,
        ArtifactRecord.name == name,
        ArtifactRecord.attempt.is_not(None),
    )
    if item.recurred_at is not None:
        written = written.where(ArtifactRecord.created_at >= item.recurred_at)
    return (await session.execute(written.limit(1))).first() is not None


async def _value(session: AsyncSession, item: WorkItem, name: str) -> Any:
    row = await latest(session, item.id, name)
    documents = item.documents or {}
    if row is not None and item.recurred_at is not None and _utc(row.created_at) < _utc(item.recurred_at):
        raise _refused(
            f"output `{name}` was written before the work item came back: no step has written it since"
        )
    if row is not None and handed(row) and not await _a_step_wrote(session, item, name):
        raise _refused(
            f"output `{name}` is a file somebody handed in, and no step of this work item has written it: "
            "a name alone does not make it one"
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


# ───────────────────────────── files of the work item (ADR 0395) ─────────────────────────────

#: The `format` of an argument that takes a file, in an operation's `input_schema`.
FILE_FORMAT: Final = "artifact"
#: The most one file weighs, and the most the files of one call weigh together.
MAX_FILE_BYTES: Final = 10 * 1024 * 1024
MAX_CALL_BYTES: Final = 20 * 1024 * 1024
#: What a reference, or an attempt at one, is made of: nothing else is given one of these shapes.
_REFERENCE_KEYS: Final = frozenset(
    {"artifact", "version", "digest", "name", "media_type", "bytes", "content_base64"}
)
_NAME: Final = re.compile(ARTIFACT_NAME_PATTERN)
_UNSAFE: Final = re.compile(r"[^A-Za-z0-9._-]+")


def _declares(node: Any) -> bool:
    """Whether `format: artifact` is written anywhere in a schema."""
    if isinstance(node, Mapping):
        return node.get("format") == FILE_FORMAT or any(_declares(v) for v in node.values())
    return isinstance(node, list) and any(_declares(v) for v in node)


def _is_file(node: Any) -> bool:
    return (
        isinstance(node, Mapping)
        and dict(node).keys() >= {"type", "format"}
        and (node["type"] == "object" and node["format"] == FILE_FORMAT)
    )


def file_arguments(schema: Mapping[str, Any] | None) -> dict[str, bool]:
    """The arguments of an operation that take a file, by name: whether each takes a list of them. A schema
    that types a file anywhere else is refused: the platform would not know what to put there, and whoever
    wrote the call could."""
    found: dict[str, bool] = {}
    rest = dict(schema or {})
    properties = dict(rest.pop("properties", None) or {})
    for name, typed in properties.items():
        if _is_file(typed):
            found[str(name)] = False
        elif isinstance(typed, Mapping) and typed.get("type") == "array" and _is_file(typed.get("items")):
            found[str(name)] = True
        elif _declares(typed):
            raise _refused(f"argument `{name}` types a file where the platform cannot put one")
    if _declares(rest):
        raise _refused("the operation types a file where the platform cannot put one")
    return found


def looks_like_a_file(value: Any) -> bool:
    """A reference, or an attempt at one, where the operation declares no file."""
    if isinstance(value, list):
        return any(looks_like_a_file(v) for v in value)
    return isinstance(value, Mapping) and "artifact" in value and set(value) <= _REFERENCE_KEYS


def named_files(argument: str, value: Any, many: bool) -> list[str]:
    """The outputs a file argument names, as its author writes it: `{ artifact: <name> }`, or a list of such.
    Anything else is refused: a version, a digest and a content are the platform's to write."""
    entries = value if many and isinstance(value, list) else [value]
    shape = "a list of `{ artifact: <name> }`" if many else "`{ artifact: <name> }`"
    if many and not isinstance(value, list):
        raise _refused(f"argument `{argument}` takes {shape}")
    names: list[str] = []
    for entry in entries:
        name = entry.get("artifact") if isinstance(entry, Mapping) and set(entry) == {"artifact"} else None
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise _refused(
                f"argument `{argument}` takes {shape}, the name of an output of the work item and nothing "
                "else: its version, its digest and its content are the platform's to write"
            )
        names.append(name)
    return names


def carries_files(connector: OrgConnector) -> bool:
    """Whether a file can be given to this connector's server: one the platform runs from a plugin, reached
    directly. An outpost's payload is 1 MiB at most, and a remote server or a gateway says no size."""
    return connector.plugin_server is not None and connector.type != "mcp-outpost"


def cannot_carry(connector: OrgConnector) -> str:
    return (
        f"`{connector.name}` cannot be given a file: only a server the platform runs from a plugin takes "
        "one; an outpost and a remote MCP server do not"
    )


def file_name(row: ArtifactRecord) -> str:
    """The name a file leaves under. It may be a stranger's text: no path, no control character, no brace,
    nothing a mail header would read."""
    base = filename_of(row).replace("\\", "/").rsplit("/", 1)[-1]
    return _UNSAFE.sub("_", base).lstrip("._-")[:128] or "file"


def _may_leave(
    item: WorkItem | None, action: Action, row: ArtifactRecord | None, name: str
) -> ArtifactRecord:
    """The revision of output `name`, when a call may carry it: of the action's own work item and project, of
    its present pass, and read by nobody's restricted base."""
    if item is None or item.id != action.work_item_id or item.project_id != action.project_id:
        raise _refused(f"file `{name}`: the action has no work item of this project to take it from")
    if row is None:
        raise _refused(f"file `{name}`: the work item has no output of this name")
    if row.attempt is None:
        raise _refused(
            f"file `{name}` was not produced by a step of this work item (a file a caller sent is never "
            "attached): nothing is sent"
        )
    if item.restricted_knowledge or row.restricted:
        raise _refused(f"file `{name}` holds restricted knowledge: it is not sent by an action")
    if item.recurred_at is not None and _utc(row.created_at) < _utc(item.recurred_at):
        raise _refused(f"file `{name}` was written before the work item came back: no step wrote it since")
    return row


async def _reference(session: AsyncSession, action: Action, name: str) -> dict[str, Any]:
    item = await session.get(WorkItem, action.work_item_id) if action.work_item_id else None
    found = await latest(session, item.id, name) if item is not None else None
    row = _may_leave(item, action, found, name)
    if row.size > MAX_FILE_BYTES:
        raise _refused(f"file `{name}` weighs {row.size} bytes: {MAX_FILE_BYTES} at most")
    return {
        "artifact": row.name,
        "version": row.version,
        "digest": row.digest,
        "name": file_name(row),
        "media_type": row.media_type,
        "bytes": row.size,
    }


def _within_one_call(references: Sequence[Mapping[str, Any]]) -> None:
    total = sum(int(r["bytes"]) for r in references)
    if total > MAX_CALL_BYTES:
        raise _refused(f"the files of this call weigh {total} bytes: {MAX_CALL_BYTES} at most")


def of_a_call(arguments: Mapping[str, Any], names: Sequence[str]) -> dict[str, Any]:
    """The arguments of a call that `names` designates, as they stand."""
    return {name: arguments[name] for name in names if name in arguments}


def versions_attached(effects: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """The version of each output these effects carry, as the platform resolved it."""
    from ..effects import FILES

    versions: dict[str, int] = {}
    for spec in effects:
        arguments = (spec.get("with") or {}).get("arguments") or {}
        for value in of_a_call(arguments, spec.get(FILES) or []).values():
            for file in value if isinstance(value, list) else [value]:
                versions[str(file["artifact"])] = int(file["version"])
    return versions


async def _operation(session: AsyncSession, connector_id: str, name: str) -> ConnectorOperation | None:
    return (
        await session.execute(
            select(ConnectorOperation).where(
                ConnectorOperation.connector_id == connector_id, ConnectorOperation.name == name
            )
        )
    ).scalar_one_or_none()


async def resolve_files(
    session: AsyncSession, action: Action, effects: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The effects of an action being proposed, each file argument resolved into what will be approved and
    named under `effects.FILES`. `action`: what is proposed, not stored yet. `effects`: each call already
    names its instance."""
    from ..effects import FILES, is_as_written
    from .action_gate import target
    from .catalogue_rights import INSTANCE_KEY

    resolved: list[dict[str, Any]] = []
    for spec in effects:
        calls = [(spec, is_as_written(spec), False)]
        if spec.get("compensate"):
            calls.append((dict(spec["compensate"]), False, True))
        kept = spec
        for call, written, undoing in calls:
            if call.get("effect") != "connector.call":
                continue
            declared_call = dict(call.get("with") or {})
            arguments = declared_call.get("arguments")
            named = target(declared_call, action.params or {}, written=written)
            connector_id = call.get(INSTANCE_KEY)
            if named is None or connector_id is None or not isinstance(arguments, dict):
                continue
            connector = await session.get(OrgConnector, connector_id)
            row = await _operation(session, connector_id, named[1])
            if connector is None or row is None:
                continue
            declared = file_arguments(row.input_schema)
            for name, value in arguments.items():
                if name not in declared and looks_like_a_file(value):
                    raise _refused(
                        f"{connector.name}/{row.name} takes no file in `{name}`: its schema does not type it "
                        f"`format: {FILE_FORMAT}`"
                    )
            given = sorted(name for name in declared if name in arguments)
            if not given:
                continue
            if undoing:
                raise _refused(f"{connector.name}/{row.name}: a compensation carries no file")
            if written:
                raise _refused(
                    f"{connector.name}/{row.name} takes a file in `{given[0]}`: an agent cannot attach one "
                    "in this version, a workflow's action does"
                )
            if not carries_files(connector):
                raise _refused(cannot_carry(connector))
            arguments, references = dict(arguments), []
            for name in given:
                many = declared[name]
                found = [
                    await _reference(session, action, n) for n in named_files(name, arguments[name], many)
                ]
                references.extend(found)
                arguments[name] = found if many else found[0]
            _within_one_call(references)
            kept = {**spec, "with": {**declared_call, "arguments": arguments}, FILES: given}
        resolved.append(kept)
    return resolved


async def with_content(
    session: AsyncSession, action: Action, arguments: Mapping[str, Any], files: Mapping[str, Any]
) -> tuple[dict[str, Any], list[bytes]]:
    """A copy of `arguments` with each file in place of its reference, as `{ name, media_type,
    content_base64 }`, and the bytes read. What was approved is what is sent: a file that is no longer the
    one the reference says, or that a newer content replaced, is refused. The copy goes to the server and
    nowhere else."""
    item = await session.get(WorkItem, action.work_item_id) if action.work_item_id else None
    sent, contents, references = dict(arguments), [], []

    async def read(reference: Mapping[str, Any]) -> dict[str, str]:
        name, digest = str(reference.get("artifact")), str(reference.get("digest"))
        if item is None:
            raise _refused(f"file `{name}`: the action has no work item")
        newest = _may_leave(item, action, await latest(session, item.id, name), name)
        if newest.digest != digest:
            raise _refused(
                f"file `{name}` changed since it was approved: nothing is sent; propose the action again"
            )
        row = _may_leave(
            item, action, await revision(session, item.id, f"{name}@{reference['version']}"), name
        )
        try:
            data = await read_content(object_store(), row)
        except ArtifactCorruptedError as corrupted:
            raise _refused(str(corrupted)) from corrupted
        as_approved = (row.digest, len(data), row.media_type, file_name(row))
        if as_approved != (
            digest,
            reference.get("bytes"),
            reference.get("media_type"),
            reference.get("name"),
        ):
            raise _refused(f"file `{name}` is not the one that was approved: nothing is sent")
        references.append(reference)
        contents.append(data)
        return {
            "name": str(reference["name"]),
            "media_type": row.media_type,
            "content_base64": base64.b64encode(data).decode("ascii"),
        }

    for argument, value in files.items():
        if isinstance(value, list):
            sent[argument] = [await read(reference) for reference in value]
        else:
            sent[argument] = await read(value)
    _within_one_call(references)
    return sent, contents
