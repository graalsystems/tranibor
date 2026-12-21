# SPDX-License-Identifier: Apache-2.0
"""Sentences the server writes into a discussion, as a stable key and parameters (S63-110, finding #2696).

A note the platform wrote (a ticket the discussion follows moved, S63-65) and the notice a finished task
posts (S63-75) are English text stored in the discussion. The console says them in the person's language
from its catalogue, so each is also read back as a `Phrase` (`ConversationMessage.phrase`, additive,
ADR 0168): the key is `ask.phrase.<key>` in the web catalogue and the English `content` stays as the
fallback for a client or a version that does not know the key. Read from the stored text, never stored
next to it: the messages of a discussion go to the model as they are, and discussions written before this
carry the phrase too.

`PHRASES` lists the keys, a contract kept stable; `tests/web/test_ask_phrases_in_catalogue.py` fails when
one lacks its sentence in a language.
"""

from __future__ import annotations

import re
from typing import Final

from ..schemas.conversation_actions import Phrase

NOTE_MOVED: Final = "note.moved"
NOTE_MOVED_OPEN: Final = "note.moved_open"
NOTE_STOPPED: Final = "note.stopped"
TASK_ENDED: Final = "notice.task_ended"
MAKE_MADE: Final = "notice.make_made"
MAKE_FAILED: Final = "notice.make_failed"
PHRASES: Final = (
    "note.moved",
    "note.moved_open",
    "note.stopped",
    "notice.task_ended",
    "notice.make_made",
    "notice.make_failed",
)

#: What `conversation_follow.append_notes` writes after `NOTE_PREFIX`: `REC-12 moved to waiting legal [Open]`.
OPEN_MARK: Final = " [Open]"
_NOTE = re.compile(r"^(?P<key>\S+) moved to (?P<state>.+?)(?P<open> \[Open\])?$", re.S)
#: What a cancelled turn leaves after the person's message (`stopped_text`):
#: `Turn 3 was stopped before its answer.`
_STOPPED = re.compile(r"^Turn (?P<turn>\d+) was stopped before its answer\.$")
#: What `task_delivery` writes as the notice of a finished task, in plain words (S63-94: never the task's code
#: name). `_NOTICE` also reads the notice journaled before ("The task `research` ended: …"), so an older
#: discussion still shows its report card and reads in the person's language.
NOTICE_DONE: Final = "The background work you started from this discussion is done"
_NOTICE = re.compile(
    rf"^(?:{re.escape(NOTICE_DONE)}|The task `[^`]+` ended): \[[^\]]+\]\((?P<link>[^)\s]+)\)\.?$"
)

#: What `make_jobs` writes when a make ends (S63-152): each file it made is a link to its artifact's page,
#: with the version made, so that the console shows it as a card that opens it; the console says the
#: sentence in the person's language. A make that made nothing says so in a sentence of its own.
MAKE_FAILED_TEXT: Final = "The make ended without a file: its script failed."
_MADE = re.compile(r"^The make ended: it made (?P<files>.+)\.$", re.S)
_MADE_AGAIN = re.compile(r"^\[[^\]]+\]\(/artifacts/[^)\s]+\) was made again: ", re.S)
_FILE = re.compile(r"\[(?P<name>[^\]]+)\]\(/artifacts/(?P<id>[0-9A-Za-z-]+)\?version=(?P<version>\d+)\)")


def humanise_state(state: str) -> str:
    """A workflow state's key as words, for a state that declares no display name: `waiting_legal` is
    `waiting legal`."""
    return " ".join(state.replace("_", " ").replace("-", " ").split()) or state


def note_phrase(text: str) -> Phrase | None:
    """The phrase of a note's text (without its prefix), or `None` for a note this server did not word."""
    stopped = _STOPPED.match(text.strip())
    if stopped is not None:
        return Phrase(key=NOTE_STOPPED, params={"turn": stopped.group("turn")})
    found = _NOTE.match(text.strip())
    if found is None:
        return None
    return Phrase(
        key=NOTE_MOVED_OPEN if found.group("open") else NOTE_MOVED,
        params={"key": found.group("key"), "state": found.group("state")},
    )


def notice_phrase(text: str) -> Phrase | None:
    """The phrase of the notice a finished task posted, or `None` for any other assistant message."""
    found = _NOTICE.match(text.strip())
    if found is None:
        return None
    return Phrase(key=TASK_ENDED, params={"link": found.group("link")})


def make_phrase(text: str) -> Phrase | None:
    """The phrase of the notice a make posted when it ended, or `None` for any other assistant message."""
    text = text.strip()
    if text == MAKE_FAILED_TEXT:
        return Phrase(key=MAKE_FAILED)
    found = _MADE.match(text)
    if found is None or not _FILE.search(found.group("files")):
        return None
    return Phrase(key=MAKE_MADE, params={"files": found.group("files")})


def made_files(text: str) -> list[tuple[str, str, int]]:
    """The files a make's notice links to, as (artifact id, name, version), in their order; none for any other
    message: what the model wrote is never read for a link."""
    text = text.strip()
    if not (_MADE.match(text) or _MADE_AGAIN.match(text)):
        return []
    return [(f.group("id"), f.group("name"), int(f.group("version"))) for f in _FILE.finditer(text)]


def made_link(name: str, page: str) -> str:
    """A file a make made, as its notice links to it (`made_files` reads it back): `page` is
    `person_artifacts.page_of` the revision."""
    shown = name.replace("[", "(").replace("]", ")")
    return f"[{shown}]({page})"


def note_text(key: str, state: str, waiting: bool) -> str:
    """The English text of a note, as `note_phrase` reads it back."""
    return f"{key} moved to {state}{OPEN_MARK if waiting else ''}"


def stopped_text(turn: int) -> str:
    """The English text of the note a cancelled turn leaves (`note_phrase` reads its number back): the
    person's message stays on screen, and the model reads, on the next turn, that it was never answered."""
    return f"Turn {turn} was stopped before its answer."


def stopped_turn(text: str) -> int | None:
    """The turn a stop note names (its text without the prefix), or `None` for any other note."""
    found = _STOPPED.match(text.strip())
    return int(found.group("turn")) if found is not None else None


def task_ended_text(link: str) -> str:
    """The English text of the notice of a finished task, as `notice_phrase` reads it back."""
    return f"{NOTICE_DONE}: [read its report]({link})."
