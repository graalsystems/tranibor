# SPDX-License-Identifier: Apache-2.0
"""A file a step wrote, carried by an action to the connector it calls (ADR 0397, S100-22).

A parameter holds a reference, `artifact:<name>@<version>#sha256:<digest>`, never the bytes. It names one
revision of an output of the action's own work item, and its digest: that is what the approver decided on.
The platform puts the content in its place when the call leaves, as a `data:` URI (RFC 2397), after checking
the digest again.

A file goes only where the operation asks for one: an argument whose schema has a `pattern` that starts with
`^data:`. Anywhere else the content would leave as a text, in a post for instance, so the call is refused."""

from __future__ import annotations

import base64
import re
from collections.abc import Callable, Iterator
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import ArtifactRecord, ConnectorOperation, OrgConnector, Project, WorkItem
from ..object_store import object_store
from .artifacts import ArtifactCorruptedError, read_content

#: The most bytes the files of one call may weigh together: they travel in the call itself, held in memory.
MAX_BYTES: Final = 32 * 1024 * 1024

_REFERENCE: Final = re.compile(
    r"artifact:(?P<name>[A-Za-z0-9][A-Za-z0-9_.-]{0,127})@(?P<version>[1-9][0-9]{0,8})"
    r"#(?P<digest>sha256:[0-9a-f]{64})"
)
_MEDIA_TYPE: Final = re.compile(r"[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*")
#: What is a file whatever its bytes: a PDF may well be plain ASCII.
_FILE_TYPES: Final = ("image/", "video/", "audio/", "font/", "application/pdf")


def _refused(message: str) -> Exception:
    from ..effects import EffectRefused

    return EffectRefused(message)


def _type_of(row: ArtifactRecord) -> str:
    """The media type without its parameters; whatever does not read as one is only bytes."""
    kind = row.media_type.partition(";")[0].strip().lower()
    return kind if _MEDIA_TYPE.fullmatch(kind) else "application/octet-stream"


def is_file(row: ArtifactRecord) -> bool:
    """Whether an output is sent as a file, by its type alone. SVG is one: it is an image."""
    return row.storage_key is not None and _type_of(row).startswith(_FILE_TYPES)


def reference(row: ArtifactRecord) -> str:
    """What stands for `row` in an action's parameters."""
    return f"artifact:{row.name}@{row.version}#{row.digest}"


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for part in value.values():
            yield from _strings(part)
    elif isinstance(value, list):
        for part in value:
            yield from _strings(part)


