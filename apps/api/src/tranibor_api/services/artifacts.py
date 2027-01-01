# SPDX-License-Identifier: Apache-2.0
"""Artifacts: every output a step leaves is typed, stored and traced (S31-01, ADR 0049).

An inline output (a specification, a list of profiles) keeps its value in the database; a file (a
slide deck, a video) keeps its bytes in the object store. Either way the row records the type, the
media type, the size, the sha256 of the bytes served on download, and the run that produced it —
its stage, its attempt, its registry agent and version.

A version is a distinct content: the same bytes produced again (a replayed activity, a retry that
rewrites the same specification) make no new version, so recording is idempotent (ADR 0008).

Every read recomputes the digest. Bytes that no longer match — an object rewritten behind the
platform's back, a value edited in the database — are refused, never served.

A named output is held by a work item, or by a person (ADR 0295 §2): the revisions of a person's output are
recorded here too (`record_for_head`), by the same rules, and read only through
`services.person_artifacts`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Literal

import structlog
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore, ObjectStoreError
from tranibor_contracts import (
    ARTIFACT_NAME_PATTERN,
    ARTIFACT_TYPES,
    CHECKED_TYPES,
    DIFF_ARTIFACT,
    RESERVED_ARTIFACT_NAMES,
    VALUE_TYPES,
    Artifact,
    ArtifactDiffStat,
    ArtifactDisplay,
    ArtifactProducer,
    RenderCheck,
    artifact_digest,
    artifact_type,
    coerce_value,
    inline_bytes,
    resolve_display,
    type_of_value,
)
from tranibor_contracts.wire import header
from tranibor_core.plugins import app_cards
from tranibor_core.unified_diff import UnifiedDiff

from ..db.models import ArtifactRecord, Run, WorkItem
from ..errors import conflict, not_found

log = structlog.get_logger(__name__)

_NAME = re.compile(ARTIFACT_NAME_PATTERN)
#: Two producers racing for the same next version: the unique constraint decides, and the loser
#: tries the following number. Three rounds are plenty for outputs written once per run.
_ROUNDS = 3


class ArtifactCorruptedError(RuntimeError):
    """The stored bytes no longer hash to the recorded digest: the artifact is not served."""


def _present(value: Any) -> bool:
    return value not in (None, "", [], {})


def storage_key(org_id: str, work_item_id: str, name: str, digest: str) -> str:
    """Content-addressed: writing the same bytes twice writes the same object."""
    return f"orgs/{org_id}/work-items/{work_item_id}/artifacts/{name}/{digest.removeprefix('sha256:')}"


async def latest(session: AsyncSession, work_item_id: str, name: str) -> ArtifactRecord | None:
    return (
        await session.execute(
            select(ArtifactRecord)
            .where(ArtifactRecord.work_item_id == work_item_id, ArtifactRecord.name == name)
            .order_by(ArtifactRecord.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def producing_runs(
    session: AsyncSession,
    work_item_id: str,
    names: list[str],
    documents: dict[str, Any],
    *,
    reader: str,
) -> list[str]:
    """The runs whose outputs a step reads: the producer of the latest revision of each name (S40-22).

    `documents` are the values the step's prompt embeds: one that no longer equals its latest
    revision was edited by a person after the run, and that run is not where the step's value came
    from, so it is left out rather than credited. The reader itself is never its own source, and a
    file the caller sent is no run: the chain's initiator already names who sent it.
    """
    runs: list[str] = []
    for name in dict.fromkeys(names):
        row = await latest(session, work_item_id, name)
        if row is None or row.run_id == reader or row.run_id in runs or sent_by_caller(row):
            continue
        if name in documents and row.storage_key is None and not _is_recorded_as(row, documents[name]):
            continue
        runs.append(row.run_id)
    return runs


async def _latest_held(
    session: AsyncSession, *, item: WorkItem | None, head_id: str | None, name: str
) -> ArtifactRecord | None:
    """The latest revision of what holds the output: a work item's name, or a person's head."""
    if item is not None:
        return await latest(session, item.id, name)
    return (
        await session.execute(
            select(ArtifactRecord)
            .where(ArtifactRecord.head_id == head_id)
            .order_by(ArtifactRecord.version.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


def is_same_revision(
    previous: ArtifactRecord, digest: str, source_version: int | None, restricted: bool
) -> bool:
    """Whether writing `digest` after `previous` makes no new version: the same content (ADR 0049 §6). A copy
    of a work item's output (`source_version`, S95-11) also says which version it copies and whether the work
    item was marked: the same bytes copied from another version, or copied again once the work item is
    marked, are another revision, since a row never changes."""
    if previous.digest != digest:
        return False
    return source_version is None or (previous.source_version, previous.restricted) == (
        source_version,
        restricted,
    )


async def _record(  # noqa: PLR0913 - one row, field by field, keyword-only
    session: AsyncSession,
    *,
    org_id: str,
    item: WorkItem | None,
    run: Run | None,
    name: str,
    type_: str,
    digest: str,
    size: int,
    content: Any = None,
    key: str | None = None,
    url: str | None = None,
    producer: str | None = None,
    display: ArtifactDisplay | None = None,
    head_id: str | None = None,
    provenance: dict[str, Any] | None = None,
    restricted: bool = False,
    source_version: int | None = None,
    new_version: bool = False,
) -> ArtifactRecord:
    entry = artifact_type(type_)
    produced_by = run.id if run is not None else producer
    if produced_by is None:
        raise ValueError(f"artifact `{name}`: a revision names its producer")
    if (item is None) == (head_id is None):
        raise ValueError(f"artifact `{name}`: held by a work item or by a person's head, one of the two")
    if key is None and isinstance(content, float) and content.is_integer():
        content = _as_the_database_keeps(session, content)
        data = inline_bytes(content)
        digest, size = artifact_digest(data), len(data)
    for _ in range(_ROUNDS):
        previous = await _latest_held(session, item=item, head_id=head_id, name=name)
        # A person's text written as a document, then as a diagram, is two versions (S95-15): one is drawn.
        typed = item is not None or (previous is not None and previous.type == type_)
        if (
            not new_version
            and previous is not None
            and typed
            and is_same_revision(previous, digest, source_version, restricted)
        ):
            return previous
        row = ArtifactRecord(
            org_id=org_id,
            work_item_id=item.id if item is not None else None,
            head_id=head_id,
            name=name,
            version=(previous.version + 1) if previous else 1,
            type=type_,
            kind=str(entry.kind),
            media_type=entry.media_type,
            digest=digest,
            size=size,
            content=content,
            storage_key=key,
            storage_url=url,
            run_id=produced_by,
            stage=run.stage_role if run is not None else None,
            attempt=run.attempt if run is not None else None,
            agent_slug=run.agent_slug if run is not None else None,
            agent_version=run.agent_version if run is not None else None,
            display=display.model_dump(mode="json", exclude_none=True) if display is not None else None,
            provenance=provenance,
            restricted=restricted,
            source_version=source_version,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        except IntegrityError:
            continue
        return row
    raise RuntimeError(f"artifact `{name}`: could not take a version after {_ROUNDS} attempts")


def _as_the_database_keeps(session: AsyncSession, number: float) -> float | int:
    """A value that is one whole number, as the database gives it back, for the digest to be taken of that:
    SQLite's numeric affinity keeps `132.0` as `132`, and PostgreSQL's `jsonb` has no `-0.0`."""
    if session.get_bind().dialect.name == "sqlite" and abs(number) < 2**63:
        return int(number)
    return number or 0.0


def _is_recorded_as(row: ArtifactRecord, value: Any) -> bool:
    """A document's value is this revision: as written, parsed, or converted to its type (ADR 0129 §10)."""
    if row.content in _as_recorded(value):
        return True
    display = display_of(row)
    if display is None or display.type not in CHECKED_TYPES:
        return False
    try:
        return bool(coerce_value(display, value) == row.content)
    except ValueError:
        return False


