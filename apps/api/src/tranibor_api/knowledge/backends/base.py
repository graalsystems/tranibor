# SPDX-License-Identifier: Apache-2.0
"""The port of a knowledge base's index (ADR 0291): what a call site asks, whoever answers.

Two backends answer it: the built-in one (the platform cuts, embeds and ranks the documents it holds,
`index.py`) and the external one (a window on an index the organisation runs, through a `knowledge-index`
connector). A call site never names either: it goes through `router`, which picks by the base's
`index_backend`.

What a backend cannot do is said by its `capabilities`, and a route that needs one refuses with a sentence
naming the reason (`router.require`), never with a failure deep inside.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from ..embeddings import Embedder
from ..index import SearchResult
from ..principals import Reader
from ..reading import Reading

BUILTIN, EXTERNAL = "builtin", "external"
#: The `mode` of a search only external bases answered.
EXTERNAL_MODE = "external"
#: The kind of the organisation connector an external base names.
CONNECTOR_KIND = "knowledge-index"


@dataclass(frozen=True, slots=True)
class Capabilities:
    """What a base of this backend can be asked to do."""

    #: documents are uploaded, attached or conversion-fed into it
    uploads: bool
    #: it syncs documents from sources (SharePoint, Confluence, web, git, MCP)
    sources: bool
    #: it can be cut and embedded again
    reindex: bool
    #: its eval set can be run
    evaluate: bool
    #: it can be distilled into a principles skill
    distill: bool


BUILTIN_CAPABILITIES = Capabilities(uploads=True, sources=True, reindex=True, evaluate=True, distill=True)
EXTERNAL_CAPABILITIES = Capabilities(
    uploads=False, sources=False, reindex=False, evaluate=False, distill=False
)

#: Why an external base cannot do each thing, said as the refusal's reason.
REASONS: dict[str, str] = {
    "uploads": "its documents live in the external index, which is fed there, not through the platform",
    "sources": "its documents live in the external index, which is fed there, not through the platform",
    "reindex": "the external index owns its own indexing",
    "evaluate": (
        "the passages an external base returns depend on the permissions of whoever asks, so one eval set "
        "would score a different corpus for each person; measure it where the index runs"
    ),
    "distill": "a principles skill would carry documents that people read through their own permissions",
}


class IndexMisconfiguredError(Exception):
    """The external index cannot be used as configured: the connector is gone or of another kind, or the
    index refused the credential or the role. For administrators: never shown to an agent as content."""

    def __init__(self, base: str, message: str):
        super().__init__(message)
        self.base = base
        self.message = message


class IndexUnavailableForReadError(Exception):
    """An external index could not be reached to read a document (a search degrades instead)."""

    def __init__(self, base: str):
        super().__init__(f"the index of the knowledge base `{base}` is not answering")
        self.base = base


@dataclass(frozen=True, slots=True)
class ReadDocument:
    """One document read, whichever backend holds it: what `knowledge_read` answers."""

    knowledge_base: str
    document_id: str
    document: str
    filename: str
    version: str
    reading: Reading
    source_url: str | None = None


class KnowledgeIndexBackend(Protocol):
    name: str
    capabilities: Capabilities

    async def search(
        self,
        session: AsyncSession,
        bases: list[Any],
        query: str,
        *,
        k: int,
        reader: Reader,
        embedder: Embedder | None,
        documents: list[str] | None,
    ) -> SearchResult: ...

    async def read(
        self, session: AsyncSession, base: Any, document_id: str, section: str | None, *, reader: Reader
    ) -> ReadDocument | None: ...

    async def stats(self, session: AsyncSession, base: Any) -> dict[str, Any]: ...


def is_external(base: Any) -> bool:
    return getattr(base, "index_backend", BUILTIN) == EXTERNAL
