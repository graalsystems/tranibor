# SPDX-License-Identifier: Apache-2.0
"""What a kind of object must answer to be named with `@` (S109-06, ADR 0362 §8 to §10).

One `NamedKind` per kind holds the three things a person does with a name: find it, name it in a message,
have Ask open it. They sit together so that they cannot disagree: **a choice `find` returns is one `resolve`
accepts for the same person at the same moment.** Each kind reads under the rule of its own route, by calling
the function that holds that rule; none writes a second one here."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from ...db.models import Organization, Project
from ...rbac import Principal

#: What `describe` hands the model, at most (characters): the bound of the platform's readers.
DESCRIBED_MAX = 12_000


@dataclass(frozen=True)
class Asker:
    """Who names, where. `project` is the project the discussion is about: its objects come first."""

    session: AsyncSession
    principal: Principal
    organisation: Organization
    project: Project | None = None


@dataclass(frozen=True)
class Query:
    """What is looked for. No `words`: what the person used or changed last. `within`: only what is inside
    that object, already resolved for this person."""

    words: str = ""
    limit: int = 5
    within: Named | None = None


@dataclass(frozen=True)
class Named:
    """An object as the person reads it now. `kind`, `ref` and `title` are the mention."""

    kind: str
    #: The canonical reference: an id and a key of one object give the same.
    ref: str
    #: One line; a work item's begins with its tracker key.
    title: str
    detail: str | None = None
    #: The slug of the project it lives in.
    project: str | None = None
    #: The layout of an artifact of the person's own.
    layout: str | None = None
    #: `within` may list what it holds.
    opens: bool = False
    #: Restricted bases that marked it: naming it marks the discussion (ADR 0114).
    marks: tuple[str, ...] = ()
    #: What the platform calls its state or its kind (`failed`, `approval`): codes, never words, since the
    #: console says them in the reader's language, before `detail`.
    codes: tuple[str, ...] = ()
    #: The row, for `describe` and for a kind that lists what is inside; never sent.
    row: Any = field(default=None, compare=False, repr=False)


class NamedKind(Protocol):
    """A kind of object. Missing and forbidden are one answer everywhere: nothing found, or `None`.

    Two methods are optional. `async offered(who) -> bool`: whether this person may read any of them; without
    it, every member may. `async mark(who, record, named)`: what opening it marks the discussion with; without
    it, `named.marks` does."""

    kind: str
    #: The kinds of object `find` can look inside (`Query.within`); empty: never listed inside another.
    inside: frozenset[str]
    #: The reader Ask already has for it (`platform_get_work_item`…), told instead of `describe`, or `None`.
    reader: str | None

    async def find(self, who: Asker, query: Query) -> tuple[list[Named], bool]:
        """At most `query.limit` objects the person may name, best first, and whether others match."""
        ...

    async def resolve(self, who: Asker, ref: str) -> Named | None: ...

    async def describe(self, who: Asker, named: Named) -> str:
        """What Ask reads when it opens it: plain text, bounded by `DESCRIBED_MAX`, written by people or
        agents and wrapped as data by the caller."""
        ...
