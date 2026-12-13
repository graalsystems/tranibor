# SPDX-License-Identifier: Apache-2.0
"""`write_artifact` and `edit_artifact`: Ask writes an artifact of the person, and changes it (S95-03, ADR
0295 §4 and §5; the renderer and the offer rule are ADR 0293's).

The model gives Markdown, the format it already writes. The revision IS that Markdown (type `markdown`, an
artifact of the discussion's person, `person_artifacts.write_revision`), with a `layout` that says how it is
laid out: a document, slides or a sheet. A pptx, a docx or an xlsx is an export of it, rendered on demand
(`artifact_exports`), never stored. Nothing is kept as a discussion file.

Changing an artifact is `edit_artifact`: one passage replaced, the next version. The text it starts from is
read from the latest revision, not from the model's history, and a refused edit answers with that text,
bounded: revising does not depend on what a compressed history kept.

Both lay the result out once before they write it, in the format the panel previews: a content that cannot
be laid out (a sheet without a table) is refused with a sentence instead of becoming a version nobody can
open, and the preview that follows is served from memory.

Nothing changes outside the discussion, so there is no card to confirm. Offered to the house assistant
only, in a discussion that may write: elsewhere (an embedded assistant, a read-only token) nobody would see
the artifact.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import PurePosixPath
from typing import Any, Final

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core.prompt_loop import LoopTool

from ..audit import record as audit
from ..db.models import AgentSessionRecord
from ..documents.errors import DocumentError
from ..knowledge.formats import safe_filename
from ..rbac import Principal
from . import artifact_exports, person_artifacts
from .artifacts import ArtifactCorruptedError, read_content

WRITE_ARTIFACT: Final = "write_artifact"
EDIT_ARTIFACT: Final = "edit_artifact"
TOOL_NAMES: Final = frozenset({WRITE_ARTIFACT, EDIT_ARTIFACT})
#: How a refusal opens, by tool: what the step list and the booking read (`conversation_steps`,
#: `conversation_booking.status_of_extra`).
NOT_CREATED: Final = "not created:"
NOT_EDITED: Final = "not edited:"
MAX_MARKDOWN = 100_000
NAME_MAX = 120
#: How much of the current text a refused edit answers with.
SHOWN_ON_REFUSAL = 8_000
_UNSAFE = re.compile(r"[\x00-\x1f\x7f<>:\"|?*]+")
_NOT_A_SLUG = re.compile(r"[^a-z0-9]+")
#: An extension the model may put after the name: the format is the export's, not the artifact's.
_EXTENSIONS = (".pptx", ".docx", ".xlsx", ".md")

_NAME_PROPERTY: Final = {"type": "string", "minLength": 1, "maxLength": NAME_MAX}

WRITE_TOOL: Final = LoopTool(
    WRITE_ARTIFACT,
    "Write a document the person keeps: previewed beside the discussion, downloaded as PowerPoint, Word, "
    "Excel or Markdown. Use it when they ask for a deck, a document or a spreadsheet, not for an answer "
    "they only read. `content` is the whole text in Markdown. slides: each `#` heading is a slide (the "
    "first is the cover), a few short bullets or one table each, a `>` quote is speaker notes. sheet: "
    "only tables are kept, one sheet per table, named by the heading above it. No images, charts, "
    "templates or formulas. No `[1]` source numbers: name the sources in words. The same name again "
    "replaces the content; to change part of it, use edit_artifact.",
    {
        "type": "object",
        "properties": {
            "name": {**_NAME_PROPERTY, "description": "Its title, in the person's language."},
            "layout": {"type": "string", "enum": list(person_artifacts.LAYOUTS)},
            "content": {"type": "string", "minLength": 1, "maxLength": MAX_MARKDOWN},
        },
        "required": ["name", "layout", "content"],
        "additionalProperties": False,
    },
)
EDIT_TOOL: Final = LoopTool(
    EDIT_ARTIFACT,
    "Change an artifact of this discussion: `old`, one passage copied exactly from its current text, "
    "becomes `new`. A refusal answers with the current text.",
    {
        "type": "object",
        "properties": {
            "name": _NAME_PROPERTY,
            "old": {"type": "string", "minLength": 1},
            "new": {"type": "string"},
        },
        "required": ["name", "old", "new"],
        "additionalProperties": False,
    },
)
TOOLS: Final = {WRITE_ARTIFACT: WRITE_TOOL, EDIT_ARTIFACT: EDIT_TOOL}


async def offered(session: AsyncSession, record: AgentSessionRecord) -> dict[str, LoopTool]:
    from .ask_sources import is_house
    from .conversation_origin import writes_allowed

    if record.kind != "conversation" or not record.user_id or not writes_allowed(record):
        return {}
    return dict(TOOLS) if await is_house(session, record) else {}


def named(asked: object) -> tuple[str, str]:
    """The artifact's name and its title, from what the model called it.

    The title is what the person reads and what a download is named after: the words asked for, made safe
    (no folder, no control character, no extension). The name is what the discussion knows it by (ADR 0049's
    pattern): the title in lower-case ASCII with dashes, so that `Quarterly review`, `quarterly-review` and
    `Quarterly Review.pptx` name the same artifact when the model edits it. A title with no Latin letter or
    digit gets a name from its digest: stable, so the next call finds it."""
    title = " ".join(_UNSAFE.sub(" ", safe_filename(str(asked or ""))).split()).strip(" .")
    if PurePosixPath(title.lower()).suffix in _EXTENSIONS:
        title = title[: title.rfind(".")].rstrip(" .")
    title = title[:NAME_MAX].rstrip(" .") or "document"
    ascii_ = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii").lower()
    slug = _NOT_A_SLUG.sub("-", ascii_).strip("-")[:100].strip("-")
    if not slug:
        slug = f"artifact-{hashlib.sha256(title.encode('utf-8')).hexdigest()[:12]}"
    return slug, title


def _bounded(text: str) -> str:
    """The artifact's text as a refusal shows it: whole when short, else its beginning and what is left."""
    if len(text) <= SHOWN_ON_REFUSAL:
        return text
    return (
        f"{text[:SHOWN_ON_REFUSAL]}\n[cut here: the first {SHOWN_ON_REFUSAL} of {len(text)} characters "
        "are shown]"
    )


