# SPDX-License-Identifier: Apache-2.0
"""A text changed by passages, each found exactly once (`edit_artifact`, S95-03; a recipe's `script_edits`,
ADR 0341 §2, S102-17).

An edit is `{old, new}`: `old` is a passage copied from the text as it stands when that edit applies, and it
must occur there exactly once, so that the edit says where it lands without a line number the writer would
have to count. A passage found nowhere, or found twice (overlapping occurrences counted: `aa` is twice in
`aaa`), is refused, never guessed. Edits apply in their order, each to what the ones before it left.

Pure functions: no I/O. The diff (`unified`) is what a person reads of what changed, computed here from the
two texts, never from the writer's word.
"""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Final

#: Why an edit is refused: its `old` is not in the text, or it is there more than once.
MISSING: Final = "missing"
AMBIGUOUS: Final = "ambiguous"


def found(text: str, old: str) -> int:
    """How many times `old` is in `text`, overlapping occurrences counted: an edit takes 1 only."""
    count, at = 0, text.find(old)
    while at >= 0:
        count += 1
        at = text.find(old, at + 1)
    return count


@dataclass(frozen=True, slots=True)
class Edit:
    """One passage replaced: `old`, found exactly once, becomes `new` (empty: it is removed)."""

    old: str
    new: str


class EditRefusedError(ValueError):
    """An edit that does not apply: `index` is its place in the list (0 first), `why` `MISSING` or
    `AMBIGUOUS`."""

    def __init__(self, index: int, why: str) -> None:
        self.index = index
        self.why = why
        said = "is not in the text" if why == MISSING else "is found more than once"
        super().__init__(f"edit {index}: its `old` {said}")


def read_edits(value: Any, *, most: int) -> list[Edit]:
    """The edits as given: a non-empty list of at most `most` objects with a non-empty string `old` and a
    string `new`, and nothing else. A `ValueError` names the first that is not."""
    if not isinstance(value, list) or not value:
        raise ValueError("a list of edits, `{old, new}` each, with one edit at least")
    if len(value) > most:
        raise ValueError(f"at most {most} edits, not {len(value)}")
    edits: list[Edit] = []
    for index, one in enumerate(value):
        if not isinstance(one, dict) or set(one) != {"old", "new"}:
            raise ValueError(f"edit {index} is `{{old, new}}` and nothing else")
        old, new = one["old"], one["new"]
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise ValueError(f"edit {index}: `old` is a passage of the text and `new` what replaces it")
        edits.append(Edit(old=old, new=new))
    return edits


def apply_edits(text: str, edits: Sequence[Edit]) -> str:
    """`text` with each edit applied in order to what the ones before it left. An `EditRefusedError` names
    the first edit whose `old` is missing or found more than once; nothing is applied then."""
    for index, edit in enumerate(edits):
        count = found(text, edit.old)
        if count != 1:
            raise EditRefusedError(index, MISSING if count == 0 else AMBIGUOUS)
        text = text.replace(edit.old, edit.new, 1)
    return text


def unified(before: str, after: str, *, before_name: str, after_name: str, cap: int) -> tuple[str, bool]:
    """The unified diff from `before` to `after` (three lines of context) and whether it was cut: at most
    `cap` characters, cut at the end of a line."""
    lines = difflib.unified_diff(
        before.splitlines(keepends=True),
        after.splitlines(keepends=True),
        fromfile=before_name,
        tofile=after_name,
        n=3,
    )
    text = "".join(line if line.endswith("\n") else f"{line}\n" for line in lines)
    if len(text) <= cap:
        return text, False
    cut = text.rfind("\n", 0, cap)
    return text[: cut + 1 if cut >= 0 else cap], True
