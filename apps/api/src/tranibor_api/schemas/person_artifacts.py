# SPDX-License-Identifier: Apache-2.0
"""The artifacts a person holds (S95-02, ADR 0295): the DTOs of `openapi.yaml`.

A revision is the contract's `Artifact`, as a work item's is (ADR 0049); these describe its head, as its
owner reads it (`ArtifactHeadDto`) and as a reader of its published version does (`SharedArtifactDto`,
S95-06): two shapes, told apart by `access`, because a reader is shown less.
"""

from __future__ import annotations

import unicodedata
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator
from tranibor_contracts import Artifact

from .base import Dto, PageMeta
from .tickets import ArtifactPage

#: How a content is laid out (ADR 0295 §4), or that it is a page or a diagram (ADR 0296 point 10).
ArtifactLayout = Literal["document", "slides", "sheet", "page", "diagram"]


class ArtifactHeadDto(Dto):
    """A named output a person holds, with what its latest revision is; never a content."""

    id: str
    #: What the caller is to it: these are the owner's fields (S95-06).
    access: Literal["owner"] = "owner"
    #: The slug of the organisation it belongs to, whose `artifacts.sharing` decides what is shared (S95-06).
    #: Its owner's to know: a reader is not told it.
    org: str
    name: str
    title: str | None = None
    #: How the content is laid out: a fact of display, not a type (ADR 0295 §4).
    layout: ArtifactLayout | None = None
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
    #: Whether a grant names anyone (S95-06, ADR 0295 §7), and the one version its readers read, with when
    #: it was published: `version` may be later, and is its owner's alone until it is published.
    shared: bool = False
    published_version: int | None = None
    published_at: datetime | None = None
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


class ArtifactOwner(Dto):
    """Who holds a shared artifact, as its reader is told: a name, never an address. `display_name` is
    null for an owner who has none."""

    id: str
    display_name: str | None = None


class SharedArtifactDto(Dto):
    """An artifact shared with the caller (S95-06, ADR 0295 §9): its published version and who holds it.
    Nothing else of the head: not its discussion, not its other versions, not whether it has any, not who
    else reads it, not whether it is kept."""

    id: str
    access: Literal["reader"] = "reader"
    #: The title and the layout it had when its version was published (or its name): a version its owner
    #: wrote since and has not published changes neither.
    title: str
    layout: ArtifactLayout | None = None
    owner: ArtifactOwner
    #: The one version the caller reads, and when it was published.
    published_version: int
    published_at: datetime | None = None
    type: str
    media_type: str
    size: int
    restricted: bool = False


class SharedArtifactPage(Dto):
    """One page of the artifacts shared with the caller, the last published first (ADR 0206)."""

    items: list[SharedArtifactDto]
    meta: PageMeta


class SharedArtifactDetail(SharedArtifactDto):
    """A shared artifact and its published revision, as a reader reads it: what it is, its digest, what it
    was made from (`provenance`), and no producer but `assistant`."""

    revision: Artifact


SubjectType = Literal["user", "group", "project", "org"]
Sharing = Literal["all", "not_restricted", "off"]


class ArtifactGrantDto(Dto):
    """One subject an artifact is shared with (ADR 0295 §7), as its owner reads it."""

    id: str
    subject_type: SubjectType
    #: A member's id, a group's name, a project's slug, or the organisation's id.
    subject: str
    #: The name a person reads for it.
    display: str
    role: Literal["viewer"] = "viewer"
    created_by: str | None = None
    created_at: datetime


class ArtifactGrants(Dto):
    """Who an artifact is shared with, the version they read and what the organisation lets be shared."""

    sharing: Sharing
    published_version: int | None = None
    published_at: datetime | None = None
    grants: list[ArtifactGrantDto] = Field(default_factory=list)


class ArtifactGrantCreate(Dto):
    """One share: a subject, and for a restricted version the second confirmation, which is given for a
    version the caller names."""

    subject_type: SubjectType
    #: A member's id or address, a group's name, a project's slug; not needed for `org`.
    subject: str | None = Field(default=None, max_length=320)
    #: The version a first share publishes; the latest when absent. Required with `confirm_restricted`.
    version: int | None = Field(default=None, ge=1)
    confirm_restricted: bool = False

    @field_validator("subject")
    @classmethod
    def _no_control_character(cls, subject: str | None) -> str | None:
        """A name a person typed holds no control character: a NUL is refused here, not by the database."""
        if subject is not None and any(unicodedata.category(char) == "Cc" for char in subject):
            raise ValueError("a subject holds no control character")
        return subject


class ArtifactPublish(Dto):
    """The version the readers read from now on."""

    version: int = Field(ge=1)
    confirm_restricted: bool = False


class PageAddress(Dto):
    """Where the console frames one revision that runs (ADR 0296 point 6), and until when: the address opens
    that revision for this person and this browser session, in a frame only."""

    url: str
    expires_at: datetime
