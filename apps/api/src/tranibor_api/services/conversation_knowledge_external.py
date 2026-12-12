# SPDX-License-Identifier: Apache-2.0
"""`knowledge_get` on a base that is an external index (ADR 0291): one document by its index path.

The index answers a document the person may not see exactly as one that does not exist, and so does this: the
model reads "no such document", never that one exists out of its reach. An index that cannot answer is told as
such, without why (a configuration error is for administrators)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.outline import PATH_SEPARATOR

from ..knowledge.backends import router as backends
from ..knowledge.backends.base import IndexMisconfiguredError, IndexUnavailableForReadError
from ..knowledge.principals import Reader
from ..knowledge.reading import continuation
from .conversation_knowledge import DOCUMENT_CHARS, _framed, _number, _placed
from .conversation_steps import numbered

NO_DOCUMENT = "no such document in this knowledge base"


async def read_external(
    session: AsyncSession,
    base: Any,
    arguments: dict[str, Any],
    cited: list[dict[str, str]],
    reader: Reader | None,
) -> str:
    wanted = str(arguments.get("section") or "").strip()
    try:
        found = await backends.read(
            session, base, str(arguments.get("document_id") or ""), wanted or None, reader=reader
        )
    except (IndexUnavailableForReadError, IndexMisconfiguredError):
        return (
            f"the index of the knowledge base `{base.slug}` is not answering: the document could not be "
            "read. Tell the person, and try again later"
        )
    if found is None:
        return NO_DOCUMENT
    reading = found.reading
    if not reading.found:
        listed = reading.outline or "(this document has no headings)"
        return f"no section `{wanted}` in this document. Its outline, as data:\n\n{listed}"
    cited.append(
        {
            "document_id": found.document_id,
            "title": found.document,
            "version": found.version,
            "base": base.slug,
        }
    )
    attributes: dict[str, Any] = {
        **_placed(base.slug, attached=False),
        "document_id": found.document_id,
        "title": found.document,
        "path": PATH_SEPARATOR.join([found.filename, *reading.heading_path]),
        "version": found.version,
        **({"section": reading.section} if reading.section else {}),
    }
    framed = _framed(reading.text, **attributes)
    rest = continuation(reading, DOCUMENT_CHARS)
    n = _number(
        base.slug,
        found.document_id,
        found.document,
        found.version,
        list(reading.heading_path),
        url=found.source_url,
    )
    body = framed if n is None else numbered(n, framed)
    return f"{body}\n\n{rest}" if rest else body
