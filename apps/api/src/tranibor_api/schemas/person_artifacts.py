# SPDX-License-Identifier: Apache-2.0
"""The artifacts a person holds (S95-02, ADR 0295): the DTOs of `openapi.yaml`.

A revision is the contract's `Artifact`, as a work item's is (ADR 0049); these describe its head.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from .base import Dto, PageMeta
from .tickets import ArtifactPage


class ArtifactHeadDto(Dto):
    """A named output a person holds, with what its latest revision is; never a content."""

    id: str
    name: str
    title: str | None = None
    #: How the content is laid out: a fact of display, not a type (ADR 0295 §4).
    layout: Literal["document", "slides", "sheet"] | None = None
    #: The id of the discussion that first wrote it; it may name a discussion that no longer exists.
    origin: str
    #: Whether that discussion still exists (S95-04): false once it was erased, which only a kept artifact
    #: outlives. Nothing opens the discussion then.
    origin_exists: bool = False
    #: Whether its owner kept it (S95-04, ADR 0295 §6), and since when: a kept artifact outlives its
    #: discussion; one that is not is erased with it.
    kept: bool = False
    kept_at: datetime | None = None
    #: The latest revision: its number, its type, its media type and its size in bytes.
    version: int | None = None
    type: str | None = None
    media_type: str | None = None
    size: int | None = None
    #: Whether that latest revision is restricted (S95-05, ADR 0295 §10): its discussion had made a
    #: restricted read when it was written. An earlier revision says its own.
    restricted: bool = False
    created_at: datetime
    #: When it was last written.
    updated_at: datetime


class ArtifactHeadPage(Dto):
    """One page of the caller's artifacts, the last written first (ADR 0206)."""

    items: list[ArtifactHeadDto]
    meta: PageMeta


class ArtifactHeadDetail(ArtifactHeadDto):
    """A head and one page of its revisions, the newest first."""

    versions: ArtifactPage
