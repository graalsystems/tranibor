# SPDX-License-Identifier: Apache-2.0
"""What the Ask home shows (S63-57): the questions computed from the person's state and what waits for them.

Neither is a model call. A suggestion is a localisable key with parameters, never a sentence: the client
writes it in the person's language (ADR 0236). The words end users read for what waits are "Needs your OK".
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .base import Dto, absent
from .conversation_actions import Phrase
from .pending import PendingKind, PendingWhere

#: The questions the API proposes, by the situation that made them. The client holds the text of each, in
#: English and in French; an unknown key is ignored by an older client.
SuggestionKey = Literal[
    "waiting",
    "item_moved",
    #: `project_changed` and `find_in_documents` are no longer proposed (S63-167); the clients keep their
    #: sentences for an older server.
    "project_changed",
    "summarise_item",
    "find_in_documents",
    "changed_everywhere",
    "stuck",
    "changed_week",
    "decisions_waiting",
    "status_update",
    "why_waiting",
    "what_next",
    "last_step",
    "summarise_this",
    "find_similar",
]


class Suggestion(Dto):
    key: SuggestionKey
    #: The values the sentence needs (`count`, `project`, `key`): strings and numbers, nothing else.
    params: dict[str, str | int] = Field(default_factory=dict)


class SuggestionList(Dto):
    #: `organisation`, `project` or `work_item`: what the suggestions are about.
    about: Literal["organisation", "project", "work_item"]
    items: list[Suggestion]


class WaitingItem(Dto):
    """One thing that needs the person's OK: a decision they are asked for, or a proposal of theirs they have
    not confirmed."""

    #: `decision`: a step, a governed action; `proposal`: a change or a start an assistant proposed in their
    #: discussion.
    kind: Literal["decision", "proposal"]
    source: PendingKind
    id: str
    what: str
    #: `what` as a phrase (S63-116), as `PendingItem.what_phrase`.
    what_phrase: Phrase | None = Field(default=None, exclude_if=absent)
    where: PendingWhere
    since: datetime
    due_at: datetime | None = None
    #: The console's own path, relative (`/p/rec/items/…#decision`, `/ask/{id}`): where to answer it.
    open_path: str


class WaitingList(Dto):
    #: How many things need the person's OK in all, even when `items` was cut at `limit`.
    count: int
    items: list[WaitingItem]
