# SPDX-License-Identifier: Apache-2.0
"""A person's account, by the platform administrator: change its address, merge two accounts (#1679)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from ..db.models import User
from ..db.session import in_platform_scope
from ..deps import Db, Me, require_platform_admin
from ..schemas.user_admin import PlatformUser, PlatformUserEmail, PlatformUserSearch, UserMergeReport
from ..services import user_admin

router = APIRouter(tags=["admin"])


def _dto(user: User) -> PlatformUser:
    return PlatformUser(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        bound=bool(user.oidc_sub),
        last_login_at=user.last_login_at,
    )


@router.get("/platform/users", response_model=PlatformUserSearch, operation_id="searchPlatformUsers")
async def search_platform_users(
    session: Db,
    principal: Me,
    q: Annotated[str, Query(min_length=2, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> PlatformUserSearch:
    """Accounts whose address or name contains `q`, at most `limit` (retired accounts left out)."""
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        rows, truncated = await user_admin.search(session, q, limit)
    return PlatformUserSearch(items=[_dto(row) for row in rows], truncated=truncated)


@router.patch(
    "/platform/users/{user_id}", response_model=PlatformUser, operation_id="changePlatformUserEmail"
)
async def change_platform_user_email(
    user_id: str, body: PlatformUserEmail, session: Db, principal: Me
) -> PlatformUser:
    """Change a person's address (ADR 0325): normalised, audited, 409 `email_taken` while another account
    holds it, letter case aside."""
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        user = await user_admin.person(session, user_id)
        await user_admin.change_email(session, principal, user, body.email)
    return _dto(user)


@router.post(
    "/platform/users/{user_id}/merge-into/{target_id}",
    response_model=UserMergeReport,
    operation_id="mergePlatformUser",
)
async def merge_platform_user(
    user_id: str,
    target_id: str,
    session: Db,
    principal: Me,
    dry_run: Annotated[bool, Query()] = False,
) -> UserMergeReport:
    """Merge the account `user_id` into `target_id` and retire it (ADR 0325). `dry_run` reports what would
    move and changes nothing."""
    await require_platform_admin(session, principal)
    async with in_platform_scope(session):
        source = await user_admin.person(session, user_id)
        target = await user_admin.person(session, target_id)
        report = await user_admin.merge(session, principal, source, target, dry_run=dry_run)
    return UserMergeReport(source=user_id, target=target_id, dry_run=dry_run, **report)
