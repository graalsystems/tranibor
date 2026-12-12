# SPDX-License-Identifier: Apache-2.0
"""An external knowledge index in memory (ADR 0005, ADR 0291), scripted by tests and demos.

It applies the contract's semantics for real, so that what a later story tests against it holds
against Ecphoria too:

- visibility: an ACL of `None` is visible to everyone; a list is visible to a caller whose principals
  intersect it (exact, case-sensitive comparison); `[]` is visible to nobody. A caller with no
  principals therefore sees the unrestricted documents only;
- a document the caller may not see is answered like an absent one (`read` returns `None`);
- facet filters (`sources`, `containers`, `langs`, `labels` match any value of the list; a date filter
  is inclusive and excludes a document with no `modified_at`; `path_prefix`), `k` clamped to 1..20,
  sections by heading trail, a `read` of a section, and stats over every document.

Scoring is a deterministic lexical count: enough to rank, nothing more.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from ..knowledge_index.base import (
    MAX_K,
    IndexDocument,
    IndexFilters,
    IndexHit,
    IndexSearch,
    IndexStats,
    IndexUnavailableError,
)

_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_WORD = re.compile(r"\w+", re.UNICODE)
_EXCERPT_CHARS = 600
_OPERATIONS = ("search", "read", "stats", "health")


@dataclass
class _Section:
    trail: str
    ordinal: int
    text: str


@dataclass
class _Document:
    path: str
    markdown: str
    acl: list[str] | None
    facets: dict[str, Any]
    sections: list[_Section] = field(default_factory=list)

    @property
    def title(self) -> str | None:
        first = self.sections[0].trail.split(" > ")[0] if self.sections else ""
        return self.facets.get("title") or first or None

    def modified_at(self) -> datetime | None:
        value = self.facets.get("modified_at")
        if isinstance(value, datetime):
            return value
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00")) if value else None
        except ValueError:
            return None


def visible(acl: Sequence[str] | None, principals: Sequence[str]) -> bool:
    """The contract's rule: `acl is None` or `acl ∩ principals ≠ ∅`. `[]` is nobody."""
    return acl is None or bool(set(acl) & set(principals))


def split_sections(markdown: str) -> list[_Section]:
    """Sections by heading trail (`A > B`), in document order; text before any heading has an empty trail."""
    sections: list[_Section] = []
    trail: list[tuple[int, str]] = []
    current_trail = ""
    lines: list[str] = []

    def flush() -> None:
        text = "\n".join(lines).strip()
        if text or current_trail:
            sections.append(_Section(current_trail, len(sections), text))

    for line in markdown.splitlines():
        match = _HEADING.match(line)
        if match is None:
            lines.append(line)
            continue
        flush()
        level = len(match.group(1))
        trail = [(lv, name) for lv, name in trail if lv < level] + [(level, match.group(2))]
        current_trail = " > ".join(name for _, name in trail)
        lines = []
    flush()
    return sections


