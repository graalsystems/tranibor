# SPDX-License-Identifier: Apache-2.0
"""What a person's search of their discussions reads, and what it finds (S63-55, ADR 0236).

`agent_sessions.search_text` holds the person's messages and the assistant's final answers, appended at the
end of each completed turn: never a tool's output, never the notes naming the attached files or what a message
mentions (`discussion_files.attachment_note`, `discussion_mentions.mention_note`). It is capped at
`SEARCH_TEXT_CAP` characters (the oldest text goes
first), and it goes with the row when the discussion is deleted, by hand or by the retention loop.

PostgreSQL searches `to_tsvector('simple', search_text)` through a GIN index (the migration makes it; the
expression here is the index's, character for character) with prefix matching; SQLite has no tsvector and
looks for each word with LIKE. A word also matches the title. Every word must be found.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import and_, false, func, literal_column
from sqlalchemy.sql.elements import ColumnElement
from tranibor_core import utcnow
from tranibor_core.domain import aware

from ..config import get_settings
from ..db.models import AgentSessionRecord
from ..schemas.agent_sessions import AgentResponse
from .discussion_files import ATTACHMENT_NOTE_OPENING, MENTION_NOTE_OPENING

#: Characters kept (about 64 kB of text).
SEARCH_TEXT_CAP = 64 * 1024
#: Words of a query that count: the rest is ignored.
MAX_WORDS = 8
_WORD = re.compile(r"[^\W_]+")


def without_mention_note(text: str) -> str:
    """The text without the note that names the mentioned objects."""
    return text.split(f"\n\n{MENTION_NOTE_OPENING}", 1)[0]


def without_attachment_note(text: str) -> str:
    """What the person typed: the notes that name the attached files and the mentioned objects are the
    platform's, not theirs."""
    return without_mention_note(text).split(f"\n\n{ATTACHMENT_NOTE_OPENING}", 1)[0]


def feed(record: AgentSessionRecord, said: str, answer: AgentResponse) -> None:
    """Appends a completed turn's two texts (what the person said, the answer's final text) to the record's
    `search_text`, keeping the newest `SEARCH_TEXT_CAP`. A turn that did not complete adds nothing."""
    if answer.status != "completed":
        return
    added = "\n".join(t for t in (without_attachment_note(said).strip(), answer.output_text.strip()) if t)
    if not added:
        return
    text = f"{record.search_text}\n{added}" if record.search_text else added
    record.search_text = text[-SEARCH_TEXT_CAP:]


def rebuild(record: AgentSessionRecord, texts: list[str]) -> None:
    """Replaces `search_text` by what is left to read (Retry and Edit cut an exchange: its words must stop
    being found). `texts` are the person's messages and the assistants' final texts, in order; the
    attachment note is dropped and the newest `SEARCH_TEXT_CAP` characters kept."""
    kept = [t for t in (without_attachment_note(x).strip() for x in texts) if t]
    record.search_text = "\n".join(kept)[-SEARCH_TEXT_CAP:] if kept else None


def _vector() -> ColumnElement[str]:
    # Spelled `'simple'::regconfig`: a bound "simple" is a varchar, undefined for to_tsvector.
    config: ColumnElement[Any] = literal_column("'simple'::regconfig")
    return func.to_tsvector(config, func.coalesce(AgentSessionRecord.search_text, ""))


def matching(query: str) -> ColumnElement[bool]:
    """The condition on a discussion for `query`: every word is in its title or its text."""
    words = _WORD.findall(query)[:MAX_WORDS]
    if not words:
        return false()
    if get_settings().is_sqlite:
        return and_(
            *(
                AgentSessionRecord.title.ilike(f"%{w}%") | AgentSessionRecord.search_text.ilike(f"%{w}%")
                for w in words
            )
        )
    tsquery = func.to_tsquery(literal_column("'simple'::regconfig"), " & ".join(f"{w}:*" for w in words))
    return and_(*(AgentSessionRecord.title.ilike(f"%{w}%") for w in words)) | _vector().bool_op("@@")(tsquery)


def days_left(record: AgentSessionRecord, now: datetime | None = None) -> int | None:
    """Whole days (rounded up) before the retention loop erases the discussion; null without a date yet."""
    until = aware(record.retention_until)
    if until is None:
        return None
    seconds = (until - (now or utcnow())).total_seconds()
    return max(0, -int(-seconds // 86400))
