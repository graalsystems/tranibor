# SPDX-License-Identifier: Apache-2.0
"""What the kinds of `named_objects` share: the order of what `find` offers and the bound of `describe`."""

from __future__ import annotations

from typing import Any

from sqlalchemy.sql.elements import ColumnElement

from ...mcp.fence import one_line
from .base import DESCRIBED_MAX, Named, Query
from .matching import fold, ordered

#: How many names `describe` lists of a kind of thing before it says how many are left.
LISTED = 50

title_of = one_line


def words_of(query: Query) -> str:
    return query.words.strip()


def beginning_first(words: str, *columns: Any) -> ColumnElement[int]:
    """The order that puts a name that begins with `words` before one that only contains them."""
    first: ColumnElement[int] = ordered(words, columns, None)[0]
    return first


def rank(words: str, *names: str | None) -> int | None:
    """0: a name begins with `words`; 1: one holds them; `None`: none does."""
    wanted = fold(words)
    held = [fold(name) for name in names if name]
    if not wanted or any(name.startswith(wanted) for name in held):
        return 0
    return 1 if any(wanted in name for name in held) else None


def best(ranked: list[tuple[int, Named]], limit: int) -> tuple[list[Named], bool]:
    """At most `limit`, the best rank first and each rank in the order given; whether others match."""
    ordered = [named for _, named in sorted(ranked, key=lambda pair: pair[0])]
    return ordered[:limit], len(ordered) > limit


def bounded(text: str) -> str:
    """`text` as `describe` hands it over: what is cut is said."""
    if len(text) <= DESCRIBED_MAX:
        return text
    said = "\n[cut: the first {} of {} characters are shown; read the rest in the console]"
    kept = DESCRIBED_MAX - len(said.format(DESCRIBED_MAX, len(text)))
    return text[:kept] + said.format(kept, len(text))


def listed(names: list[str]) -> str:
    """Names in one line, the first `LISTED` of them."""
    if not names:
        return "none"
    shown = ", ".join(one_line(name) for name in names[:LISTED])
    return shown if len(names) <= LISTED else f"{shown} (and {len(names) - LISTED} more)"
