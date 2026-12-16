# SPDX-License-Identifier: Apache-2.0
"""An Office file is an export of a Markdown revision (S95-03, ADR 0295 §4; the renderer is ADR 0293's).

The artifact is its source: the revision is the Markdown the assistant wrote. A pptx, a docx or an xlsx is
laid out from it on demand, in a child process (`documents.render_in_child`: nothing fetched, never a
formula), and `md` is the source itself. An export is a pure function of the revision's digest, the format,
the title, the theme's accent and the organisation's template, when an extension provides one
(`extensions.declare_export_template_provider`, S95-17).

It is NEVER stored: no row, no object in the store. What was rendered stays in this process's memory for a
short while (`ExportCache`: bounded by its total bytes, each entry by its age), so that the preview and the
download that follows it lay the file out once. The object store has no listing and the accent is part of
the key: a stored export could not be enumerated when its artifact is erased, and an erased artifact leaves
no bytes behind. The route asks who reads the revision BEFORE it looks here, and each replica has its own
cache: a miss costs one child process.

A revision is exported the same way whoever holds it (S95-13): a person's (`routers.person_artifacts`, the
owner alone) and a work item's (`routers.workitems`, under the project's rights) both answer with `download`,
so there is one type check, one digest check, one cache and one set of headers.
"""

from __future__ import annotations

import hashlib
import inspect
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final
from urllib.parse import quote

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore
from tranibor_contracts import ARTIFACT_TYPES

from ..config import get_settings
from ..db.models import ArtifactRecord, Organization
from ..documents.errors import DocumentError
from ..documents.render import TEMPLATED, render_in_child
from ..errors import unprocessable
from ..extensions import export_template_provider
from ..logging import get_logger
from ..theme import effective_tokens, resolve_theme
from .artifacts import content_headers, content_or_conflict

log = get_logger("tranibor.artifacts.exports")

#: The formats a Markdown revision is exported to.
FORMATS: Final = ("pptx", "docx", "xlsx", "md")
#: The format a layout is previewed and downloaded as when none is named; a revision without a layout is a
#: document. A page or a diagram has no Office file: its export is its source (ADR 0301 point 12).
DEFAULT_FORMAT: Final = {
    "slides": "pptx",
    "document": "docx",
    "sheet": "xlsx",
    "page": "md",
    "diagram": "md",
}
#: Part of the cache's key: raised when `documents/` lays the same Markdown out differently, so that a
#: replica never serves what its previous code rendered.
RENDERER_VERSION: Final = 1
#: What the cache holds at most, and for how long one export is served from it.
CACHE_MAX_BYTES: Final = 64 * 1024 * 1024
CACHE_TTL_S: Final = 600.0

Key = tuple[str, str, str, str, str, int]


