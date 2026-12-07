# SPDX-License-Identifier: Apache-2.0
"""ChatEvent v1 (ADR 0245 §7): what a connector's verifier makes of a chat delivery.

The model is closed and has no field for a token, a signature or a header: the verifier reads those
from the request and drops them, and nothing here could carry them on. The payload it came from is
never kept either.

An id is only ever matched within its instance (ADR 0245 §2). `instance` of a person is therefore
`None` when the delivery does not say which one it is, and never the connector's by default.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .workflow import Strict

ChatSource = Literal["slack", "teams", "notion"]
ChatEventKind = Literal["mention", "direct_message", "shortcut", "assigned", "comment_mention"]
ChatAddresseeWhy = Literal["author", "mentioned", "assigned"]

#: The text's bound (ADR 0245 §7), in characters.
CHAT_TEXT_MAX = 4000


class ChatPerson(Strict):
    id: str = Field(min_length=1)
    instance: str | None = None


class ChatAddressee(Strict):
    id: str = Field(min_length=1)
    instance: str | None = None
    why: ChatAddresseeWhy


class ChatWhere(Strict):
    channel: str | None = None
    thread: str | None = None
    page: str | None = None
    database: str | None = None


class ChatEvent(Strict):
    source: ChatSource
    connector: str = Field(min_length=1)
    instance: str = Field(min_length=1)
    event_id: str = Field(min_length=1)
    kind: ChatEventKind
    actor: ChatPerson
    addressed: list[ChatAddressee]
    where: ChatWhere = Field(default_factory=ChatWhere)
    text: str | None = Field(default=None, max_length=CHAT_TEXT_MAX)
    permalink: str | None = None
    ts: datetime
