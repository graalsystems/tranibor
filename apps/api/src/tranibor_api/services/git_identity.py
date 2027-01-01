# SPDX-License-Identifier: Apache-2.0
"""A person's declared Git identity (ADR TRANIBOR-3): the name and e-mail a `Signed-off-by` line carries when
they approve a merge. Set by the person alone, validated so that it cannot forge a trailer, never replaced by
the account's e-mail address or display name."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow

from ..db.models import User
from ..errors import not_found
from .merge_sign_off import bad_request, identity_problem


async def declare(session: AsyncSession, user_id: str, name: str | None, email: str | None) -> None:
    """Store the identity, or clear it when both are `None`. 400 for a value that cannot be signed off."""
    user = await session.get(User, user_id)
    if user is None:
        raise not_found("User", user_id)
    if name is None and email is None:
        user.git_name = user.git_email = user.git_identity_declared_at = None
        return
    problem = identity_problem(name, email)
    if problem is not None:
        raise bad_request(problem)
    user.git_name, user.git_email, user.git_identity_declared_at = name, email, utcnow()