def value_for_receipt(row: ArtifactRecord, documents: dict[str, Any]) -> Any:
    """The value a *read* receipt hashes: as the step wrote it, the form its *produced* receipt hashed,
    when converting it gave this revision (ADR 0129 §10); otherwise what the revision holds."""
    if row.name in documents and _is_recorded_as(row, documents[row.name]):
        return documents[row.name]
    return row.content


def _as_recorded(value: Any) -> list[Any]:
    """A document's value as an inline revision may hold it: as written, or parsed when declared `json`."""
    return [value, _parsed(value)]


def declared_displays(run: Run) -> dict[str, ArtifactDisplay]:
    """What the run's workflow declares of its outputs, as the stage input carried it (ADR 0129)."""
    raw = ((run.stage_input or {}).get("transition") or {}).get("artifact_displays") or {}
    return {name: ArtifactDisplay.model_validate(value) for name, value in raw.items()}


def display_of(row: ArtifactRecord) -> ArtifactDisplay | None:
    """How a revision is shown: its snapshot, or what its name means when it predates ADR 0129 (§9)."""
    if row.display:
        return ArtifactDisplay.model_validate(row.display)
    return resolve_display(row.name)


def _parsed(raw: Any) -> Any:
    """Text that parses as JSON is the document it spells; anything else is kept as it is."""
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return raw
    return raw


