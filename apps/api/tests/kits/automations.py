# SPDX-License-Identifier: Apache-2.0
"""What the tests of a recipe that names tools share (S102-10, ADR 0334 §8): the organisation's `automations`,
written where its administrator writes it, `Organization.settings`.

A recipe's `tools` are open only where the setting is `on`; it is `off` by default. A test that proposes,
starts, runs again or schedules a recipe with tools turns it on first, as an administrator would, and never
stubs the function that reads it."""

from __future__ import annotations

from sqlalchemy import select
from tranibor_core.automations_setting import ORG_SETTING


async def automations_turned(value: object = "on", *, slug: str = "northwind") -> None:
    """The organisation's `automations`, as stored; `None` removes it (the default, `off`)."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == slug))
        ).scalar_one()
        settings = {k: v for k, v in (organisation.settings or {}).items() if k != ORG_SETTING}
        organisation.settings = settings if value is None else {**settings, ORG_SETTING: value}