async def _laid_out(
    session: AsyncSession, record: AgentSessionRecord, markdown: str, layout: str | None, title: str
) -> None:
    """Lays `markdown` out once in the format the panel previews; `DocumentError` when it cannot be. The
    export stays in memory for the preview that follows (`artifact_exports`)."""
    from tranibor_contracts import artifact_digest, inline_bytes

    await artifact_exports.export(
        markdown,
        artifact_digest(inline_bytes(markdown)),
        artifact_exports.format_for(layout),
        title=title,
        accent=await artifact_exports.accent_of(session, record.org_id),
    )


async def _recorded(
    session: AsyncSession,
    record: AgentSessionRecord,
    person: Principal,
    *,
    action: str,
    name: str,
    content: str,
    layout: str | None = None,
    title: str | None = None,
) -> tuple[str, int]:
    """Writes the revision, leaves the journal row the answer is shown with and one audit row; the title and
    the version to tell the model. `ArtifactRefusedError` and `ObjectStoreError` are the caller's to say."""
    from ..object_store import object_store
    from . import artifact_provenance
    from .agent_sessions import journal
    from .conversation_steps import JOURNAL_ARTIFACT

    # What the discussion had read by now (ADR 0295 §10): references from its journal, never content.
    made_from = await artifact_provenance.snapshot(session, record)
    head, row = await person_artifacts.write_revision(
        session,
        object_store(),
        org_id=record.org_id,
        owner_user_id=person.user_id,
        origin=record.id,
        name=name,
        type_="markdown",
        content=content,
        layout=layout,
        title=title,
        provenance=made_from.provenance,
        restricted=made_from.restricted,
    )
    await journal(
        session,
        record,
        JOURNAL_ARTIFACT,
        {
            "artifact": head.id,
            "name": head.name,
            "version": row.version,
            "layout": head.layout,
            # The revision's own: a content written again is the version it already was, with its snapshot.
            "restricted": bool(row.restricted),
        },
    )
    await audit(
        session,
        person,
        action,
        org_id=record.org_id,
        target_type="artifact",
        target_id=head.id,
        name=head.name,
        version=row.version,
        layout=head.layout,
        size=row.size,
        conversation=record.id,
        restricted=bool(row.restricted),
        sources=len((row.provenance or {}).get("sources") or []),
    )
    return head.title or head.name, row.version


_SEEN = (
    "The person sees it under your answer, with a preview and its downloads: say in a sentence what "
    "changed or what it holds, do not repeat its content, and give no link."
)