async def record_inline_outputs(
    session: AsyncSession,
    *,
    org_id: str,
    item: WorkItem,
    run: Run,
    outputs: dict[str, Any],
    types: dict[str, str] | None = None,
) -> list[ArtifactRecord]:
    """One artifact revision per present output of a step, typed by its declaration or its value.

    A declared inline type (`markdown`, `json`) is kept; a list declared `markdown` is JSON. Text
    declared `json` that parses is the document it spells, not a JSON string: a model often answers
    JSON as text, `output_schema` validates it parsed, and the next step reads `<name>.json` (S38-13).

    A `level`, a `metric` or a `keyvalue` is converted to what it is, and snapshots how it is shown; one
    that cannot be converted (an agent the runner does not supervise) keeps its plain type, without a
    display, rather than being lost (ADR 0129 §10)."""
    recorded: list[ArtifactRecord] = []
    displays = declared_displays(run)
    for name, raw in outputs.items():
        if not _present(raw):
            continue
        if not _NAME.fullmatch(name):
            log.warning("artifact name refused", work_item=item.tracker_key, name=name)
            continue
        if name in RESERVED_ARTIFACT_NAMES:
            # The diff is what the SCM says, not what an agent writes (ADR 0129 §7).
            log.warning("output under a reserved name not recorded", work_item=item.tracker_key, name=name)
            continue
        declared = (types or {}).get(name)
        if declared in ARTIFACT_TYPES and not ARTIFACT_TYPES[declared].inline:
            # A file-typed output is the file the agent wrote in `.tranibor/outputs/` (ADR 0049); an
            # inline value under its name (often the file's path) would become its latest revision
            # and hide the file.
            log.warning("inline value of a file output not recorded", work_item=item.tracker_key, name=name)
            continue
        display = displays.get(name) or resolve_display(name)
        if display is None and declared in CHECKED_TYPES:
            display = ArtifactDisplay(type=declared)
        checked: str | None = None
        value = raw
        if display is not None and display.type in CHECKED_TYPES:
            try:
                value = coerce_value(display, raw)
                checked = display.type
            except ValueError as error:
                log.warning(
                    "typed output off its type", work_item=item.tracker_key, name=name, why=str(error)
                )
                display = None
        if checked is not None:
            type_ = checked
        else:
            value = _parsed(raw) if declared == "json" else raw
            type_ = declared if declared in {"markdown", "json"} else type_of_value(value)
            if type_ == "markdown" and not isinstance(value, str):
                type_ = "json"
        if display is not None:
            display = display.model_copy(update={"type": type_})
        data = inline_bytes(value)
        recorded.append(
            await _record(
                session,
                org_id=org_id,
                item=item,
                run=run,
                name=name,
                type_=type_,
                digest=artifact_digest(data),
                size=len(data),
                content=value,
                display=display,
            )
        )
    return recorded


