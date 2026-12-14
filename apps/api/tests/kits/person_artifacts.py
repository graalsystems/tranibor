# SPDX-License-Identifier: Apache-2.0
"""What the tests of a person's artifacts share (S95-02, S95-06): writing a revision as the assistant's tools
do, and reading the rows back."""

from __future__ import annotations

import hashlib
from typing import Any

from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

DECK = b"PK\x03\x04" + b"slides" * 50


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


async def _ids(email: str) -> tuple[str, str]:
    """(organisation id, user id)."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        return organisation.id, user.id


async def _write(
    store: FakeObjectStore, email: str, origin: str, name: str = "plan", **what: Any
) -> tuple[str, int]:
    """Writes one revision as the assistant's tools will; (head id, version)."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    org_id, user_id = await _ids(email)
    what.setdefault("type_", "markdown")
    async with session_scope(orgs="*") as session:
        head, row = await person_artifacts.write_revision(
            session, store, org_id=org_id, owner_user_id=user_id, origin=origin, name=name, **what
        )
        return head.id, row.version


async def _rows(model: Any, **where: Any) -> list[Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        query = select(model)
        for key, value in where.items():
            query = query.where(getattr(model, key) == value)
        return list((await session.execute(query)).scalars())


async def _revisions(head_id: str) -> list[Any]:
    from tranibor_api.db.models import ArtifactRecord

    return sorted(await _rows(ArtifactRecord, head_id=head_id), key=lambda row: row.version)
