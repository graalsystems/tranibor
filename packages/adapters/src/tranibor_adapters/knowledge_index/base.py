# SPDX-License-Identifier: Apache-2.0
"""The shape every external knowledge index has (ADR 0291).

No dependency on the API: the API adapts these values to its own port.

Permissions are the index's: a document carries an ACL (`None` for unrestricted, a list of principals
otherwise) and the caller names the principals of the person it reads for. A document the person may not
see is answered exactly like one that does not exist (`read` returns `None`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from ..errors import AdapterError

#: The most hits one search returns: the index caps `k` there too.
MAX_K = 20


class IndexUnavailableError(AdapterError):
    """The index cannot answer now: unreachable, too slow, a server error, or its circuit is open."""


class IndexRefusedError(AdapterError):
    """The index refused the credential (401) or the role (403): the connector is mis-configured."""


@dataclass(frozen=True)
class IndexFilters:
    """What a search narrows to. An empty field does not filter."""

    sources: tuple[str, ...] = ()
    containers: tuple[str, ...] = ()
    langs: tuple[str, ...] = ()
    labels: tuple[str, ...] = ()
    modified_after: datetime | None = None
    modified_before: datetime | None = None
    path_prefix: str | None = None


@dataclass(frozen=True)
class IndexHit:
    """One section of one document, with what a citation needs."""

    path: str
    section: str
    ordinal: int
    excerpt: str
    score: float
    title: str | None = None
    url: str | None = None
    source: str | None = None
    container: str | None = None
    modified_at: datetime | None = None


@dataclass(frozen=True)
class IndexSearch:
    #: `hybrid` (lexical and vector) or `lexical`, as the index says
    mode: str
    hits: tuple[IndexHit, ...] = ()


@dataclass(frozen=True)
class IndexDocument:
    path: str
    title: str | None
    url: str | None
    markdown: str
    #: the heading trails of the document's active sections, in order
    sections: tuple[str, ...] = ()


@dataclass(frozen=True)
class IndexStats:
    documents: int = 0
    sections: int = 0
    #: documents whose ACL is not `None`
    restricted: int = 0
    by_source: Mapping[str, int] = field(default_factory=dict)
    by_container: Mapping[str, int] = field(default_factory=dict)
    last_ingest_at: datetime | None = None


class KnowledgeIndexAdapter(Protocol):
    """What the platform asks of an external index: it reads, it never writes."""

    async def search(
        self,
        *,
        project: str,
        query: str,
        k: int,
        principals: Sequence[str],
        filters: IndexFilters,
    ) -> IndexSearch: ...

    async def read(
        self,
        *,
        project: str,
        path: str,
        section: str | None,
        principals: Sequence[str],
        filters: IndexFilters | None = None,
    ) -> IndexDocument | None: ...

    async def stats(self, *, project: str) -> IndexStats: ...

    async def health(self) -> bool: ...

    async def aclose(self) -> None: ...
