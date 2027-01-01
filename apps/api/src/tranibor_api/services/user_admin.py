# SPDX-License-Identifier: Apache-2.0
"""The platform administrator's gestures on a person's account: change its address, merge two accounts
(#1679, ADR 0325).

An account is bound to a provider's subject (ADR 0100) and found again by its address, so two accounts
for one person are born whenever the address the provider asserts is not the address the instance holds
(a letter case, a changed address, an invitation typed otherwise). Merging moves what the SOURCE account
owns to the TARGET and retires the source. Every table that names a user is decided once, in `_merge`:

- a CREDENTIAL (token, session, passkey, device sign-in, connected account, lent subscription, delegation)
  is ended, never moved: whoever now holds the target account did not receive it;
- what the person OWNS or CHOSE (memberships, groups, personal space, rules, notices, artifacts, runner,
  memory) moves, and where the target already holds the same thing the target's is kept;
- what the person is RESPONSIBLE for or AUTHORED through a foreign key (agents, work items, runs, task
  events) is re-pointed;
- the months a person was ACTIVE in (`usage_activity`, ADR 0383) become the target's, added where both were;
- the HISTORY (the audit log, the cost ledger, the `created_by`-like text columns) is left as written: it
  names the account that acted, which stays in the table, retired.

All of it runs in the platform scope, which the owner-only policies admit.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Final

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement
from tranibor_contracts import Role
from tranibor_core import utcnow

from ..audit import record
from ..browser_sessions import revoke_user_sessions
from ..db.models import (
    Agent,
    AgentNotification,
    AgentSessionRecord,
    AgentStar,
    AgentWatch,
    ApiToken,
    AppDevice,
    AppGrant,
    AppRequest,
    AppSignInCode,
    AppUpload,
    AssistantRead,
    ChatEventRecord,
    ConnectedAccount,
    ConversationAction,
    ConversationFeedback,
    DeviceAuthorization,
    EventProposal,
    EventRule,
    LentAccount,
    LinkedAccount,
    Membership,
    MemoryStore,
    NoticeChannel,
    Organization,
    OrgGroupMember,
    Outpost,
    Passkey,
    PasskeyChallenge,
    PersonalNotice,
    Project,
    PushDelivery,
    PushSubscription,
    Run,
    ScopedSkill,
    ScopedSkillVersion,
    SkillShareRequest,
    StandingAcceptance,
    TaskEvent,
    TaskSubscription,
    User,
    UserAvatar,
    WorkItem,
    WorkItemResponsibility,
)
from ..errors import ApiError, conflict, not_found, unprocessable
from ..rbac import Principal
from . import assistant_delegations, project_roles
from .connected_accounts import forget_account
from .lent_subscriptions import withdraw_on_leaving
from .person_artifacts import hand_over_artifacts
from .row_transfer import Tally, transfer
from .spaces import ensure_for_membership, freeze, spaces_only
from .usage_activity import merge_activity

#: A retired account's address: a reserved domain that no provider asserts and no invitation can name.
RETIRED_DOMAIN: Final = "merged.invalid"

ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+$")
MAX_ADDRESS: Final = 320

#: The reason recorded on what merging withdraws.
ACCOUNT_MERGED: Final = "account_merged"

#: Highest first: a merged person keeps the highest role of the two in each place.
ROLE_ORDER: Final = (Role.ORG_ADMIN, Role.PROJECT_OWNER, Role.APPROVER, Role.CONTRIBUTOR, Role.VIEWER)


def _rank(role: str) -> int:
    for position, known in enumerate(ROLE_ORDER):
        if str(known) == role:
            return len(ROLE_ORDER) - position
    return 0


def normalised_address(raw: str) -> str:
    """An address as the instance stores it: trimmed and lower case. Unprocessable when it is not one."""
    address = raw.strip().lower()
    if not address or len(address) > MAX_ADDRESS or not ADDRESS.match(address):
        raise unprocessable("not an e-mail address", extra={"code": "email_invalid"})
    if address.endswith(f"@{RETIRED_DOMAIN}"):
        raise unprocessable(
            f"`{RETIRED_DOMAIN}` is reserved for retired accounts", extra={"code": "email_invalid"}
        )
    return address


def is_retired(user: User) -> bool:
    return user.email.endswith(f"@{RETIRED_DOMAIN}")


async def person(session: AsyncSession, user_id: str) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise not_found("User", user_id)
    return user


def _refuse_machine(user: User) -> None:
    if user.is_service:
        raise unprocessable(
            "a machine account has no person behind it to change or merge", extra={"code": "machine_account"}
        )


async def search(session: AsyncSession, query: str, limit: int) -> tuple[list[User], bool]:
    """The accounts whose address or name contains `query`, letter case aside, retired ones left out;
    one more than `limit` is read to say whether the answer is cut."""
    needle = query.strip().lower()
    pattern = (
        f"%{needle.replace(chr(92), chr(92) * 2).replace('%', chr(92) + '%').replace('_', chr(92) + '_')}%"
    )
    rows = (
        (
            await session.execute(
                select(User)
                .where(
                    func.lower(User.email).like(pattern, escape="\\")
                    | func.lower(User.display_name).like(pattern, escape="\\"),
                    ~User.email.like(f"%@{RETIRED_DOMAIN}"),
                )
                .order_by(User.email)
                .limit(limit + 1)
            )
        )
        .scalars()
        .all()
    )
    return list(rows[:limit]), len(rows) > limit


async def change_email(session: AsyncSession, principal: Principal, user: User, raw: str) -> User:
    """Give `user` another address: normalised, and refused (409 `email_taken`) while another account holds
    it, letter case aside. Audited."""
    _refuse_machine(user)
    if is_retired(user):
        raise conflict("this account was merged into another", extra={"code": "already_merged"})
    address = normalised_address(raw)
    holder = (
        (await session.execute(select(User).where(func.lower(User.email) == address, User.id != user.id)))
        .scalars()
        .first()
    )
    if holder is not None:
        raise conflict(
            f"another account ({holder.id}) holds {holder.email}: merge the two instead",
            extra={"code": "email_taken", "holder": holder.id},
        )
    before = user.email
    user.email = address
    await session.flush()
    await record(
        session,
        principal,
        "user.email.change",
        org_id=None,
        target_type="user",
        target_id=user.id,
        before=before,
        after=address,
    )
    return user


async def _end(session: AsyncSession, tally: Tally, model: Any, column: str, source: str) -> None:
    """Delete the credentials and device state of `source` in `model`."""
    rows = list((await session.execute(select(model).where(getattr(model, column) == source))).scalars())
    for row in rows:
        await session.delete(row)
    await session.flush()
    tally.add(tally.dropped, model.__tablename__, len(rows))


async def _merge_memberships(
    session: AsyncSession, principal: Principal, tally: Tally, source: str, target: User
) -> None:
    """Each place (organisation, or project) keeps the highest role of the two, and `manual` over `idp`. What
    the target gains on a project passes `project_roles.give`: a refusal refuses the whole merge."""
    mine = {
        (row.org_id, row.project_id): row
        for row in (
            await session.execute(select(Membership).where(Membership.user_id == target.id))
        ).scalars()
    }
    for row in list(
        (await session.execute(select(Membership).where(Membership.user_id == source))).scalars()
    ):
        held = mine.get((row.org_id, row.project_id))
        higher = held is not None and _rank(row.role) > _rank(held.role)
        if row.project_id is not None and (held is None or higher):
            await _given(session, principal, target, row, held)
        if held is None:
            if row.project_id is None:
                row.user_id = target.id
            mine[(row.org_id, row.project_id)] = row
            tally.add(tally.moved, "memberships")
            continue
        if higher and row.project_id is None:
            held.role = row.role
        if row.source == "manual":
            held.source = "manual"
        await session.delete(row)
        tally.add(tally.dropped, "memberships")
    await session.flush()


async def _given(
    session: AsyncSession, principal: Principal, target: User, row: Membership, held: Membership | None
) -> None:
    """The role of `row`, on its project, becomes the target's."""
    organisation = await session.get_one(Organization, row.org_id)
    project = await session.get_one(Project, row.project_id)
    await project_roles.give(
        session,
        principal,
        organisation,
        project,
        user_id=target.id,
        address=target.email,
        role=row.role,
        reason="changed",
        held=held,
        moved=row if held is None else None,
    )


