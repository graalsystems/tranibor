# SPDX-License-Identifier: Apache-2.0
"""The page cursors of a connector's answer, which the injection guard does not read as hidden payloads.

A service's cursor is often base64 (a sort key, the query it continues): past 200 characters the guard
withheld a whole page of ordinary search results. Whoever writes a ticket can also write `"endCursor": "..."`
in it, so nothing here is decided from the text around a run: the answer is read as JSON, and a cursor is one
by its place in the structure, where the server writes and an author of content does not.
"""

from __future__ import annotations

import base64
import json
import re
from collections import Counter
from collections.abc import Iterator
from typing import Any, Final

from .injection import PATTERNS

_KEYS: Final = frozenset(
    {
        "endCursor",
        "startCursor",
        "nextCursor",
        "cursor",
        "next_cursor",
        "nextPageToken",
        "pageToken",
        "next_page_token",
    }
)
#: What a server says beside a cursor, as a boolean, when the cursor is not at the root of its answer.
_SIGNS: Final = ("hasNextPage", "hasPreviousPage", "hasMore", "has_more", "isLast")
#: How many objects below the root a cursor may be (`issues.pageInfo.endCursor` is two).
_DEPTH: Final = 2
#: Above this, a value is not read as a cursor, whatever its key says.
_MAX: Final = 2_000
_RUN: Final = re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")


def page_cursors(answer: Any) -> frozenset[str]:
    """The encoded runs of `answer` that are its page cursors, for `injection.suspicions`.

    `answer` is what a connector returned: an MCP result, whose text blocks and `structuredContent` are each
    read as a document, or a bare JSON value. A text is read only when the whole block is JSON; a string
    inside a document never is, whatever it holds. A run is a cursor when, in every document that has it:

    - it is the whole value of a cursor key, at the root or at most two objects below it beside a boolean such
      as `hasNextPage`, and never inside a list (that is where the tickets are);
    - it is nowhere else in the document;
    - it is at most 2,000 characters and, once decoded, carries none of the guard's patterns, a second
      encoding included.
    """
    if isinstance(answer, dict) and isinstance(answer.get("content"), list):
        texts = [
            str(block.get("text", ""))
            for block in answer["content"]
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        documents = [(text, _parsed(text)) for text in texts]
        if answer.get("structuredContent") is not None:
            documents.append(_written(answer["structuredContent"]))
    else:
        documents = [_written(answer)]
    placed = [(text, Counter(_at_a_cursor_place(value))) for text, value in documents]
    candidates = {run for _, runs in placed for run in runs}
    return frozenset(
        run
        for run in candidates
        if all(text.count(run) == runs[run] for text, runs in placed) and _hides_nothing(run)
    )


def _parsed(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


def _written(value: Any) -> tuple[str, Any]:
    try:
        return json.dumps(value, ensure_ascii=False, default=str), value
    except (ValueError, RecursionError):
        return "", None


def _at_a_cursor_place(value: Any, depth: int = 0) -> Iterator[str]:
    if not isinstance(value, dict):
        return
    if depth == 0 or any(isinstance(value.get(sign), bool) for sign in _SIGNS):
        for key in _KEYS & value.keys():
            run = value[key]
            if isinstance(run, str) and len(run) <= _MAX and _RUN.fullmatch(run):
                yield run
    if depth < _DEPTH:
        for inner in value.values():
            yield from _at_a_cursor_place(inner, depth + 1)


def _hides_nothing(run: str) -> bool:
    bare = run.rstrip("=")
    try:
        decoded = base64.b64decode(bare + "=" * (-len(bare) % 4), validate=True)
    except ValueError:
        return False
    # Without the null bytes, UTF-16 text reads as the text it is.
    inside = decoded.replace(b"\0", b"").decode("utf-8", "ignore")
    return not any(pattern.search(inside) for pattern, _ in PATTERNS)