def _swapped(value: Any, by: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return by(value)
    if isinstance(value, dict):
        return {key: _swapped(part, by) for key, part in value.items()}
    if isinstance(value, list):
        return [_swapped(part, by) for part in value]
    return value


def references(value: Any) -> set[str]:
    """The references `value` holds, at any depth. One written inside a longer text is refused: that text
    would leave with the reference in it, and the file would not."""
    found: set[str] = set()
    for text in _strings(value):
        if _REFERENCE.fullmatch(text):
            found.add(text)
        elif (inside := _REFERENCE.search(text)) is not None:
            raise _refused(
                f"the file `{inside['name']}` is written inside a text: a file is the whole value of a "
                "parameter"
            )
    return found


def versions_read(call: Any) -> dict[str, int]:
    """The version of each output an action carries as a file, by reference: what a person's decision must
    have named to release them (`decision_permits.take`)."""
    named = [_REFERENCE.fullmatch(text) for text in references(call)]
    return {file["name"]: int(file["version"]) for file in named if file is not None}


def refuse_in_text(title: str, justification: str | None) -> None:
    """The title and the reason are read, not sent: a file has no place there."""
    for text in (title, justification or ""):
        if (inside := _REFERENCE.search(text)) is not None:
            raise _refused(f"the output `{inside['name']}` is a file: the title and the reason are texts")


async def _rows(
    session: AsyncSession, work_item_id: str | None, wanted: set[str]
) -> dict[str, ArtifactRecord]:
    """The revision each reference names, among those of this work item and of no other."""
    item = await session.get(WorkItem, work_item_id) if work_item_id else None
    if item is None:
        raise _refused("a file is an output of the action's work item, and this action has none")
    if item.restricted_knowledge:
        raise _refused(
            "this work item read restricted knowledge ("
            + ", ".join(item.restricted_knowledge)
            + "): its files are not sent by an action"
        )
    rows: dict[str, ArtifactRecord] = {}
    for text in sorted(wanted):
        named = _REFERENCE.fullmatch(text)
        assert named is not None
        row = (
            await session.execute(
                select(ArtifactRecord).where(
                    ArtifactRecord.work_item_id == item.id,
                    ArtifactRecord.name == named["name"],
                    ArtifactRecord.version == int(named["version"]),
                )
            )
        ).scalar_one_or_none()
        if row is None or row.digest != named["digest"]:
            raise _refused(
                f"the work item has no file `{named['name']}` v{named['version']} with this digest"
            )
        rows[text] = row
    weight = sum(row.size for row in rows.values())
    if weight > MAX_BYTES:
        raise _refused(f"the files of this call weigh {weight} bytes: {MAX_BYTES} at most")
    return rows


def _data(row: ArtifactRecord, content: bytes) -> str:
    return f"data:{_type_of(row)};base64,{base64.b64encode(content).decode('ascii')}"


def _asked_for(schema: dict[str, Any], arguments: Any, heads: set[str]) -> set[str]:
    """Those of `heads` that stand where the schema asks for a file of their type."""
    from jsonschema import Draft202012Validator
    from jsonschema.validators import extend

    seen: set[str] = set()
    plain = Draft202012Validator.VALIDATORS["pattern"]

    def pattern(validator: Any, expected: str, instance: Any, of: Any) -> Any:
        asks = expected.startswith("^data:") and isinstance(instance, str) and instance in heads
        if asks and re.search(expected, instance):
            seen.add(instance)
        return plain(validator, expected, instance, of)

    reader: Any = extend(Draft202012Validator, {"pattern": pattern})  # type: ignore[no-untyped-call]
    for _ in reader(schema).iter_errors(arguments):
        pass  # read for the places it visits; the whole schema is judged by the caller
    return seen


async def judged(
    session: AsyncSession,
    work_item_id: str | None,
    instance: OrgConnector,
    row: ConnectorOperation,
    arguments: dict[str, Any],
) -> tuple[dict[str, ArtifactRecord], dict[str, Any]]:
    """The files `arguments` carries, and the arguments to hold against the operation's schema: each file is
    there by its type, without its content. Refused when one cannot leave with this call."""
    wanted = references(arguments)
    if not wanted:
        return {}, arguments
    from .outpost_writes import at_an_outpost

    call = f"{instance.name}/{row.name}"
    if at_an_outpost(instance):
        raise _refused(f"{call}: a file does not go through an outpost")
    rows = await _rows(session, work_item_id, wanted)
    # The reference is its own content here: two files of one type stay two.
    heads = {text: _data(rows[text], text.encode()) for text in wanted}
    shown = _swapped(arguments, lambda text: heads.get(text, text))
    asked = _asked_for(row.input_schema or {}, shown, set(heads.values()))
    for text, head in sorted(heads.items()):
        if head not in asked:
            raise _refused(
                f"{call} asks for no {_type_of(rows[text])} file where `{rows[text].name}` is: "
                "nothing is sent"
            )
    return rows, shown


async def with_content(arguments: dict[str, Any], rows: dict[str, ArtifactRecord]) -> dict[str, Any]:
    """The arguments as they leave, each reference replaced with its file."""
    if not rows:
        return arguments
    contents: dict[str, str] = {}
    for text, row in rows.items():
        try:
            contents[text] = _data(row, await read_content(object_store(), row))
        except ArtifactCorruptedError as corrupted:
            raise _refused(str(corrupted)) from corrupted
    return dict(_swapped(arguments, lambda text: contents.get(text, text)))


async def refuse_unsendable(
    session: AsyncSession,
    project: Project,
    work_item_id: str | None,
    effects: list[dict[str, Any]],
    params: dict[str, Any],
) -> None:
    """A proposal whose files could not leave is refused before anybody approves it."""
    if not references(params):
        return
    from .action_sends import sent_by
    from .catalogue_rights import instance_meant

    for spec, sent in zip(effects, sent_by(effects, params, []), strict=True):
        if spec.get("effect") != "connector.call" or not references(sent.get("arguments")):
            continue
        # The instance the project calls by that name (ADR 0393), as the call itself will find it.
        instance = await instance_meant(session, project, str(sent.get("connector")), None)
        if instance is None:  # what nobody knows is refused by the policy
            continue
        row = (
            await session.execute(
                select(ConnectorOperation).where(
                    ConnectorOperation.connector_id == instance.id,
                    ConnectorOperation.name == str(sent.get("operation")),
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            await judged(session, work_item_id, instance, row, dict(sent["arguments"]))
