# SPDX-License-Identifier: Apache-2.0
"""An Office file is an export of a Markdown revision (S95-03, ADR 0295 §4; the renderer is ADR 0293's).

The artifact is its source: the revision is the Markdown the assistant wrote. A pptx, a docx or an xlsx is
laid out from it on demand, in a child process (`documents.render_in_child`: nothing fetched, never a
formula), and `md` is the source itself. An export is a pure function of the revision's digest, the format,
the title and the theme's accent.

It is NEVER stored: no row, no object in the store. What was rendered stays in this process's memory for a
short while (`ExportCache`: bounded by its total bytes, each entry by its age), so that the preview and the
download that follows it lay the file out once. The object store has no listing and the accent is part of
the key: a stored export could not be enumerated when its artifact is erased, and an erased artifact leaves
no bytes behind. The route asks who reads the head BEFORE it looks here (`routers.person_artifacts`), and
each replica has its own cache: a miss costs one child process.
"""

from __future__ import annotations

import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ARTIFACT_TYPES

from ..config import get_settings
from ..db.models import Organization
from ..documents.render import render_in_child
from ..theme import effective_tokens, resolve_theme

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

Key = tuple[str, str, str, str, int]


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


async def accent_of(session: AsyncSession, org_id: str) -> str:
    """The action colour of the organisation's console theme (ADR 0064), on paper: its light mode."""
    organisation = await session.get(Organization, org_id)
    theme, _ = await resolve_theme(session, organisation.slug if organisation else None)
    return str(effective_tokens(theme, "light")["primary"]).lstrip("#").upper()


async def export(markdown: str, digest: str, format_: str, *, title: str, accent: str) -> bytes:
    """The revision of this `digest`, whose text is `markdown`, as a file of `format_`: from the cache when
    this process rendered it a moment ago, else laid out in a child process and kept for the next call.

    `DocumentError` (a sentence) when the content cannot be laid out in that format: a sheet without a
    table, a child process that failed or took too long. The caller has already decided that whoever asks
    may read the revision."""
    if format_ == "md":
        return markdown.encode("utf-8")
    key: Key = (digest, format_, accent, hashlib.sha256(title.encode("utf-8")).hexdigest(), RENDERER_VERSION)
    cached = CACHE.get(key)
    if cached is not None:
        return cached
    data = await render_in_child(
        markdown,
        f".{format_}",
        title=title,
        accent=accent,
        timeout_s=get_settings().knowledge_conversion_timeout_s,
    )
    CACHE.put(key, data)
    return data
