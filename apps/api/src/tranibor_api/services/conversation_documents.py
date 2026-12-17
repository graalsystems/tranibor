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

Two layouts are not Markdown (S95-15, ADR 0301 point 10): a `page` is one HTML file (type `html`) and a
`diagram` is Mermaid source (type `mermaid`). They are kept as written and nothing is laid out from them; the
console runs them in its frame, when that may be, and the answer tells the model when it may not.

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
from ..config import get_settings
from ..content import libraries, look
from ..content.diagram import MAX_CHARS as MAX_DIAGRAM
from ..db.models import AgentSessionRecord, ArtifactRecord, Organization
from ..documents.errors import DocumentError
from ..knowledge.formats import safe_filename
from ..rbac import Principal
from . import artifact_exports, artifact_pages, person_artifacts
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
_EXTENSIONS = (".pptx", ".docx", ".xlsx", ".md", ".html", ".mmd")
#: The layouts that are kept as a file, and its type; every other layout is Markdown.
_FILES: Final = {"page": artifact_pages.PAGE, "diagram": artifact_pages.DIAGRAM}
#: A whole content given between code fences, as a model writes one in an answer.
_FENCED = re.compile(r"\s*```[a-z]*[ \t]*\n(.*?)\n?```\s*", re.DOTALL)

_NAME_PROPERTY: Final = {"type": "string", "minLength": 1, "maxLength": NAME_MAX}


def _colours() -> str:
    """The variables a page receives, the prefix said once and the charts' as a range."""
    charts = [role for role in look.ROLES if role.startswith("chart-")]
    others = [role for role in look.ROLES if role not in charts]
    return f"{look.KIT_PREFIX}{{{','.join(others)},{charts[0]} to {charts[-1]}}}"


def _first_scripts() -> dict[str, libraries.Library]:
    """The script of each library a page is told of: the first file of its name (a font is not named)."""
    scripts = [library for library in libraries.load().values() if library.is_script]
    return {library.name: library for library in reversed(scripts)}


def _libraries() -> str:
    """The addresses a page may load, as the manifest lists them: the first file of each library."""
    return ", ".join(sorted(f"/libs/{library.file}" for library in _first_scripts().values()))


def _kit() -> str:
    """The current kit's address: the one a page written now names (ADR 0309 §4)."""
    return f"/libs/{_first_scripts()[libraries.KIT].file}"