async def _lent_orgs(session: AsyncSession, user_id: str) -> set[str]:
    orgs = set(
        (await session.execute(select(LentAccount.org_id).where(LentAccount.user_id == user_id))).scalars()
    )
    orgs |= set(
        (await session.execute(select(Membership.org_id).where(Membership.user_id == user_id))).scalars()
    )
    return orgs


async def _end_credentials(session: AsyncSession, principal: Principal, tally: Tally, source: User) -> None:
    # What was lent is a sealed token of the person's own plan: withdrawn in each organisation (the secret
    # and the choices), audited there, never handed to the account that receives the rest.
    for org_id in sorted(await _lent_orgs(session, source.id)):
        withdrawn = await withdraw_on_leaving(session, principal, org_id, source.id, reason=ACCOUNT_MERGED)
        tally.add(tally.dropped, "lent_accounts", len(withdrawn))
    for account in list(
        (
            await session.execute(select(ConnectedAccount).where(ConnectedAccount.user_id == source.id))
        ).scalars()
    ):
        await forget_account(session, account.org_id, source.id, account)
        tally.add(tally.dropped, "connected_accounts")
    tally.add(tally.dropped, "delegations", await assistant_delegations.end_all_of(session, source.id))
    tally.add(tally.dropped, "user_sessions", await revoke_user_sessions(session, source))
    for model in (
        ApiToken,
        Passkey,
        PasskeyChallenge,
        DeviceAuthorization,
        PushSubscription,
        PushDelivery,
        # A phone is paired to a session of an app, which ends; a sign-in code opens one (ADR 0392).
        AppDevice,
        AppSignInCode,
    ):
        await _end(session, tally, model, "user_id", source.id)


