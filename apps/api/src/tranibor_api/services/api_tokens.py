# SPDX-License-Identifier: Apache-2.0
"""How an API token is shown, shared by the sign-in and agent routers (ADR 0099), and how a person's tokens
end with their last membership."""

from __future__ import annotations

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record
from ..db.models import AgentCredential, ApiToken, Membership, Organization, Project
from ..db.session import in_platform_scope
from ..rbac import Principal
from ..schemas import ApiTokenDto


def api_token_dto(row: ApiToken, project: str | None = None) -> ApiTokenDto:
    """A token as the API shows it; `project` is the `org:slug` of the project it is bound to."""
    return ApiTokenDto(
        id=row.id,
        name=row.name,
        created_at=row.created_at,
        expires_at=row.expires_at,
        last_used_at=row.last_used_at,
        scopes=list(row.scopes or ["*"]),
        project=project,
        last_client=row.last_client,
    )


async def linked_projects(session: AsyncSession, ids: set[str]) -> dict[str, str]:
    """The projects that tokens are bound to, as `{id: "org:slug"}`."""
    if not ids:
        return {}
    rows = await session.execute(
        select(Project.id, Organization.slug, Project.slug)
        .join(Organization, Project.org_id == Organization.id)
        .where(Project.id.in_(ids))
    )
    return {pid: f"{org}:{slug}" for pid, org, slug in rows}


async def revoke_on_leaving(
    session: AsyncSession, by: Principal | None, organisation: Organization, user_id: str
) -> int:
    """Delete the tokens of a person who holds no membership of `organisation` any more, in the transaction
    that ended the last one. Without a role a token opens nothing, but a kept one would work again, unseen,
    the day the person is added back. Returns how many went, audited as one `user.tokens.revoke`.

    A token belongs to a person, not to an organisation. Out of every organisation, all of theirs go. Still a
    member of another one, only what is tied to this one goes: a token bound to one of its projects, or the
    credential of one of its external agents. The others keep serving where the person still is.

    The rows are another person's, and by then out of this organisation's sight: the identity RLS lets the
    platform scope alone write them (as `revoke_user_sessions`)."""
    async with in_platform_scope(session):
        held = set(
            (await session.execute(select(Membership.org_id).where(Membership.user_id == user_id))).scalars()
        )
        if organisation.id in held:
            return 0
        doomed = delete(ApiToken).where(ApiToken.user_id == user_id)
        if held:
            projects = select(Project.id).where(Project.org_id == organisation.id)
            credentials = select(AgentCredential.api_token_id).where(
                AgentCredential.org_id == organisation.id, AgentCredential.api_token_id.is_not(None)
            )
            doomed = doomed.where(or_(ApiToken.project_id.in_(projects), ApiToken.id.in_(credentials)))
        gone = (
            await session.execute(
                doomed.returning(ApiToken.id).execution_options(synchronize_session="fetch")
            )
        ).all()
    if gone:
        await record(
            session,
            by,
            "user.tokens.revoke",
            org_id=organisation.id,
            target_type="user",
            target_id=user_id,
            reason="no membership of the organisation any more",
            revoked=len(gone),
        )
    return len(gone)