WRITE_TOOL: Final = LoopTool(
    WRITE_ARTIFACT,
    "Write a document the person keeps: previewed beside the discussion, downloaded as PowerPoint, Word, "
    "Excel or Markdown. Use it when they ask for a deck, a document, a spreadsheet, a page or a diagram, "
    "not for an answer they only read. `content` is the whole text, in Markdown except for a page or a "
    "diagram. slides: each `#` heading is a slide (the "
    "first is the cover), a few short bullets or one table each, a `>` quote is speaker notes. sheet: "
    "only tables are kept, one sheet per table, named by the heading above it. No images, charts, "
    "templates or formulas in these three. page: one HTML file with its CSS, script and data inside (a "
    "dashboard, a chart, a small tool): no network, storage, form or link out, and the only scripts it "
    f"loads are {_libraries()}; {_kit()} sets `Kit={{React,createRoot,html}}`, React with htm "
    "(html`<${App}/>`). Unless asked otherwise, use the design system (Geist; classes g-card, g-stat, "
    "g-table, g-badge--success, g-btn--primary, g-grid--3) and the organisation's colours, CSS variables "
    "that follow the reader's light or dark mode, each with a fallback (`var(--g-background,#fff)`): "
    f"{_colours()}; a canvas reads them with getComputedStyle. "
    "diagram: Mermaid source alone. No `[1]` source "
    "numbers: name the sources in words. The same name again replaces the content; to change part of it, "
    "use edit_artifact.",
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

    format_ = artifact_exports.format_for(layout)
    await artifact_exports.export(
        markdown,
        artifact_digest(inline_bytes(markdown)),
        format_,
        title=title,
        accent=await artifact_exports.accent_of(session, record.org_id),
        template=await artifact_exports.template_of(session, record.org_id, format_),
    )


async def _recorded(  # noqa: PLR0913 - what is written, keyword-only
    session: AsyncSession,
    record: AgentSessionRecord,
    person: Principal,
    *,
    action: str,
    name: str,
    type_: str,
    content: str,
    layout: str | None = None,
    title: str | None = None,
) -> tuple[str, ArtifactRecord]:
    """Writes the revision, leaves the journal row the answer is shown with and one audit row; the title and
    the revision, to tell the model. `ArtifactRefusedError` and `ObjectStoreError` are the caller's to say."""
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
        type_=type_,
        content=content if type_ == "markdown" else None,
        data=None if type_ == "markdown" else content.encode("utf-8"),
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
    return head.title or head.name, row


_SEEN = (
    "The person sees it under your answer, with a preview and its downloads: say in a sentence what "
    "changed or what it holds, do not repeat its content, and give no link."
)


async def _seen(session: AsyncSession, record: AgentSessionRecord, row: ArtifactRecord) -> str:
    """What the model is told of what the person sees, and why a page they were to open stays a source."""
    if row.type not in artifact_pages.TYPES:
        return _SEEN
    organisation = await session.get(Organization, record.org_id)
    why = artifact_pages.refusal(row, organisation, get_settings(), None, holds_a_file=False)
    if why is None:
        return _SEEN
    return f"{_SEEN} It does not run for them, only its source is shown: {artifact_pages.REFUSALS[why][1]}."


async def _checked(session: AsyncSession, record: AgentSessionRecord, row: ArtifactRecord) -> str:
    """What the render check showed, told to the model after its write (ADR 0309 §6, S97-04): the revision was
    opened in a sandbox before it is delivered, and its findings ask for at most two rewrites. Empty for a
    revision no check opens (a diagram)."""
    from tranibor_core.render_check import for_the_model

    from .render_checks import check_revision

    check = await check_revision(session, record, row)
    return "" if check is None else f" {for_the_model(check)}"


async def _write(
    session: AsyncSession, record: AgentSessionRecord, person: Principal, arguments: dict[str, Any]
) -> str:
    layout, content = arguments.get("layout"), arguments.get("content")
    if layout not in person_artifacts.LAYOUTS:
        return f"{NOT_CREATED} `layout` is one of {', '.join(person_artifacts.LAYOUTS)}."
    if not isinstance(content, str) or not content.strip():
        return f"{NOT_CREATED} `content` is the artifact's content, as text."
    if len(content) > MAX_MARKDOWN:
        return f"{NOT_CREATED} the content is over {MAX_MARKDOWN} characters. Write a shorter one."
    type_ = _FILES.get(layout, "markdown")
    if type_ != "markdown" and (fenced := _FENCED.fullmatch(content)) and fenced.group(1).strip():
        content = fenced.group(1)
    if type_ == artifact_pages.DIAGRAM and len(content) > MAX_DIAGRAM:
        return f"{NOT_CREATED} a diagram is at most {MAX_DIAGRAM} characters. Write a smaller one."
    name, title = named(arguments.get("name"))
    try:
        if type_ == "markdown":
            await _laid_out(session, record, content, layout, title)
        shown, row = await _recorded(
            session,
            record,
            person,
            action="artifact.write",
            name=name,
            type_=type_,
            content=content,
            layout=layout,
            title=title,
        )
    except (DocumentError, person_artifacts.ArtifactRefusedError, ObjectStoreError) as refusal:
        return f"{NOT_CREATED} {refusal}. Tell the person, or correct the content and try again."
    seen = await _seen(session, record, row)
    return f"Wrote `{shown}`, version {row.version}. {seen}{await _checked(session, record, row)}"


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
    if latest.type not in {"markdown", *_FILES.values()}:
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
    if latest.type == artifact_pages.DIAGRAM and len(changed) > MAX_DIAGRAM:
        return f"{NOT_EDITED} the diagram would be over {MAX_DIAGRAM} characters. Nothing changed."
    title = head.title or head.name
    try:
        if latest.type == "markdown":
            await _laid_out(session, record, changed, head.layout, title)
        shown, row = await _recorded(
            session,
            record,
            person,
            action="artifact.edit",
            name=head.name,
            type_=latest.type,
            content=changed,
        )
    except (DocumentError, person_artifacts.ArtifactRefusedError, ObjectStoreError) as refusal:
        return f"{NOT_EDITED} {refusal}. Nothing changed."
    seen = await _seen(session, record, row)
    return f"Edited `{shown}`, now version {row.version}. {seen}{await _checked(session, record, row)}"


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
