# SPDX-License-Identifier: Apache-2.0
"""The platform administrator's gestures on a person's account (#1679, ADR 0325)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class PlatformUser(BaseModel):
    id: str
    email: str
    display_name: str = ""
    #: Whether the account is bound to an identity provider's subject.
    bound: bool = False
    last_login_at: datetime | None = None


class PlatformUserSearch(BaseModel):
    """At most `limit` accounts; `truncated` says the answer was cut."""

    items: list[PlatformUser]
    truncated: bool = False


class PlatformUserEmail(BaseModel):
    #: The new address: trimmed and stored in lower case.
    email: str = Field(min_length=3, max_length=320)


class UserMergeReport(BaseModel):
    """What a merge did (or, with `dry_run`, would do), per table: rows `moved` to the target, `dropped`
    (a credential ended, or the target already held the same) and `kept` on the retired source."""

    source: str
    target: str
    dry_run: bool
    moved: dict[str, int]
    dropped: dict[str, int]
    kept: dict[str, int]