async def record_entry(
    session: AsyncSession, *, org_id: str, item: WorkItem, run: Run, name: str, content: Any
) -> ArtifactRecord:
    """One more inline JSON revision of an output of the work item, whatever the latest holds: an entry of a
    journal the run writes as it goes (a recipe's trace, ADR 0341 §1), each call its own version, two equal
    calls two versions."""
    data = inline_bytes(content)
    return await _record(
        session,
        org_id=org_id,
        item=item,
        run=run,
        name=name,
        type_="json",
        digest=artifact_digest(data),
        size=len(data),
        content=content,
        new_version=True,
    )


async def record_diff(
    session: AsyncSession,
    *,
    org_id: str,
    item: WorkItem,
    run: Run,
    diff: UnifiedDiff,
) -> ArtifactRecord:
    """The branch's diff as an artifact: a new revision only when the branch changed (ADR 0129 §7)."""
    data = inline_bytes(diff.text)
    declared = declared_displays(run).get(DIFF_ARTIFACT) or resolve_display(DIFF_ARTIFACT)
    shown = declared if declared is not None else ArtifactDisplay()
    return await _record(
        session,
        org_id=org_id,
        item=item,
        run=run,
        name=DIFF_ARTIFACT,
        type_=DIFF_ARTIFACT,
        digest=artifact_digest(data),
        size=len(data),
        content=diff.text,
        display=shown.model_copy(
            update={
                "type": DIFF_ARTIFACT,
                "diff": ArtifactDiffStat(
                    files=diff.files,
                    additions=diff.additions,
                    deletions=diff.deletions,
                    truncated=diff.truncated,
                    withheld=diff.withheld,
                ),
            }
        ),
    )