class ExportCache:
    """Rendered exports, in memory: the least recently served goes first once the total passes `max_bytes`,
    and none is served past `ttl_s`. An export larger than the whole cache is not kept."""

    def __init__(
        self,
        max_bytes: int = CACHE_MAX_BYTES,
        ttl_s: float = CACHE_TTL_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_bytes = max_bytes
        self.ttl_s = ttl_s
        self._clock = clock
        self._held: OrderedDict[Key, tuple[float, bytes]] = OrderedDict()
        self._bytes = 0

    def __len__(self) -> int:
        return len(self._held)

    @property
    def size(self) -> int:
        return self._bytes

    def get(self, key: Key) -> bytes | None:
        held = self._held.get(key)
        if held is None:
            return None
        rendered_at, data = held
        if self._clock() - rendered_at > self.ttl_s:
            self._drop(key)
            return None
        self._held.move_to_end(key)
        return data

    def put(self, key: Key, data: bytes) -> None:
        if key in self._held:
            self._drop(key)
        if len(data) > self.max_bytes:
            return
        self._held[key] = (self._clock(), data)
        self._bytes += len(data)
        while self._bytes > self.max_bytes:
            self._drop(next(iter(self._held)))

    def clear(self) -> None:
        self._held.clear()
        self._bytes = 0

    def _drop(self, key: Key) -> None:
        _, data = self._held.pop(key)
        self._bytes -= len(data)


#: This process's exports. A test empties it (`clear`) to see a render again.
CACHE: Final = ExportCache()


def format_for(layout: str | None, asked: str | None = None) -> str:
    """The format asked for, or the layout's own."""
    return asked or DEFAULT_FORMAT.get(layout or "", "docx")


def media_type_of(format_: str) -> str:
    if format_ == "md":
        return "text/markdown; charset=utf-8"
    return ARTIFACT_TYPES[format_].media_type


def title_of(row: ArtifactRecord) -> str:
    """What a work item's revision is exported under, as the title of the file and as its name before the
    format: the artifact's name, without the extension of its own type (`notes.md` gives `notes.docx`)."""
    extension = ARTIFACT_TYPES[row.type].extension if row.type in ARTIFACT_TYPES else ""
    if extension and row.name.lower().endswith(f".{extension}"):
        return row.name[: -len(extension) - 1]
    return row.name


async def accent_of(session: AsyncSession, org_id: str) -> str:
    """The action colour of the organisation's console theme (ADR 0064), on paper: its light mode."""
    organisation = await session.get(Organization, org_id)
    theme, _ = await resolve_theme(session, organisation.slug if organisation else None)
    return str(effective_tokens(theme, "light")["primary"]).lstrip("#").upper()


async def template_of(session: AsyncSession, org_id: str, format_: str) -> bytes | None:
    """The organisation's own template for this format, or None: the platform's plain design. A provider that
    fails costs the design, never the export."""
    provider = export_template_provider()
    if provider is None or f".{format_}" not in TEMPLATED:
        return None
    organisation = await session.get(Organization, org_id)
    if organisation is None:
        return None
    try:
        found = provider(session, organisation.slug, format_)
        if inspect.isawaitable(found):
            found = await found
    except Exception as failure:
        log.error("export template not provided", org=organisation.slug, format=format_, error=str(failure))
        return None
    if found is not None and not isinstance(found, bytes):
        log.error("export template is not bytes", org=organisation.slug, format=format_)
        return None
    return found


async def export(
    markdown: str, digest: str, format_: str, *, title: str, accent: str, template: bytes | None = None
) -> bytes:
    """The revision of this `digest`, whose text is `markdown`, as a file of `format_`: from the cache when
    this process rendered it a moment ago, else laid out in a child process and kept for the next call.

    `DocumentError` (a sentence) when the content cannot be laid out in that format: a sheet without a
    table, a child process that failed or took too long. The caller has already decided that whoever asks
    may read the revision."""
    if format_ == "md":
        return markdown.encode("utf-8")
    named = hashlib.sha256(title.encode("utf-8")).hexdigest()
    dressed = hashlib.sha256(template).hexdigest() if template is not None else ""
    key: Key = (digest, format_, accent, named, dressed, RENDERER_VERSION)
    cached = CACHE.get(key)
    if cached is not None:
        return cached
    timeout_s = get_settings().knowledge_conversion_timeout_s
    extension = f".{format_}"
    try:
        data = await render_in_child(
            markdown, extension, title=title, accent=accent, timeout_s=timeout_s, template=template
        )
    except DocumentError as failure:
        if template is None:
            raise
        # The content or the template: laid out again without it, the content's own refusal is the answer.
        log.warning("export laid out without its template", format=format_, error=str(failure))
        data = await render_in_child(markdown, extension, title=title, accent=accent, timeout_s=timeout_s)
    CACHE.put(key, data)
    return data


@dataclass(frozen=True)
class Download:
    """An export as a route answers it: the bytes, their media type and the headers of a download."""

    data: bytes
    media_type: str
    headers: dict[str, str]


async def download(
    session: AsyncSession, store: ObjectStore, row: ArtifactRecord, format_: str, *, title: str
) -> Download:
    """The export of the revision `row` as a route serves it, whoever holds the revision: a person's head or
    a work item. The caller has ALREADY decided that whoever asks may read `row`; nothing here asks again.

    In this order: only a `markdown` revision is exported (422); its bytes are read and their digest checked
    again (409 for content altered behind the platform) BEFORE anything is rendered or taken from memory;
    then `export`. A content the format cannot hold is a sentence (422). Always an attachment named after
    `title` and the format, never a page of this origin (`nosniff`, the sandbox of any revision's bytes).
    """
    if row.type != "markdown":
        raise unprocessable(
            f"only a `markdown` revision is exported; this one is `{row.type}`: download its content"
        )
    markdown = (await content_or_conflict(store, row)).decode("utf-8")
    try:
        data = await export(
            markdown,
            row.digest,
            format_,
            title=title,
            accent=await accent_of(session, row.org_id),
            template=await template_of(session, row.org_id, format_),
        )
    except DocumentError as refusal:
        raise unprocessable(f"this version cannot be exported to {format_}: {refusal}") from refusal
    sandboxed = content_headers(row, download=True)
    return Download(
        data=data,
        media_type=media_type_of(format_),
        headers={
            # Never a page of this origin: an export is saved, or read by the console's own viewers.
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(f'{title}.{format_}', safe='')}",
            "X-Content-Type-Options": sandboxed["X-Content-Type-Options"],
            "Content-Security-Policy": sandboxed["Content-Security-Policy"],
        },
    )
