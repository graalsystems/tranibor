# SPDX-License-Identifier: Apache-2.0
"""An extension tells the administrators of an organisation, or of the platform (ADR 0364).

It adds no channel and no outbox: one personal notice per administrator (`personal_notices.queue`), so each
is told on their own order of channels, once per (kind, reference), with the retries of ADR 0246. The words
are the ones the extension declared (`extensions.declare_notice_kind`); the caller gives a reference, which
is never sent, and the path of the console page that says more.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import Membership, Organization, User
from ..db.session import in_platform_scope
from ..extensions import declared_notice_kind
from ..logging import get_logger
from ..tenant_host import org_base_url
from . import personal_notices

log = get_logger("tranibor.administrator_notices")

#: A console path and nothing else: no host, no query, no fragment, so nothing travels in the link.
_PATH = re.compile(r"^/(?:[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*)?$")


async def _organisation_administrators(session: AsyncSession, org_id: str) -> set[str]:
    rows = await session.execute(
        select(Membership.user_id).where(
            Membership.org_id == org_id, Membership.role == "org_admin", Membership.project_id.is_(None)
        )
    )
    return set(rows.scalars())


async def _platform_administrators(session: AsyncSession, also: Iterable[str]) -> set[str]:
    """The core's own rule (`deps.require_platform_admin`), an administrator of every organisation, and the
    addresses the extension grants that right to: its predicate cannot be listed from here."""
    organisations = (await session.execute(select(func.count(Organization.id)))).scalar_one()
    rows = await session.execute(
        select(Membership.user_id)
        .where(Membership.role == "org_admin", Membership.project_id.is_(None))
        .group_by(Membership.user_id)
        .having(func.count(distinct(Membership.org_id)) >= organisations)
    )
    people = set(rows.scalars())
    addresses = {address.strip().lower() for address in also}
    if addresses:
        named = await session.execute(select(User.id).where(func.lower(User.email).in_(addresses)))
        people |= set(named.scalars())
    return people


async def tell_administrators(
    session: AsyncSession,
    kind: str,
    reference: str,
    *,
    org_id: str,
    path: str,
    platform: bool = False,
    also: Iterable[str] = (),
) -> int:
    """Queue the notice of a declared kind for the administrators of the organisation `org_id`, or, with
    `platform`, for those of the platform (`also` adds addresses the extension holds as such). `org_id` is in
    both cases the organisation whose connectors carry the message.

    How many notices were written: none for a person already told of this `reference`. It never raises: a
    failure is logged and the caller's act goes on, in the caller's own transaction."""
    declared = declared_notice_kind(kind)
    if declared is None or not _PATH.match(path) or not reference or len(reference) > 200:
        log.warning("administrator_notice.refused", kind=kind, declared=declared is not None)
        return 0
    try:
        async with session.begin_nested(), in_platform_scope(session):
            organisation = await session.get(Organization, org_id)
            if organisation is None:
                return 0
            found = (
                await _platform_administrators(session, also)
                if platform
                else await _organisation_administrators(session, org_id)
            )
            people = (
                await session.execute(
                    select(User.id).where(User.id.in_(found), User.is_service.is_(False)).order_by(User.id)
                )
            ).scalars()
            recipients = list(people)
        if not recipients:
            log.warning("administrator_notice.no_addressee", kind=kind)
            return 0
        base = await org_base_url(organisation.slug)
        payload = {
            "kind": kind,
            "title": declared.title,
            "line": declared.line if platform else f"{organisation.slug} · {declared.line}",
            "url": f"{base}{path}",
            "refs": {},
        }
        written = 0
        for user_id in recipients:
            written += await personal_notices.queue(
                session,
                org_id=org_id,
                user_id=user_id,
                kind=kind,
                reference=reference,
                payload=payload,
            )
        return written
    except Exception as error:  # a notice never fails the act
        log.warning("administrator_notice.failed", kind=kind, error=type(error).__name__)
        return 0