async def _move_app_grants(session: AsyncSession, tally: Tally, source: str, target: str) -> None:
    """What lets the person use their apps moves with them (ADR 0392). Where both hold a live grant on one
    installation, the target's is kept and the source's ends: never two of one person."""
    mine = set(
        (
            await session.execute(
                select(AppGrant.installation_id).where(
                    AppGrant.user_id == target, AppGrant.ended_at.is_(None)
                )
            )
        ).scalars()
    )
    for row in list((await session.execute(select(AppGrant).where(AppGrant.user_id == source))).scalars()):
        if row.ended_at is None and row.installation_id in mine:
            row.ended_at = utcnow()
            tally.add(tally.dropped, "app_grants")
        else:
            tally.add(tally.moved, "app_grants")
        row.user_id = target
    await session.flush()


async def _merge(session: AsyncSession, principal: Principal, source: User, target: User) -> Tally:
    tally = Tally()
    s, t = source.id, target.id
    await _end_credentials(session, principal, tally, source)
    await _merge_memberships(session, principal, tally, s, target)

    def move(
        model: Any,
        column: str = "user_id",
        *,
        key: tuple[str, ...] = (),
        keep: bool = False,
        where: ColumnElement[bool] | None = None,
    ) -> Callable[[], Any]:
        return lambda: transfer(
            session, tally, model, column, (s, t), key=key, conflict_keeps=keep, where=where
        )

    steps = (
        # What the person chose or owns: moved, the target's own kept on a clash.
        move(OrgGroupMember, key=("group_id",)),
        move(AgentWatch, key=("agent_id",)),
        move(AgentStar, key=("agent_id",)),
        move(TaskSubscription, key=("installation_id", "task")),
        move(PersonalNotice, key=("kind", "reference")),
        move(NoticeChannel, key=("org_id",)),
        move(LinkedAccount, key=("org_id", "provider", "base_url")),
        move(UserAvatar, key=("user_id",)),
        move(AgentNotification),
        move(EventRule),
        move(EventProposal),
        move(ChatEventRecord),
        # A personal space, a personal runner and a personal memory are worth more than a duplicate: when
        # the target holds one already, the source's stays with the retired account.
        move(Project, "owner_user_id", key=("org_id",), keep=True, where=spaces_only()),
        move(Outpost, "owner_user_id", key=("org_id",), keep=True),
        move(
            MemoryStore,
            key=("org_id", "installation_id", "scope", "subject_type", "subject_key", "kind", "slug"),
            keep=True,
        ),
        # What the person answers for or did, through a foreign key.
        move(Agent, "owner_id"),
        # A person's own skills, and what they asked to share (ADR 0362); a name the target holds already
        # stays with the retired account.
        move(ScopedSkill, "owner_id", key=("org_id", "slug"), keep=True),
        move(ScopedSkillVersion, "created_by"),
        move(SkillShareRequest, "asked_by"),
        move(WorkItem, "responsible_user_id"),
        # Two agreements for the same place cannot both be in force: the target's is kept.
        move(StandingAcceptance, key=("org_id", "project_id"), keep=True),
        move(WorkItemResponsibility, "from_user_id"),
        move(WorkItemResponsibility, "to_user_id"),
        move(WorkItemResponsibility, "by_user_id"),
        move(Run, "work_owner_user_id"),
        move(TaskEvent),
        # The person's conversations and what hangs on them: a user id held in a text column.
        move(AgentSessionRecord),
        move(ConversationAction),
        move(ConversationFeedback),
        move(AssistantRead, key=("installation_id", "conversation_id")),
    )
    for step in steps:
        await step()
    await _move_app_grants(session, tally, s, t)
    # What the person of an app sent and was answered, beside their conversations (above).
    await move(AppUpload)()
    await move(AppRequest, key=("installation_id", "key"))()
    await hand_over_artifacts(session, tally, s, t)
    await merge_activity(session, tally, s, t)
    # The memberships the target received come with a space where it held none and the source's did not move
    # to it (ADR 0348 §3, ADR 0325: a space is never merged into another).
    for organisation in (
        await session.execute(
            select(Organization).where(
                Organization.id.in_(select(Membership.org_id).where(Membership.user_id == t))
            )
        )
    ).scalars():
        await ensure_for_membership(session, organisation, target)
    # A space of the source's that stayed with it (the target held one there) belongs now to an account
    # with no membership: it freezes, and the retention erases it after the organisation's window
    # (ADR 0348 §10, ADR 0325's rule kept: never merged into the target's).
    for organisation in (
        await session.execute(
            select(Organization).where(
                Organization.id.in_(select(Project.org_id).where(spaces_only(), Project.owner_user_id == s))
            )
        )
    ).scalars():
        await freeze(session, organisation, source)
    await _retire(session, source, target)
    return tally


