# SPDX-License-Identifier: Apache-2.0
"""The token of a page's address (ADR 0296 point 6): which revision it opens, for whom and until when.

A signed value of its own purpose (`artifact-page`), as the embedded component's frame token is
(`embed_frame`): no cookie and no other signed value of the platform is accepted here, nor this one there. It
says what was decided when the address was asked for, and decides nothing by itself: whoever serves the page
asks again whether all of it still holds (`services.artifact_pages.resolve`).
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, fields
from typing import Any

from ..config import Settings
from ..security import read_session, sign_session

PURPOSE = "artifact-page"
TTL_S = 300
#: What holds the revision: a person's artifact (`holder_id` is its head), or a work item.
HEAD = "head"
WORK_ITEM = "item"


@dataclass(frozen=True, slots=True)
class PageToken:
    user_id: str
    #: The browser session (`user_sessions`) the address was asked from; the address ends with it.
    session_id: str
    holder: str
    holder_id: str
    #: The artifact's name in its work item; empty for a person's, whose head names it.
    name: str
    version: int
    digest: str
    #: The console's origin the person is on: the only one that may frame the shell.
    console: str


def mint(page: PageToken, settings: Settings) -> tuple[str, int]:
    """The token, and the second (epoch) it stops opening anything."""
    expires = int(time.time()) + TTL_S
    return sign_session({**asdict(page), "exp": expires}, settings, purpose=PURPOSE), expires


def read(token: str, settings: Settings) -> PageToken | None:
    """What an unexpired token signed for this purpose says; `None` for anything else."""
    claims = read_session(token, settings, purpose=PURPOSE)
    if claims is None:
        return None
    said: dict[str, Any] = {field.name: claims.get(field.name) for field in fields(PageToken)}
    return None if None in said.values() else PageToken(**said)
