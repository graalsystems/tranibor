# SPDX-License-Identifier: Apache-2.0
"""What an organisation lets its members share of their artifacts (S95-05, ADR 0295 §10).

The pure reading of the setting `artifacts.sharing` is `tranibor_core.artifact_sharing`; this is its read for
a caller that holds an organisation id, and the one place that says what the setting means for a revision.

Sharing (S95-06, `services.artifact_grants`) asks `sharing` for the organisation's choice and `may_share` for
the revision it is about to share or publish, and `artifact_access.readable` asks `may_share` again at every
read: a setting turned down stops what was shared before.
"""

from __future__ import annotations

from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.artifact_sharing import ArtifactSharing, artifact_sharing_of

from ..db.models import Organization


class Restrictable(Protocol):
    """What the setting is asked about: a revision, or what a share would publish before it is copied from a
    work item (`artifact_grants.Candidate`, S95-11)."""

    @property
    def restricted(self) -> bool: ...


async def sharing(session: AsyncSession, org_id: str) -> ArtifactSharing:
    """The choice of the organisation `org_id`: `all` for one that made none, `off` for one whose stored
    value is not a choice, and `off` for an organisation the session does not see: what cannot be read
    lets nothing be shared."""
    found = (
        await session.execute(select(Organization.id, Organization.settings).where(Organization.id == org_id))
    ).first()
    if found is None:
        return "off"
    return artifact_sharing_of(found[1])


def may_share(setting: ArtifactSharing, revision: Restrictable) -> bool:
    """Whether the organisation's choice lets this revision be shared: never under `off`, and under
    `not_restricted` only a revision that is not restricted (`ArtifactRecord.restricted`, ADR 0114). Who may
    read the artifact, and the second confirmation a restricted revision takes, are decided elsewhere
    (`artifact_access.readable`, `artifact_grants`)."""
    if setting == "off":
        return False
    return setting == "all" or not revision.restricted
