# SPDX-License-Identifier: Apache-2.0
"""`create_file`: Ask writes a file and leaves it in the discussion (ADR 0293).

The model gives Markdown, the format it already writes and the one the knowledge converter reads a deck, a
document or a workbook into; the platform renders it in a child process (`documents.render`) and keeps the
file among the discussion's own (`discussion_files.keep_produced`): private to the person, erased with the
discussion. Nothing else changes anywhere, so there is no card to confirm: the person asked for a file and
gets it under the answer. The model never sees the bytes; what it wrote stays in its history, which is how
"make slide 2 shorter" gives a new file.

Offered to the house assistant only, in a discussion that may write: elsewhere (an embedded assistant, a
read-only token) nobody would see the file.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.prompt_loop import LoopTool

from ..config import get_settings
from ..db.models import AgentSessionRecord, Organization
from ..documents.errors import DocumentError
from ..documents.render import EXTENSIONS, render_in_child
from ..knowledge.formats import safe_filename
from ..theme import effective_tokens, resolve_theme

CREATE_FILE: Final = "create_file"
MAX_MARKDOWN = 100_000
NAME_MAX = 120
_FORMATS = tuple(e[1:] for e in EXTENSIONS)
_NAME = re.compile(r"[\x00-\x1f\x7f<>:\"|?*]+")

TOOL: Final = LoopTool(
    CREATE_FILE,
    "Write a file the person can open and download from this discussion: a PowerPoint presentation "
    "(pptx), a Word document (docx), an Excel workbook (xlsx) or a Markdown file (md). Use it when "
    "the person asks for a file, a deck, a document or a spreadsheet; not for an answer they only "
    "want to read. Give the whole content as Markdown; the platform does the layout. pptx: each `#` "
    "heading starts a slide (the first one, with at most one short line under it, is the cover), then "
    "a few short bullets or one table per slide; a `>` quote is the speaker notes. docx: headings, "
    "paragraphs, lists, tables. xlsx: only the tables are kept, one sheet per table, named after the "
    "heading above it; cells are values, formulas are not computed. Images, charts and templates are "
    "not supported: say so if they were asked for. Never put your `[1]` source numbers in the "
    "content: they mean nothing outside this discussion, name the sources in words, on a last slide "
    "or section. To change a file, call it again with the same filename and the whole new content.",
    {
        "type": "object",
        "properties": {
            "filename": {
                "type": "string",
                "minLength": 1,
                "maxLength": NAME_MAX,
                "description": "The file's name, in the person's language, e.g. `Quarterly review`.",
            },
            "format": {"type": "string", "enum": list(_FORMATS)},
            "content": {"type": "string", "minLength": 1, "maxLength": MAX_MARKDOWN},
        },
        "required": ["filename", "format", "content"],
        "additionalProperties": False,
    },
)


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    from .ask_sources import is_house
    from .conversation_origin import writes_allowed

    if record.kind != "conversation" or not record.user_id or not writes_allowed(record):
        return {}
    return {CREATE_FILE: TOOL} if await is_house(session, record) else {}


def named(filename: object, format_: object) -> str:
    """The name a file gets: the one asked for, safe, with its format's extension once."""
    extension = f".{format_}"
    name = " ".join(_NAME.sub(" ", safe_filename(str(filename or ""))).split()).strip(" .")
    if PurePosixPath(name.lower()).suffix in EXTENSIONS:
        name = name[: name.rfind(".")].rstrip(" .")
    return f"{name[:NAME_MAX] or 'document'}{extension}"


async def _accent(session: AsyncSession, record: AgentSessionRecord) -> str:
    """The accent of the organisation's console theme (ADR 0064), on paper: its light mode."""
    organisation = await session.get(Organization, record.org_id)
    theme, _ = await resolve_theme(session, organisation.slug if organisation else None)
    return effective_tokens(theme, "light")["accent"].lstrip("#").upper()


async def call(session: AsyncSession, record: AgentSessionRecord, arguments: dict[str, Any]) -> str:
    """The agent called `create_file`; what it reads back."""
    from .agent_sessions import journal
    from .conversation_launches import person_of
    from .conversation_origin import writes_allowed
    from .conversation_steps import JOURNAL_FILE
    from .discussion_files import ProducedLimitError, keep_produced

    if not writes_allowed(record):
        return "not created: this discussion was opened with a read-only token."
    format_, content = arguments.get("format"), arguments.get("content")
    if format_ not in _FORMATS:
        return f"not created: `format` is one of {', '.join(_FORMATS)}."
    if not isinstance(content, str) or not content.strip():
        return "not created: `content` is the file's content, as Markdown."
    if len(content) > MAX_MARKDOWN:
        return f"not created: the content is over {MAX_MARKDOWN} characters. Write a shorter file."
    person = await person_of(session, record)
    if person is None:
        return "not created: the person of this discussion is not a member any more."
    filename = named(arguments.get("filename"), format_)
    try:
        data = await render_in_child(
            content,
            f".{format_}",
            title=PurePosixPath(filename).stem,
            accent=await _accent(session, record),
            timeout_s=get_settings().knowledge_conversion_timeout_s,
        )
        document = await keep_produced(session, person, record, filename, data, content)
    except (DocumentError, ProducedLimitError) as refusal:
        return f"not created: {refusal}. Tell the person, or correct the content and try again."
    await journal(session, record, JOURNAL_FILE, {"file": document.id})
    return (
        f"Created `{document.filename}`. The person sees it under your answer, with a preview and a "
        "download: say in a sentence what it holds, do not repeat its content, and give no link."
    )
