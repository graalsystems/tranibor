"""Row-level security of `place_notices` on a real PostgreSQL (S94-03): its organisation, no other."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select

from .conftest import without_postgres

pytestmark = [without_postgres, pytest.mark.asyncio]


async def test_another_organisation_reads_no_notice(pg_app: Any) -> None:
    from tranibor_api.db.models import Organization, PlaceNotice, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            org = Organization(slug=slug, name=slug)
            session.add(org)
            await session.flush()
            project = Project(org_id=org.id, slug=f"p-{slug}", name=slug, config={})
            session.add(project)
            await session.flush()
            session.add(
                PlaceNotice(
                    org_id=org.id,
                    project_id=project.id,
                    event="finding.recorded",
                    reference=f"r-{slug}",
                    destination="default",
                    payload={},
                    next_attempt_at=datetime.now(UTC),
                )
            )

            session.add(
                PlaceNotice(
                    org_id=org.id,
                    event="agent.budget",
                    reference=f"o-{slug}",
                    destination="ops",
                    payload={},
                    next_attempt_at=datetime.now(UTC),
                )
            )

    async def seen(scope: Any) -> set[str]:
        async with session_scope(orgs=scope) as session:
            return {row.reference for row in (await session.execute(select(PlaceNotice))).scalars()}

    assert await seen("*") == {"r-a", "r-b", "o-a", "o-b"}
    assert await seen(["a"]) == {"r-a", "o-a"}
    assert await seen(["b"]) == {"r-b", "o-b"}
