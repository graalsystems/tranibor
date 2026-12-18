# SPDX-License-Identifier: Apache-2.0
"""The records an artifact with data keeps (S97-09b, ADR 0314): the DTOs of `openapi.yaml`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto, PageMeta

#: What the caller is to an artifact's records (ADR 0314 §3).
RecordsRole = Literal["owner", "editor", "viewer"]


class ArtifactDataRecordDto(Dto):
    """One record, as its caller reads it: never who wrote it."""

    id: str
    collection: str
    scope: Literal["shared", "private"]
    data: dict[str, Any]
    version: int
    #: Whether it matches its collection's schema in the caller's revision of the page: a record written under
    #: an earlier schema is kept, and answered `false`.
    matches: bool
    created_at: datetime
    updated_at: datetime


class ArtifactDataRecords(Dto):
    """One page of a collection's records, and what the caller may do with them."""

    collection: str
    #: The scope the page declares for it; null for a collection it no longer declares (its owner's view).
    scope: Literal["shared", "private"] | None
    role: RecordsRole
    #: Whether the caller writes the shared records; everyone who reads writes their own private ones.
    writes_shared: bool
    items: list[ArtifactDataRecordDto]
    meta: PageMeta


class ArtifactDataRecordWrite(Dto):
    """A write of one record: its value, and the version it was read at (none, or 0, to create it)."""

    data: dict[str, Any]
    version: int | None = Field(default=None, ge=0)
