# SPDX-License-Identifier: Apache-2.0
"""What the tests of an artifact's records share (S97-09e, S97-09j): the organisation's `artifacts.records`,
written where its administrator writes it, `Organization.settings`.

Records are written only where the setting is `on` (ADR 0314 §6, "As built (S97-09 join)"): the routes'
`PUT` and `DELETE` and `write_records` all refuse with `records_off` otherwise. A test that writes records
turns it on first, as an administrator would, and never stubs the function that reads it."""

from __future__ import annotations

from sqlalchemy import select


async def records_turned(value: object = "on", *, slug: str = "northwind") -> None:
    """The organisation's `artifacts.records`, as stored; `None` removes it (the default, `off`)."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == slug))
        ).scalar_one()
        settings = {k: v for k, v in (organisation.settings or {}).items() if k != "artifacts.records"}
        organisation.settings = settings if value is None else {**settings, "artifacts.records": value}
