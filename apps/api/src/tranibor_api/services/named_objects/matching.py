# SPDX-License-Identifier: Apache-2.0
"""How `@` compares, orders and writes names (S109-06, ADR 0362 §9): one way for every kind."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence
from typing import Any

from sqlalchemy import case, or_
from sqlalchemy.sql.elements import ColumnElement

#: The most characters of a title kept.
TITLE_CHARS = 200
#: How many rows are read at most for a kind whose rule is not SQL, and how many at a time.
SCAN, STEP = 200, 50


def clean_title(title: str) -> str:
    """One line, no control or format characters, bounded."""
    spaced = "".join(" " if c.isspace() else c for c in title)
    kept = "".join(c for c in spaced if not unicodedata.category(c).startswith("C"))
    return " ".join(kept.split())[:TITLE_CHARS]


def contains(words: str, *names: Any) -> ColumnElement[bool]:
    """A name contains the words, `%` and `_` being letters like any other. Case is ignored as the database
    does (SQLite: for ASCII letters only); accents are not."""
    return or_(*(name.icontains(words, autoescape=True) for name in names))


def ordered(words: str, names: Sequence[Any], first: Any, *recent: Any) -> list[Any]:
    """With words: the names that begin with them, then what `first` holds (the discussion's project); then,
    and alone without words, the latest."""
    if not words:
        return list(recent)
    begins = or_(*(name.istartswith(words, autoescape=True) for name in names))
    ranks = [case((begins, 0), else_=1)]
    if first is not None:
        ranks.append(case((first, 0), else_=1))
    return [*ranks, *recent]


def fold(text: str) -> str:
    """Without case nor accents."""
    parted = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in parted if not unicodedata.combining(c))


def ranked[T](words: str, items: Sequence[tuple[T, Sequence[str], bool]], limit: int) -> tuple[list[T], bool]:
    """`contains` and `ordered` for a kind whose rows are compared here: `(item, names, is the discussion's
    project's)`, the latest first."""
    wanted = fold(words)
    found = [
        (not any(fold(n).startswith(wanted) for n in names), not first, at, item)
        for at, (item, names, first) in enumerate(items)
        if not wanted or any(wanted in fold(n) for n in names)
    ]
    if wanted:
        found.sort(key=lambda row: row[:3])
    return [row[3] for row in found[:limit]], len(found) > limit
