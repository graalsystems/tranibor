# SPDX-License-Identifier: Apache-2.0
"""The organisation's search (OR-1204-23, ADR 0266): what the console's search box finds, kind by kind."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import Dto
from .person_artifacts import ArtifactLayout

#: The kinds the search reads, in the order the console shows them.
SearchKind = Literal[
    "project",
    "work_item",
    "artifact",
    "agent",
    "assistant",
    "workflow",
    "skill",
    "knowledge_base",
    "connector",
    "member",
]


class SearchQuery(Dto):
    """What the search box sends: in the body, never in the address, so no access log keeps what is typed."""

    #: A part of a name, a key, a title.
    q: str = Field(min_length=1, max_length=200)
    #: The most items of each kind.
    limit: int = Field(default=5, ge=1, le=20)


class SearchHit(Dto):
    """One item found: enough for the console to name it and open its page, nothing more."""

    kind: SearchKind
    #: What the item's page is addressed by: a slug, a name, an id (a work item, an artifact, a member's user
    #: id).
    key: str
    title: str
    #: A second line: a work item's key and state, an agent's description, a member's e-mail; the layout of an
    #: artifact of the caller's own, the name of who shared one with them (never an address)…
    detail: str | None = None
    #: The project the item lives in (a work item, a workflow); None for an organisation's item.
    project: str | None = None
    #: The layout of an artifact of the caller's own, for a client to name in the reader's language: `detail`
    #: alone does not tell the layout `document` from a person of that name. None for every other hit, one
    #: shared with the caller included.
    layout: ArtifactLayout | None = None


class SearchGroup(Dto):
    kind: SearchKind
    items: list[SearchHit]
    #: More items of this kind match than the limit let through.
    more: bool = False


class SearchResults(Dto):
    """The kinds the caller may read that match, each cut to the limit; a kind they may not read is absent."""

    q: str
    groups: list[SearchGroup] = Field(default_factory=list)