async def _retire(session: AsyncSession, source: User, target: User) -> None:
    """The source can sign in no more: no subject, an address nobody can assert, no groups. A subject it
    held that the target lacks passes to the target, so the person's next sign-in lands on the target."""
    subject, issuer = source.oidc_sub, source.oidc_issuer
    source.oidc_sub = None
    source.oidc_issuer = None
    source.email = f"merged-{source.id}@{RETIRED_DOMAIN}"
    source.groups = []
    source.idp_checked_at = None
    await session.flush()
    if subject and not target.oidc_sub:
        target.oidc_sub = subject
        target.oidc_issuer = issuer
    await session.flush()


async def merge(
    session: AsyncSession, principal: Principal, source: User, target: User, *, dry_run: bool = False
) -> dict[str, dict[str, int]]:
    """Move what `source` owns to `target`, end its credentials and retire it. `dry_run` does all of it in a
    savepoint and rolls it back: the report says what a real merge would do. Audited when real."""
    if source.id == target.id:
        raise unprocessable("an account cannot be merged into itself", extra={"code": "merge_into_self"})
    for user in (source, target):
        _refuse_machine(user)
        if is_retired(user):
            raise conflict(f"{user.id} was merged into another account", extra={"code": "already_merged"})
    before = (source.email, target.email)
    savepoint = await session.begin_nested()
    try:
        tally = await _merge(session, principal, source, target)
        report = {"moved": tally.moved, "dropped": tally.dropped, "kept": tally.kept}
        if dry_run:
            await savepoint.rollback()
            await session.refresh(source)
            await session.refresh(target)
            return report
        await record(
            session,
            principal,
            "user.merge",
            org_id=None,
            target_type="user",
            target_id=target.id,
            source=source.id,
            source_email=before[0],
            target_email=before[1],
            **report,
        )
        await savepoint.commit()
    except ApiError:
        if savepoint.is_active:
            await savepoint.rollback()
        raise
    return report
