"""Two organisations' chains on PostgreSQL, written and verified: shared by the tests of the chain itself and
of what outlives an organisation (ADR 0182, ADR 0363)."""

from __future__ import annotations

from typing import Any

from ..conftest import PG_URL


async def fetch(query: str) -> list[tuple[Any, ...]]:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return [tuple(row) for row in await connection.fetch(query)]
    finally:
        await connection.close()


async def two_organisations() -> dict[str, str]:
    """Organisations `a` and `b`: slug -> id."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = [Organization(slug=slug, name=slug.upper()) for slug in ("a", "b")]
        session.add_all(rows)
        await session.flush()
        return {row.slug: row.id for row in rows}


async def write_entry(scope: Any, org_id: str | None, action: str, **payload: Any) -> None:
    from tranibor_api.audit import record
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs=scope) as session:
        await record(session, None, action, org_id=org_id, target_type="test", target_id=action, **payload)


async def verify_chain(chain: str, label: str = "x", **kwargs: Any) -> Any:
    from tranibor_api.audit_chain import verify
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return await verify(session, chain, label, **kwargs)