async def store_file(
    session: AsyncSession,
    store: ObjectStore,
    *,
    org_id: str,
    item: WorkItem,
    run: Run,
    name: str,
    type_: str,
    data: bytes,
) -> ArtifactRecord:
    """Writes a file artifact to the object store, then records it. Same bytes, same version."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"artifact name `{name}` refused: {ARTIFACT_NAME_PATTERN}")
    if name in RESERVED_ARTIFACT_NAMES:
        raise ValueError(f"artifact name `{name}` refused: it is measured by the platform")
    entry = artifact_type(type_)
    digest = artifact_digest(data)
    previous = await latest(session, item.id, name)
    if previous is not None and previous.digest == digest:
        return previous
    key = storage_key(org_id, item.id, name, digest)
    url = await store.put(key, data, entry.media_type)
    declared = declared_displays(run).get(name)
    return await _record(
        session,
        org_id=org_id,
        item=item,
        run=run,
        name=name,
        type_=type_,
        digest=digest,
        size=len(data),
        key=key,
        url=url,
        display=declared.model_copy(update={"type": type_}) if declared is not None else None,
    )


#: The producer of a file a caller sent with its message (ADR 0078 §6): `a2a:<task id>`, not a run.
SENT_BY_A2A = "a2a:"


#: The producer of a file a person handed to the work item (ADR 0201 §2): `person:<user id>`.
SENT_BY_PERSON = "person:"


def handed(row: ArtifactRecord) -> Literal["person", "a2a"] | None:
    """Who handed this revision to the work item: a person, an application, or no one (a step's output)."""
    if row.run_id.startswith(SENT_BY_PERSON):
        return "person"
    if row.run_id.startswith(SENT_BY_A2A):
        return "a2a"
    return None


def sent_by_caller(row: ArtifactRecord) -> bool:
    """An input artefact a caller sent, as opposed to an output a step produced."""
    return handed(row) is not None


@dataclass(frozen=True, slots=True)
class StoredInput:
    """A file a caller sent, already in the object store, waiting for its work item's row."""

    name: str
    type: str
    digest: str
    size: int
    key: str
    url: str


async def put_input_file(
    store: ObjectStore, *, org_id: str, work_item_id: str, name: str, type_: str, data: bytes
) -> StoredInput:
    """Writes a file a caller sent with its A2A message to the object store (ADR 0078 §6).

    Done before the work item exists, under the id it will have: a store that fails then leaves
    no work item behind, and content addressing makes a retry write the same object.
    """
    if not _NAME.fullmatch(name):
        raise ValueError(f"artifact name `{name}` refused: {ARTIFACT_NAME_PATTERN}")
    entry = artifact_type(type_)
    digest = artifact_digest(data)
    key = storage_key(org_id, work_item_id, name, digest)
    url = await store.put(key, data, entry.media_type)
    return StoredInput(name=name, type=type_, digest=digest, size=len(data), key=key, url=url)


async def record_input_file(
    session: AsyncSession, *, org_id: str, item: WorkItem, stored: StoredInput, person: str | None = None
) -> ArtifactRecord:
    """The input artefact of a file a caller sent: stored like a step's file, produced by no run.

    Its producer is `a2a:<work item id>`, or `person:<user id>` when `person` names who handed it
    (ADR 0201 §2); a step reads it by declaring its name in `inputs`.
    """
    return await _record(
        session,
        org_id=org_id,
        item=item,
        run=None,
        producer=f"{SENT_BY_PERSON}{person}" if person is not None else f"{SENT_BY_A2A}{item.id}",
        name=stored.name,
        type_=stored.type,
        digest=stored.digest,
        size=stored.size,
        key=stored.key,
        url=stored.url,
    )


#: The producer of a note an assistant saved to a work item (S63-62): `assistant:<conversation id>`.
SAVED_BY_ASSISTANT = "assistant:"


async def record_note(
    session: AsyncSession,
    store: ObjectStore,
    *,
    org_id: str,
    item: WorkItem,
    conversation_id: str,
    name: str,
    data: bytes,
) -> ArtifactRecord:
    """A markdown note saved to the work item as an artefact of its own, produced by no step and handed by
    no one: the object store first, then the row. Same bytes, same version."""
    stored = await put_input_file(
        store, org_id=org_id, work_item_id=item.id, name=name, type_="markdown", data=data
    )
    return await _record(
        session,
        org_id=org_id,
        item=item,
        run=None,
        producer=f"{SAVED_BY_ASSISTANT}{conversation_id}",
        name=stored.name,
        type_=stored.type,
        digest=stored.digest,
        size=stored.size,
        key=stored.key,
        url=stored.url,
    )


#: The producer of a note the interpreter leaves on a work item (`record_held_note`): no step wrote it.
HELD_BY_INTERPRETER = "interpreter:held:"


async def record_held_note(
    session: AsyncSession, *, org_id: str, item: WorkItem, name: str, text: str, transition: str
) -> ArtifactRecord:
    """A markdown note the interpreter leaves on a work item whose failed step holds it where it started
    (tranibor#2808), inline, produced by no step. Same text, same version: a replayed activity adds none."""
    data = inline_bytes(text)
    return await _record(
        session,
        org_id=org_id,
        item=item,
        run=None,
        producer=f"{HELD_BY_INTERPRETER}{transition}"[:200],
        name=name,
        type_="markdown",
        digest=artifact_digest(data),
        size=len(data),
        content=text,
    )


async def record_for_head(  # noqa: PLR0913 - one row, field by field, keyword-only
    session: AsyncSession,
    *,
    org_id: str,
    head_id: str,
    name: str,
    type_: str,
    digest: str,
    size: int,
    producer: str,
    content: Any = None,
    key: str | None = None,
    url: str | None = None,
    provenance: dict[str, Any] | None = None,
    restricted: bool = False,
    source_version: int | None = None,
    new_version: bool = False,
) -> ArtifactRecord:
    """A revision of a person's output (ADR 0295 §2), by the rules of any revision: the same content as the
    head's latest makes no new version (unless `new_version`: a make whose recipe changed, ADR 0334 §6), a
    different one makes the next, and the row never changes. A file's
    bytes are already in the object store under `key`; an inline value is `content`. `provenance` and
    `restricted` are what the revision records of where it comes from (ADR 0295 §10): kept on a new row,
    ignored when the content is the latest revision's, whose own are the ones taken when it was written.
    `source_version` is the version of a work item's output the revision copies (S95-11).

    Called by `services.person_artifacts` only, which checks the name, the type and the bounds first. The
    revision snapshots that it is shown as its type: what a well-known name means on a ticket (ADR 0129 §9)
    says nothing of a person's output."""
    return await _record(
        session,
        org_id=org_id,
        item=None,
        head_id=head_id,
        run=None,
        producer=producer,
        name=name,
        type_=type_,
        digest=digest,
        size=size,
        content=content,
        key=key,
        url=url,
        display=ArtifactDisplay(type=type_),
        provenance=provenance,
        restricted=restricted,
        source_version=source_version,
        new_version=new_version,
    )


async def read_content(store: ObjectStore, row: ArtifactRecord) -> bytes:
    """The bytes of a revision, after checking they still hash to its digest."""
    data = await store.get(row.storage_key) if row.storage_key else inline_bytes(row.content)
    found = artifact_digest(data)
    if found != row.digest:
        log.error(
            "artifact digest mismatch",
            work_item_id=row.work_item_id,
            name=row.name,
            version=row.version,
            recorded=row.digest,
            found=found,
        )
        raise ArtifactCorruptedError(
            f"artifact `{row.name}` v{row.version}: its content no longer matches its digest "
            f"(recorded {row.digest}, found {found}) — it is not served"
        )
    return data


async def content_or_conflict(store: ObjectStore, row: ArtifactRecord) -> bytes:
    """The bytes of a revision for a route to serve, their digest checked again: content altered behind the
    platform, or that the object store does not give back, is refused (409), never served."""
    try:
        return await read_content(store, row)
    except ArtifactCorruptedError as exc:
        raise conflict(str(exc)) from exc
    except ObjectStoreError as exc:
        raise conflict(
            f"artifact `{row.name}` v{row.version} cannot be read from the object store: {exc}"
        ) from exc


def content_headers(row: ArtifactRecord, *, download: bool = False) -> dict[str, str]:
    """What a revision's bytes are served with, whoever holds it: its file name, its digest, and a sandbox."""
    disposition = "attachment" if download else "inline"
    return {
        "Content-Disposition": f'{disposition}; filename="{filename_of(row)}"',
        "ETag": f'"{row.digest}"',
        header("Digest"): row.digest,
        "X-Content-Type-Options": "nosniff",
        # An HTML or SVG artifact is an agent's content: it must never run as the console's page, and no
        # site frames it for a signed-in person (the console shows the bytes it fetched, never this address).
        "Content-Security-Policy": (
            "sandbox; default-src 'none'; img-src 'self' data:; media-src 'self'; frame-ancestors 'none'"
        ),
    }


def _checked_value(row: ArtifactRecord, display: ArtifactDisplay) -> str | int | float | None:
    """A `level` or `metric` for the list, after the check any read makes (ADR 0049 §5, ADR 0129 §11)."""
    if row.storage_key is not None or artifact_digest(inline_bytes(row.content)) != row.digest:
        return None
    try:
        value = coerce_value(display, row.content)
    except ValueError:
        return None
    return value if isinstance(value, str | int | float) else None


def to_contract(row: ArtifactRecord) -> Artifact:
    display = display_of(row)
    value: str | int | float | None = None
    if display is not None and display.type in VALUE_TYPES:
        value = _checked_value(row, display)
        if value is None:
            display = None  # it cannot be drawn as what it should be: its bytes are read, or refused
    return Artifact.model_validate(
        {
            "name": row.name,
            "type": row.type,
            "kind": row.kind,
            "media_type": row.media_type,
            "version": row.version,
            "digest": row.digest,
            "size": row.size,
            "produced_by": ArtifactProducer(
                run_id=row.run_id,
                stage=row.stage,
                attempt=row.attempt,
                agent=row.agent_slug,
                agent_version=row.agent_version,
            ),
            "storage_url": row.storage_url,
            "created_at": row.created_at,
            "display": display,
            "value": value,
            "handed_by": handed(row),
            "provenance": row.provenance,
            "restricted": bool(row.restricted),
            "checks": _checks_of(row),
        }
    )


def _checks_of(row: ArtifactRecord) -> RenderCheck | None:
    """What the revision showed in its render check (S97-04); a stored document that no longer reads as one
    is said as nothing, never as a failed read of the revision."""
    if row.checks is None:
        return None
    try:
        return RenderCheck.model_validate(row.checks)
    except ValueError:
        log.warning("artifact.checks_unreadable", artifact=row.id)
        return None


async def artifacts_of(session: AsyncSession, work_item_id: str) -> list[ArtifactRecord]:
    """Every revision of every artifact of a work item, by name then version."""
    return list(
        (
            await session.execute(
                select(ArtifactRecord)
                .where(ArtifactRecord.work_item_id == work_item_id)
                .order_by(ArtifactRecord.name, ArtifactRecord.version)
            )
        )
        .scalars()
        .all()
    )


#: How many fan-out parents `holds_handed` follows; past them it answers as if one held a file.
MAX_PARENTS = 5


async def holds_handed(session: AsyncSession, item: WorkItem) -> bool:
    """Whether a person or an application handed any file, in any version still kept, to the work item or to
    one it was fanned out from: a child's title and fields come from what its parent's steps wrote, which
    may be the file (S17, ADR 0199). The parent is the one `initiated_by` names, in the same project."""
    sent = [ArtifactRecord.run_id.startswith(by, autoescape=True) for by in (SENT_BY_PERSON, SENT_BY_A2A)]
    held_by, started_by = item.id, item.initiated_by
    for _ in range(MAX_PARENTS + 1):
        file = select(ArtifactRecord.id).where(ArtifactRecord.work_item_id == held_by, or_(*sent)).limit(1)
        if (await session.execute(file)).first() is not None:
            return True
        kind, _, key = (started_by or "").partition(":")
        if kind != "work_item" or not key:
            return False
        parent = select(WorkItem.id, WorkItem.initiated_by).where(
            WorkItem.project_id == item.project_id, WorkItem.tracker_key == key
        )
        found = (await session.execute(parent)).one_or_none()
        if found is None:
            return False
        held_by, started_by = found
    return True


async def handed_artifacts(session: AsyncSession, work_item_id: str) -> list[ArtifactRecord]:
    """The latest revision of each name a person or an application handed to the work item, by name."""
    latest_of: dict[str, ArtifactRecord] = {}
    for row in await artifacts_of(session, work_item_id):  # by name then version: the last one wins
        if sent_by_caller(row):
            latest_of[row.name] = row
    return list(latest_of.values())


def filename_of(row: ArtifactRecord) -> str:
    """The file name a revision is downloaded and mounted under: its name, with its type's extension."""
    return app_cards.file_name(row.name, row.type)


async def revision(session: AsyncSession, work_item_id: str, ref: str) -> ArtifactRecord:
    """`name` is the latest revision, `name@3` the third; an artifact name never holds `@`."""
    name, _, version = ref.partition("@")
    query = select(ArtifactRecord).where(
        ArtifactRecord.work_item_id == work_item_id, ArtifactRecord.name == name
    )
    if version:
        if not version.isdigit():
            raise not_found("Artifact", ref)
        query = query.where(ArtifactRecord.version == int(version))
    row = (await session.execute(query.order_by(ArtifactRecord.version.desc()).limit(1))).scalar_one_or_none()
    if row is None:
        raise not_found("Artifact", ref)
    return row