async def _write(
    session: AsyncSession, record: AgentSessionRecord, person: Principal, arguments: dict[str, Any]
) -> str:
    layout, content = arguments.get("layout"), arguments.get("content")
    if layout not in person_artifacts.LAYOUTS:
        return f"{NOT_CREATED} `layout` is one of {', '.join(person_artifacts.LAYOUTS)}."
    if not isinstance(content, str) or not content.strip():
        return f"{NOT_CREATED} `content` is the artifact's content, as Markdown."
    if len(content) > MAX_MARKDOWN:
        return f"{NOT_CREATED} the content is over {MAX_MARKDOWN} characters. Write a shorter one."
    name, title = named(arguments.get("name"))
    try:
        await _laid_out(session, record, content, layout, title)
        shown, version = await _recorded(
            session,
            record,
            person,
            action="artifact.write",
            name=name,
            content=content,
            layout=layout,
            title=title,
        )
    except (DocumentError, person_artifacts.ArtifactRefusedError, ObjectStoreError) as refusal:
        return f"{NOT_CREATED} {refusal}. Tell the person, or correct the content and try again."
    return f"Wrote `{shown}`, version {version}. {_SEEN}"


async def _edit(
    session: AsyncSession, record: AgentSessionRecord, person: Principal, arguments: dict[str, Any]
) -> str:
    from ..object_store import object_store

    old, new = arguments.get("old"), arguments.get("new")
    if not isinstance(old, str) or not old or not isinstance(new, str):
        return f"{NOT_EDITED} `old` is the passage to replace and `new` what replaces it."
    name, _ = named(arguments.get("name"))
    heads = await person_artifacts.heads_of_conversation(session, person, record.id)
    head = next((h for h in heads if h.name == name), None)
    latest = await person_artifacts.latest_of(session, head) if head is not None else None
    if head is None or latest is None:
        held = ", ".join(f"`{h.title or h.name}`" for h in heads) or "none"
        return (
            f"{NOT_EDITED} this discussion has no artifact named `{arguments.get('name')}`. Its "
            f"artifacts: {held}. write_artifact creates one."
        )
    if latest.type != "markdown":
        return f"{NOT_EDITED} `{head.title or head.name}` is a `{latest.type}` file, not a text to edit."
    try:
        text = (await read_content(object_store(), latest)).decode("utf-8")
    except (ArtifactCorruptedError, ObjectStoreError, UnicodeDecodeError):
        return f"{NOT_EDITED} the content of `{head.title or head.name}` could not be read."
    found = text.count(old)
    if found != 1:
        why = (
            "`old` is not in the artifact: copy the passage exactly"
            if found == 0
            else f"`old` is found {found} times: give a longer passage, found once"
        )
        current = f"Its current text (version {latest.version}):\n{_bounded(text)}"
        return f"{NOT_EDITED} {why}. Nothing changed. {current}"
    changed = text.replace(old, new, 1)
    if changed == text:
        return f"{NOT_EDITED} `new` is the same as `old`. Nothing changed."
    if not changed.strip():
        return f"{NOT_EDITED} the artifact would be empty. Nothing changed."
    if len(changed) > MAX_MARKDOWN:
        return f"{NOT_EDITED} the content would be over {MAX_MARKDOWN} characters. Nothing changed."
    title = head.title or head.name
    try:
        await _laid_out(session, record, changed, head.layout, title)
        shown, version = await _recorded(
            session, record, person, action="artifact.edit", name=head.name, content=changed
        )
    except (DocumentError, person_artifacts.ArtifactRefusedError, ObjectStoreError) as refusal:
        return f"{NOT_EDITED} {refusal}. Nothing changed."
    return f"Edited `{shown}`, now version {version}. {_SEEN}"


async def call(
    session: AsyncSession, record: AgentSessionRecord, name: str, arguments: dict[str, Any]
) -> str:
    """The agent called `write_artifact` or `edit_artifact`; what it reads back."""
    from .conversation_launches import person_of
    from .conversation_origin import writes_allowed

    refused = NOT_EDITED if name == EDIT_ARTIFACT else NOT_CREATED
    if not writes_allowed(record):
        return f"{refused} this discussion was opened with a read-only token."
    person = await person_of(session, record)
    if person is None:
        return f"{refused} the person of this discussion is not a member any more."
    if name == EDIT_ARTIFACT:
        return await _edit(session, record, person, arguments)
    return await _write(session, record, person, arguments)