class FakeKnowledgeIndex:
    """Implements `KnowledgeIndexAdapter`. `put` and `delete` are the staging an indexing system would do."""

    def __init__(self, *, clock: Callable[[], datetime] | None = None) -> None:
        self._documents: dict[str, dict[str, _Document]] = {}
        self._clock = clock or (lambda: datetime.now(UTC))
        self._last_ingest: dict[str, datetime] = {}
        self._failures: list[tuple[str | None, Exception]] = []
        #: every call, for assertions: (operation, project, principals or None)
        self.calls: list[tuple[str, str, tuple[str, ...] | None]] = []
        self.closed = False
        self.healthy = True

    # -- staging ----------------------------------------------------------------------------------

    def put(
        self,
        project: str,
        path: str,
        markdown: str,
        *,
        acl: Sequence[str] | None = None,
        facets: Mapping[str, Any] | None = None,
    ) -> None:
        """Index (or replace) a document. `acl=None` is unrestricted, `[]` is visible to nobody."""
        document = _Document(
            path, markdown, None if acl is None else list(acl), dict(facets or {}), split_sections(markdown)
        )
        self._documents.setdefault(project, {})[path] = document
        self._last_ingest[project] = self._clock()

    def delete(self, project: str, path: str) -> None:
        self._documents.get(project, {}).pop(path, None)

    def clear(self) -> None:
        """Forget every document, scripted failure and recorded call."""
        self._documents.clear()
        self._last_ingest.clear()
        self._failures.clear()
        self.calls.clear()
        self.healthy = True

    def fail_next(
        self, error: Exception | None = None, *, operation: str | None = None, times: int = 1
    ) -> None:
        """The next `times` calls (of `operation`, any when `None`) raise `error`
        (an `IndexUnavailableError` by default)."""
        if operation is not None and operation not in _OPERATIONS:
            raise ValueError(f"unknown operation {operation!r}: one of {_OPERATIONS}")
        self._failures += [(operation, error or IndexUnavailableError("[knowledge-index] scripted"))] * times

    def _maybe_fail(self, operation: str) -> None:
        for index, (wanted, error) in enumerate(self._failures):
            if wanted in (None, operation):
                del self._failures[index]
                raise error

    # -- the port ---------------------------------------------------------------------------------

    async def search(
        self,
        *,
        project: str,
        query: str,
        k: int,
        principals: Sequence[str],
        filters: IndexFilters,
    ) -> IndexSearch:
        self.calls.append(("search", project, tuple(principals)))
        self._maybe_fail("search")
        terms = _WORD.findall(query.lower())
        scored: list[tuple[float, str, int, _Document, _Section]] = []
        for document in self._documents.get(project, {}).values():
            if not visible(document.acl, principals) or not _matches(document, filters):
                continue
            for section in document.sections:
                counts = Counter(_WORD.findall(f"{section.trail} {section.text}".lower()))
                score = float(sum(counts[term] for term in terms))
                if score > 0:
                    scored.append((score, document.path, section.ordinal, document, section))
        scored.sort(key=lambda row: (-row[0], row[1], row[2]))
        hits = tuple(
            IndexHit(
                path=document.path,
                section=section.trail,
                ordinal=section.ordinal,
                excerpt=section.text[:_EXCERPT_CHARS],
                score=score,
                title=document.title,
                url=document.facets.get("url"),
                source=document.facets.get("source"),
                container=document.facets.get("container"),
                modified_at=document.modified_at(),
            )
            for score, _, _, document, section in scored[: max(1, min(int(k), MAX_K))]
        )
        return IndexSearch(mode="lexical", hits=hits)

    async def read(
        self,
        *,
        project: str,
        path: str,
        section: str | None,
        principals: Sequence[str],
        filters: IndexFilters | None = None,
    ) -> IndexDocument | None:
        self.calls.append(("read", project, tuple(principals)))
        self._maybe_fail("read")
        document = self._documents.get(project, {}).get(path)
        if document is None or not visible(document.acl, principals):
            return None
        if filters is not None and not _matches(document, filters):
            return None  # outside the base's scope: absent, like an invisible one
        trails = tuple(s.trail for s in document.sections)
        if section is None:
            markdown = document.markdown
        else:
            chosen = [s for s in document.sections if s.trail == section]
            if not chosen:
                return None
            markdown = "\n\n".join(s.text for s in chosen)
        return IndexDocument(
            path=path,
            title=document.title,
            url=document.facets.get("url"),
            markdown=markdown,
            sections=trails,
        )

    async def stats(self, *, project: str) -> IndexStats:
        self.calls.append(("stats", project, None))
        self._maybe_fail("stats")
        documents = list(self._documents.get(project, {}).values())
        by_source = Counter(d.facets["source"] for d in documents if d.facets.get("source"))
        by_container = Counter(d.facets["container"] for d in documents if d.facets.get("container"))
        return IndexStats(
            documents=len(documents),
            sections=sum(len(d.sections) for d in documents),
            restricted=sum(1 for d in documents if d.acl is not None),
            by_source=dict(by_source),
            by_container=dict(by_container.most_common(50)),
            last_ingest_at=self._last_ingest.get(project),
        )

    async def health(self) -> bool:
        self.calls.append(("health", "", None))
        self._maybe_fail("health")
        return self.healthy

    async def aclose(self) -> None:
        self.closed = True


#: The one index every `knowledge-index` built under `TRANIBOR_FAKES` shares, like the other fakes'
#: singletons: a test stages documents on it, and the adapter the platform builds reads them.
FAKE_KNOWLEDGE_INDEX = FakeKnowledgeIndex()


def fake_knowledge_index() -> FakeKnowledgeIndex:
    return FAKE_KNOWLEDGE_INDEX


def _matches(document: _Document, filters: IndexFilters) -> bool:
    facets = document.facets
    if filters.sources and facets.get("source") not in filters.sources:
        return False
    if filters.containers and facets.get("container") not in filters.containers:
        return False
    if filters.langs and facets.get("lang") not in filters.langs:
        return False
    if filters.labels and not set(filters.labels) & set(facets.get("labels") or ()):
        return False
    if filters.path_prefix and not document.path.startswith(filters.path_prefix):
        return False
    modified = document.modified_at()
    if filters.modified_after is not None and (modified is None or modified < filters.modified_after):
        return False
    return not (
        filters.modified_before is not None and (modified is None or modified > filters.modified_before)
    )
