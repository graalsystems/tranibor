# SPDX-License-Identifier: Apache-2.0
"""The plugin versions that installations still use (S112-21, ADR 0393).

A version's kept files (`org_plugin_files`, under its digest) are named by the installed plugin (its current
version and the two before it), by an app installation that pins it, or by a rollout that moves customers to
it. What nobody names is removed.

Whoever writes a row that names a digest calls `pin` first, in the same transaction. A row lock on the kept
files is what makes that safe against an upgrade, an uninstall or the daily pass: a remover locks them for
update, then, in a later statement, reads again who names them.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ...config import Settings
from ...db.models import AppInstallation, AppRollout, OrgPlugin, OrgPluginFile
from ...db.session import ALL_ORGS, session_scope
from ...errors import conflict
from ..confidential import ALL_PROJECTS

#: How many versions before the current one keep their files.
KEPT_BEFORE = 2
#: The key of a plugin row's `details` that lists them, the newest first.
PREVIOUS = "previous"
#: The file every kept version of this release has: what `pin` locks.
MANIFEST = "plugin.yaml"
#: The statuses of a rollout that still moves customers.
_LIVE = ("planned", "running", "waiting")
_EVERY = timedelta(days=1)
#: When this process last did the daily pass. Another replica may do it again the same day: it is idempotent.
_done_at: list[datetime] = []


async def pin(session: AsyncSession, org_id: str, digest: str) -> None:
    """Hold the kept files of `digest` until this transaction ends, so that the row it is about to write
    finds them there. 409 `plugin_version_gone` when they are not kept (any more)."""
    held = await session.execute(
        select(OrgPluginFile.id)
        .where(
            OrgPluginFile.org_id == org_id,
            OrgPluginFile.digest == digest,
            OrgPluginFile.path == MANIFEST,
        )
        .with_for_update(read=True)
    )
    if held.first() is None:
        raise conflict(
            "this version of the plugin is not kept any more: read the installed version and try again",
            extra={"code": "plugin_version_gone"},
        )


async def lock(session: AsyncSession, org_id: str, digests: Collection[str]) -> None:
    """Hold the kept files of `digests` against a `pin`, until this transaction ends."""
    await session.execute(
        select(OrgPluginFile.id)
        .where(OrgPluginFile.org_id == org_id, OrgPluginFile.digest.in_(sorted(digests)))
        .order_by(OrgPluginFile.digest, OrgPluginFile.path)
        .with_for_update()
    )


async def named(session: AsyncSession, org_id: str) -> set[str]:
    """Every digest of the organisation that something still names. Columns, not rows: what is read is what
    the database holds now, not what the session loaded earlier."""
    found: set[str] = set()
    plugins = await session.execute(
        select(OrgPlugin.digest, OrgPlugin.details).where(OrgPlugin.org_id == org_id)
    )
    for digest, details in plugins.tuples():
        found.add(digest)
        found.update((details or {}).get(PREVIOUS) or [])
    found.update(
        (
            await session.execute(
                select(AppInstallation.plugin_digest)
                .where(AppInstallation.org_id == org_id)
                .execution_options(**ALL_PROJECTS)
            )
        ).scalars()
    )
    found.update(
        (
            await session.execute(
                select(AppRollout.to_digest).where(AppRollout.org_id == org_id, AppRollout.status.in_(_LIVE))
            )
        ).scalars()
    )
    return found


async def drop_unnamed(session: AsyncSession, org_id: str, digests: Iterable[str]) -> int:
    """Remove the kept files of those of `digests` that nothing names; how many versions had files."""
    asked = set(digests)
    if not asked:
        return 0
    await lock(session, org_id, asked)
    # A statement of its own: it sees what a `pin` that held the lock has committed meanwhile.
    gone = sorted(asked - await named(session, org_id))
    if not gone:
        return 0
    where = (OrgPluginFile.org_id == org_id, OrgPluginFile.digest.in_(gone))
    removed = len((await session.execute(select(OrgPluginFile.digest).where(*where).distinct())).all())
    await session.execute(delete(OrgPluginFile).where(*where))
    return removed


async def refuse_if_in_use(
    session: AsyncSession, org_id: str, plugin: str, unnamed: Collection[str] = frozenset()
) -> None:
    """409 `apps_installed` while a customer uses an app of `plugin`. Every customer counts, whoever asks;
    those of a project in `unnamed` (ids) are counted and not named."""
    found = (
        await session.execute(
            select(AppInstallation.slug, AppInstallation.project_id)
            .where(AppInstallation.org_id == org_id, AppInstallation.plugin == plugin)
            .order_by(AppInstallation.slug)
            .execution_options(**ALL_PROJECTS)
        )
    ).all()
    if not found:
        return
    names = [slug for slug, project_id in found if project_id not in unnamed]
    others = len(found) - len(names)
    said = [", ".join(names)] if names else []
    if others:
        said.append(f"{others} other customer(s) you may not see")
    raise conflict(
        f"`{plugin}` is in use: remove its customers first ({' and '.join(said)})",
        extra={"code": "apps_installed", "errors": [{"code": "apps_installed", "msg": n} for n in names]},
    )


async def forget(settings: Settings, *, now: datetime) -> int:
    """Remove the kept files of a version that nobody names any more, once a day.

    Called every minute by `passes`, on one replica at a time: keeping to once a day is this
    function's work. It opens its own database sessions, one per version it removes. Returns how many
    versions it removed.
    """
    if _done_at and now - _done_at[-1] < _EVERY:
        return 0
    async with session_scope(orgs=ALL_ORGS) as session:
        kept = await session.execute(select(OrgPluginFile.org_id, OrgPluginFile.digest).distinct())
        stored: dict[str, set[str]] = {}
        for org_id, digest in kept.tuples():
            stored.setdefault(org_id, set()).add(digest)
        unnamed = [
            (org_id, digest)
            for org_id, digests in stored.items()
            for digest in sorted(digests - await named(session, org_id))
        ]
    removed = 0
    for org_id, digest in unnamed:
        async with session_scope(orgs=ALL_ORGS) as session:
            removed += await drop_unnamed(session, org_id, [digest])
    _done_at[:] = [now]
    return removed
