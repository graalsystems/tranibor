# SPDX-License-Identifier: Apache-2.0
"""Where two write scopes meet (ADR 0390 §1): glob patterns compared with glob patterns.

A scope is what a work item may change (`allowed_paths`), read as the scope gate reads it
(`gates.matches_any`, fnmatch): `*` crosses `/`, `?` is one character, and `x/**` covers `x` itself. Two
patterns meet when one path could match both; no file is read, so a path that exists nowhere yet counts.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

#: The patterns that cover the whole repository: a scope that holds one says nothing of what it changes.
WHOLE = frozenset({"*", "**", "**/*", "**/**", "/**", "./**"})


def tells_nothing(patterns: Sequence[str] | None) -> bool:
    """Whether a scope is absent or covers everything: it names no part of the repository."""
    return not patterns or any(pattern.strip() in WHOLE for pattern in patterns)


def _tokens(pattern: str) -> list[str]:
    """The pattern's tokens: `*` (any run of characters, `**` alike), `?` (one character; a `[…]` class is
    read as one, which may only find a meeting too many), or the character itself."""
    found: list[str] = []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        # As fnmatch reads a class: a `]` in first place, after an optional `!`, is one of its characters.
        first = index + (2 if pattern[index + 1 : index + 2] == "!" else 1)
        if char == "[" and (end := pattern.find("]", first + 1)) != -1:
            found.append("?")
            index = end + 1
            continue
        if not (char == "*" and found and found[-1] == "*"):
            found.append(char)
        index += 1
    return found


def _common(left: list[str], right: list[str]) -> bool:
    """Whether one string matches both token lists: `row[j]` says the rest of `left` meets `right[j:]`."""
    width = len(right)
    below = [False] * (width + 1)
    below[width] = True
    for j in range(width - 1, -1, -1):
        below[j] = right[j] == "*" and below[j + 1]
    for one in reversed(left):
        row = [False] * (width + 1)
        row[width] = one == "*" and below[width]
        for j in range(width - 1, -1, -1):
            other = right[j]
            if one == "*" or other == "*":
                row[j] = below[j] or row[j + 1]
            else:
                row[j] = (one == other or "?" in (one, other)) and below[j + 1]
        below = row
    return below[0]


def _readings(pattern: str) -> list[list[str]]:
    """What a pattern covers: itself, and `x` for `x/**`."""
    return [_tokens(pattern)] + ([_tokens(pattern[:-3])] if pattern.endswith("/**") else [])


def patterns_meet(left: str, right: str) -> bool:
    """Whether a path could be covered by both patterns."""
    return any(_common(a, b) for a in _readings(left) for b in _readings(right))


def shared_patterns(mine: Iterable[str], theirs: Iterable[str]) -> list[str]:
    """The patterns of `theirs` that meet one of `mine`, in their order, each once."""
    own = list(mine)
    return [other for other in dict.fromkeys(theirs) if any(patterns_meet(one, other) for one in own)]


__all__ = ["patterns_meet", "shared_patterns", "tells_nothing"]
