# SPDX-License-Identifier: Apache-2.0
"""What a person's revision was made from (S95-05, ADR 0295 §10): the snapshot taken when it is written.

A revision an assistant writes in a discussion keeps the references of what that discussion had read by then,
and never their content: no passage, no argument, no result. `snapshot` builds it from the rows the discussion
already keeps, and adds no recording of its own:

- `knowledge.cited` (`conversation_signals`): a document a knowledge call returned, with its base. A base of
  discussion files (ADR 0237) makes it a `file`, named by its id and never by its base; any other makes it
  `knowledge`, named by its base and its document.
- `turn.source` (`conversation_steps`, ADR 0235 §6): a web page read or cited is `web`, named by its host
  alone; a work item, a run or a work item's artifact is `platform`, named by the console address and the
  title the answer's sources already show. A project's code (ADR 0300) is `platform` too, named by its
  repository and, for a file read, its path.
- `turn.step` (ADR 0235 §5): a connector's call that ended is `connector`, named by the need or connector and
  the operation its label says, never by its arguments.
- `input.images` (`discussion_images`): an image shown to the model with a message is a `file`.
- a web search is `web` without a host. Its step does not say whether the search was sent (a search refused
  after the discussion was marked still ends its step), so the reads journal (ADR 0235 §4) is asked: it holds
  a line only for a search that was booked.

Each source says whether it is restricted: a `knowledge` source whose base is restricted now (ADR 0114 reads a
mark against the bases as they are), a `connector` read as `secret` data (ADR 0373), and every read of a
project's code (ADR 0300). The revision is
`restricted` when the discussion made a restricted read (`conversation_web.read_restricted`: a restricted
passage or a marked work item, whichever marked the discussion first) or when one of its sources is
restricted. A work item marked by a restricted base makes the revision restricted without flagging a source:
its `turn.source` row does not hold the work item's id. `tainted` is the discussion's mark itself (ADR 0238
§5: a restricted read or a file read), kept inside the document: it is a fact of the discussion at the write,
like the sources, and nothing filters on it.

The list is deduplicated, in the order things were first read, and bounded: past `MAX_SOURCES` the restricted
ones are kept first and `truncated` says the list was cut.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import (
    AgentSessionEvent,
    AgentSessionRecord,
    AssistantRead,
    ConversationSource,
    KnowledgeBase,
)
from .conversation_code import CODE_SOURCES
from .conversation_signals import CITED
from .conversation_steps import JOURNAL_SOURCE, JOURNAL_STEP, WEB_SEARCHED, connector_read_of
from .conversation_web import (
    DISCUSSION_FILES_PREFIX,
    SECRET_SOURCE_READS,
    is_tainted,
    read_restricted,
)

#: How many sources one revision names, and how long a label or a reference may be.
MAX_SOURCES = 100
TEXT_CHARS = 300
IMAGES = "input.images"
#: The kinds of `turn.source` that are a read of the platform's own data.
_PLATFORM = ("work_item", "run", "artifact")
_WEB_SEARCH = "web_search"
_SEARCH = {"operation": _WEB_SEARCH}


@dataclass(frozen=True, slots=True)
class Snapshot:
    """What a revision records: the document of its references, and whether it is restricted."""

    provenance: dict[str, Any]
    restricted: bool


class _Sources:
    """The sources in the order they were first read, each once."""

    def __init__(self) -> None:
        self._found: dict[tuple[str, tuple[tuple[str, str], ...]], dict[str, Any]] = {}

    def add(self, kind: str, ref: dict[str, str], label: str, **more: Any) -> None:
        ref = {key: value[:TEXT_CHARS] for key, value in ref.items() if value}
        key = (kind, tuple(sorted(ref.items())))
        if not ref or key in self._found:
            return
        source = {"kind": kind, "ref": ref, "label": (label or kind)[:TEXT_CHARS], "restricted": False}
        source.update({name: value for name, value in more.items() if value})
        self._found[key] = source

    def drop(self, kind: str, ref: dict[str, str]) -> None:
        self._found.pop((kind, tuple(sorted(ref.items()))), None)

    def all(self) -> list[dict[str, Any]]:
        return list(self._found.values())


def _address(url: str) -> str:
    """A console address without its origin: the page it names outlives a console that moves."""
    parts = urlsplit(url)
    return f"{parts.path}?{parts.query}" if parts.query else parts.path


def _from_cited(sources: _Sources, payload: dict[str, Any]) -> None:
    document, base = str(payload.get("document_id") or ""), str(payload.get("base") or "")
    title = str(payload.get("title") or "")
    if base.startswith(DISCUSSION_FILES_PREFIX):
        sources.add("file", {"file": document}, title or "a file")
        return
    version = str(payload.get("version") or "")
    sources.add("knowledge", {"base": base, "document": document, "version": version}, title or base)


def _from_source(sources: _Sources, payload: dict[str, Any]) -> None:
    kind, url, title = payload.get("kind"), str(payload.get("url") or ""), str(payload.get("title") or "")
    if kind == "web":
        host = urlsplit(url).hostname or ""
        sources.add("web", {"host": host}, host)
    elif kind in _PLATFORM:
        # A list read has no page of its own: it is named by the words the server gave it, a catalogue key.
        named = {"url": _address(url)} if url else {"name": str(payload.get("title_key") or title)}
        sources.add(
            "platform",
            {"type": str(kind), **named},
            title,
            label_key=payload.get("title_key"),
            label_params=payload.get("params"),
        )
    elif str(payload.get("title_key") or "").startswith(CODE_SOURCES):
        # A project's code is read with the project's rights (ADR 0300): a document written from it is
        # restricted, so that sharing it beyond the project asks its owner a second confirmation, and an
        # organisation whose `artifacts.sharing` is `not_restricted` keeps it unshared.
        sources.add(
            "platform",
            {"type": "code", "name": title},
            title,
            label_key=payload.get("title_key"),
            label_params=payload.get("params"),
            restricted=True,
        )
    # Another `document`, or a `file`, is named by its `knowledge.cited` row, which holds its base and its id.


async def _searched_the_web(session: AsyncSession, record: AgentSessionRecord) -> bool:
    """Whether a web search of this discussion was booked (ADR 0235 §4): the reads journal holds its line."""
    if not record.installation_id or not record.user_id:
        return False
    booked = await session.execute(
        select(AssistantRead.id)
        .where(
            AssistantRead.installation_id == record.installation_id,
            AssistantRead.user_id == record.user_id,
            AssistantRead.conversation_id == record.id,
            AssistantRead.need == "web",
            AssistantRead.operation == _WEB_SEARCH,
        )
        .limit(1)
    )
    return booked.first() is not None


async def _image_names(session: AsyncSession, record: AgentSessionRecord, ids: set[str]) -> dict[str, str]:
    """The name the person gave each image shown to the model; one erased since has none."""
    if not ids:
        return {}
    named = await session.execute(
        select(ConversationSource.document_id, ConversationSource.filename).where(
            ConversationSource.conversation_id == record.id, ConversationSource.document_id.in_(sorted(ids))
        )
    )
    return {str(document): str(filename) for document, filename in named.tuples()}


async def _mark_restricted(
    session: AsyncSession, record: AgentSessionRecord, found: list[dict[str, Any]]
) -> None:
    """A `knowledge` source is restricted when its base is, as the base is now; a `connector` source when
    the discussion read it as `secret` data (ADR 0373), which is not taken back."""
    secret = {
        (name, operation)
        for names, operation in (record.context or {}).get(SECRET_SOURCE_READS) or []
        for name in names
    }
    for source in found:
        ref = source["ref"]
        if source["kind"] == "connector" and (ref.get("connector"), ref.get("operation")) in secret:
            source["restricted"] = True
    slugs = sorted({s["ref"].get("base", "") for s in found if s["kind"] == "knowledge"} - {""})
    if not slugs:
        return
    restricted = set(
        (
            await session.execute(
                select(KnowledgeBase.slug).where(
                    KnowledgeBase.org_id == record.org_id,
                    KnowledgeBase.slug.in_(slugs),
                    KnowledgeBase.restricted.is_(True),
                )
            )
        ).scalars()
    )
    for source in found:
        if source["kind"] == "knowledge" and source["ref"].get("base") in restricted:
            source["restricted"] = True


def _bounded(found: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """At most `MAX_SOURCES`, in the order read; when the list is cut the restricted ones are kept first, so
    that what a person is asked to confirm before sharing can still be named."""
    if len(found) <= MAX_SOURCES:
        return found, False
    first = [i for i, source in enumerate(found) if source["restricted"]]
    rest = [i for i, source in enumerate(found) if not source["restricted"]]
    kept = sorted((first + rest)[:MAX_SOURCES])
    return [found[i] for i in kept], True


async def snapshot(session: AsyncSession, record: AgentSessionRecord) -> Snapshot:
    """What a revision written now in the discussion `record` records. Read from rows already written: the
    call that writes the revision is made after the calls it follows were journaled."""
    rows = await session.execute(
        select(AgentSessionEvent.type, AgentSessionEvent.payload)
        .where(
            AgentSessionEvent.session_id == record.id,
            AgentSessionEvent.type.in_([CITED, JOURNAL_SOURCE, JOURNAL_STEP, IMAGES]),
        )
        .order_by(AgentSessionEvent.seq)
    )
    journal = [(type_, payload or {}) for type_, payload in rows.all()]
    shown = {
        str(i) for type_, payload in journal if type_ == IMAGES for i in payload.get("images") or [] if i
    }
    names = await _image_names(session, record, shown)
    sources = _Sources()
    searched = False
    for type_, payload in journal:
        if type_ == CITED:
            _from_cited(sources, payload)
        elif type_ == JOURNAL_SOURCE:
            _from_source(sources, payload)
        elif type_ == IMAGES:
            for image in payload.get("images") or []:
                sources.add("file", {"file": str(image)}, names.get(str(image)) or "an image")
        elif (read := connector_read_of(payload)) is not None:
            connector, operation = read
            sources.add(
                "connector", {"connector": connector, "operation": operation}, f"{connector} · {operation}"
            )
        elif payload.get("label_key") == WEB_SEARCHED and not searched:
            searched = True
            sources.add("web", _SEARCH, "Web search")
    if searched and not await _searched_the_web(session, record):
        sources.drop("web", _SEARCH)
    found = sources.all()
    await _mark_restricted(session, record, found)
    kept, truncated = _bounded(found)
    restricted = read_restricted(record) or any(source["restricted"] for source in found)
    return Snapshot(
        provenance={"sources": kept, "truncated": truncated, "tainted": is_tainted(record)},
        restricted=restricted,
    )
