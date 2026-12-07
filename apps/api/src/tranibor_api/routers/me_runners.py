# SPDX-License-Identifier: Apache-2.0
"""A person's own runner, as its owner reaches it (ADR 0262 §1-2): `/me/runners`.

A personal runner is a personal outpost, one per person and organisation, whose instances are that
person's machines and which runs that person's runs only. Its owner, and no one else, creates it (on their
first enrolment token), asks for enrolment tokens, approves each machine against the fingerprint its daemon
printed, pauses, resumes and revokes it. The gestures are the management routes' own
(`services.outposts`), on the caller's outpost; the organisation's administrators reach the outpost itself
and nothing of it (`routers/outposts.py`). Another person's runner is a 404 here, as an unknown one is.

Every route answers 404 while `TRANIBOR_PERSONAL_RUNNERS` is off: it is on by default in the personal
posture (ADR 0242) and off elsewhere.

On a hosted deployment the daemon enrols through the device flow (ADR 0248 §10): its `runner` session reaches
the enrolment and the approval here and nothing else (`deps.refuse_outside_the_runner_routes`), and it is
spent on one enrolment. It issues one token, in the organisation the person approved it for; it approves the
instance that token enrolled, and only with the fingerprint the person approved on `/device`, which the door
must have recorded for that instance; the approval ends it. Each refusal of that grant is a 403 with the
`code` `runner_session`, but a fingerprint, which is the contract's 409 `fingerprint_mismatch`.

Nothing else enrols or approves a machine of a person's runner: an API token or a developer tool's session
(`cli`, `editor`) meets a 403 (`enrolment_requires_session`, `approval_requires_session`), since its sign-in
showed the person no fingerprint and asked for no fresh authentication (`ENROLS_A_RUNNER`).
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Path, Query, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.outpost import OUTPOST_ID_PATTERN
from tranibor_core import utcnow

from ..audit import record
from ..browser_sessions import ENDED, RUNNER_KIND
from ..db.models import Organization, Outpost, OutpostEnrolment, UserSession
from ..db.session import in_outpost_scope
from ..deps import RUNNER_CREDENTIAL, Db, Me, runner_session_refusal
from ..errors import ApiError, unauthorized
from ..freshness import authentication_age
from ..rbac import Principal
from ..schemas.outposts import (
    OutpostEnrolmentCreate,
    OutpostEnrolmentCreated,
    OutpostInstanceApprove,
    PersonalRunnerDto,
    PersonalRunnerInstanceDto,
    PersonalRunnerList,
)
from ..services import outposts as service
from ..services import personal_runners as runners
from ..services.organisations import organisation_by_slug

router = APIRouter(tags=["outposts"])

InstanceId = Annotated[str, Path(pattern=OUTPOST_ID_PATTERN)]
#: What an audit row of a runner session's gesture says of how it was made.
DEVICE_FLOW = {"via": "device_flow"}
#: What enrols a machine into a person's runner and approves it (ADR 0262 §2, ADR 0248 §10): the person's
#: console session, or the runner session the device flow granted for that machine. Not an API token, and not
#: a developer surface's session (`cli`, `editor`): its `/device` page shows no fingerprint and asks for no
#: fresh sign-in, so a phished code would let it enrol and approve any machine.
ENROLS_A_RUNNER = frozenset({"cookie", RUNNER_CREDENTIAL})
#: The `code` of the 403 an enrolment token asked with anything else meets.
ENROLMENT_REQUIRES_SESSION = "enrolment_requires_session"


def _console_or_runner_session(principal: Principal, code: str, gesture: str) -> None:
    """403 with `code` for a caller that is neither the person's console session nor a runner session."""
    if principal.credential not in ENROLS_A_RUNNER:
        raise ApiError(
            403,
            "Forbidden",
            f"{gesture} takes your console session, or the session `tranibor-outpost personal enrol` opens "
            "through the device sign-in: not an API token or a developer tool's session",
            extra={"code": code},
        )


async def _runner_grant(session: AsyncSession, principal: Principal) -> UserSession | None:
    """The grant of the caller's `runner` session (ADR 0248 §10), or `None` for any other caller."""
    if principal.credential != RUNNER_CREDENTIAL:
        return None
    row = await session.get(UserSession, principal.session_id) if principal.session_id else None
    if row is None or row.kind != RUNNER_KIND or not row.runner_fingerprint or not row.runner_org_id:
        raise unauthorized(ENDED)  # resolved from this very row: only a row changed since can get here
    return row


async def _its_own_instance(
    session: AsyncSession, outpost: Outpost, grant: UserSession, instance: str
) -> None:
    """A runner session approves the instance its own enrolment token enrolled, and no other machine."""
    async with in_outpost_scope(session, outpost.id):
        enrolled = (
            await session.execute(
                select(OutpostEnrolment.instance_id).where(
                    OutpostEnrolment.outpost_id == outpost.id,
                    OutpostEnrolment.id == grant.runner_enrolment_id,
                )
            )
        ).scalar_one_or_none()
    if enrolled != instance:
        raise runner_session_refusal(
            "a runner session approves the machine its own enrolment token enrolled, and no other: enrol "
            "this machine with that token first"
        )


@router.get("/me/runners", response_model=PersonalRunnerList, operation_id="listMyRunners")
async def list_my_runners(
    session: Db, principal: Me, org: Annotated[str | None, Query(max_length=120)] = None
) -> PersonalRunnerList:
    """The caller's runners, one per organisation at most, each with its instances, pending ones first."""
    runners.require_served()
    found = await runners.runners_of(session, principal, org)
    return PersonalRunnerList(
        items=[await runners.view(session, outpost, slug, principal.email) for outpost, slug in found]
    )


@router.post(
    "/me/runners/{org}/enrolments",
    response_model=OutpostEnrolmentCreated,
    status_code=status.HTTP_201_CREATED,
    operation_id="createMyRunnerEnrolment",
)
async def create_my_runner_enrolment(
    org: str, session: Db, principal: Me, body: OutpostEnrolmentCreate | None = None
) -> OutpostEnrolmentCreated:
    """An enrolment token for one of the caller's machines, shown once, creating their runner in this
    organisation the first time (ADR 0262 §1-2)."""
    runners.require_served()
    _console_or_runner_session(principal, ENROLMENT_REQUIRES_SESSION, "issuing an enrolment token")
    grant = await _runner_grant(session, principal)
    if grant is not None:
        granted = await session.get(Organization, grant.runner_org_id)
        if granted is None or granted.slug != org:
            raise runner_session_refusal(
                "this runner session was approved for another organisation's runner: it enrols there only"
            )
        if grant.runner_enrolment_id is not None:
            raise runner_session_refusal("this runner session already issued its one enrolment token")
    organisation = await organisation_by_slug(session, org)
    outpost, created = await runners.ensure_runner(session, organisation, principal)
    if created:
        await record(
            session,
            principal,
            "outpost.create",
            org_id=organisation.id,
            target_type="outpost",
            target_id=outpost.id,
            outpost=outpost.slug,
            capabilities=list(outpost.capabilities),
            personal=True,
        )
    issued = await service.create_enrolment(session, outpost, body or OutpostEnrolmentCreate(), principal)
    if grant is not None:
        # One token per runner session, decided by the database: of two requests at once, one issues it, and
        # the other's refusal rolls its token back.
        claimed = await session.execute(
            update(UserSession)
            .where(UserSession.id == grant.id, UserSession.runner_enrolment_id.is_(None))
            .values(runner_enrolment_id=issued.id)
            .execution_options(synchronize_session=False)
        )
        if getattr(claimed, "rowcount", 0) != 1:
            raise runner_session_refusal("this runner session already issued its one enrolment token")
    # Who issued a token, for which runner, until when: never the token.
    await record(
        session,
        principal,
        "outpost.enrol",
        org_id=organisation.id,
        target_type="outpost_enrolment",
        target_id=issued.id,
        outpost=outpost.slug,
        expires_at=issued.expires_at.isoformat(),
        **(DEVICE_FLOW if grant is not None else {}),
    )
    return issued


@router.post(
    "/me/runners/instances/{instance}/approval",
    response_model=PersonalRunnerInstanceDto,
    operation_id="approveMyRunnerInstance",
)
async def approve_my_runner_instance(
    instance: InstanceId, body: OutpostInstanceApprove, session: Db, principal: Me
) -> PersonalRunnerInstanceDto:
    """The owner approves a pending machine against the fingerprint its daemon printed, in a session that
    carries a recent authentication: a token cannot approve (ADR 0147 §4), nor a developer tool's session."""
    runners.require_served()
    _console_or_runner_session(
        principal, service.APPROVAL_REQUIRES_SESSION, "approving your runner's machine"
    )
    grant = await _runner_grant(session, principal)
    if grant is not None:
        if grant.runner_enrolment_id is None:
            raise runner_session_refusal(
                "a runner session approves the machine its enrolment token enrolled: it has issued none yet"
            )
        if not hmac.compare_digest(body.fingerprint, grant.runner_fingerprint or ""):
            raise service.refusal(
                "fingerprint_mismatch",
                "the fingerprint sent is not the one you approved on the device page: approve nothing that "
                "differs from what this machine printed",
            )
    outpost = await runners.runner_of_instance(session, principal, instance)
    if grant is not None:
        await _its_own_instance(session, outpost, grant, instance)
    # The door must have recorded, for this instance, the fingerprint sent (409 `fingerprint_mismatch`): for a
    # runner session, that is the one the person approved.
    approved = await service.approve_instance(session, outpost, instance, body.fingerprint, principal)
    if grant is not None:
        # Spent: one enrolment, and the session ends with the approval of its machine.
        await session.execute(
            update(UserSession)
            .where(UserSession.id == grant.id, UserSession.revoked_at.is_(None))
            .values(revoked_at=utcnow())
            .execution_options(synchronize_session=False)
        )
    await record(
        session,
        principal,
        "outpost.approve",
        org_id=outpost.org_id,
        target_type="outpost_instance",
        target_id=instance,
        outpost=outpost.slug,
        fingerprint=approved.fingerprint,
        auth_age_seconds=authentication_age(principal),
        **(DEVICE_FLOW if grant is not None else {}),
    )
    return runners.instance_view(approved)


@router.post("/me/runners/{org}/pause", response_model=PersonalRunnerDto, operation_id="pauseMyRunner")
async def pause_my_runner(org: str, session: Db, principal: Me) -> PersonalRunnerDto:
    """Nothing more is offered to it; what its instances claimed may finish. Its owner lifts this pause."""
    runners.require_served()
    organisation = await organisation_by_slug(session, org)
    outpost = await runners.my_runner(session, organisation, principal)
    if await service.pause_outpost(session, outpost, service.OWNER):
        await record(
            session,
            principal,
            "outpost.pause",
            org_id=organisation.id,
            target_type="outpost",
            target_id=outpost.id,
            outpost=outpost.slug,
            side=service.OWNER,
        )
    return await runners.view(session, outpost, organisation.slug, principal.email)


@router.post("/me/runners/{org}/resume", response_model=PersonalRunnerDto, operation_id="resumeMyRunner")
async def resume_my_runner(org: str, session: Db, principal: Me) -> PersonalRunnerDto:
    """Lifts the pause its owner made; one an administrator made is theirs to lift (403)."""
    runners.require_served()
    organisation = await organisation_by_slug(session, org)
    outpost = await runners.my_runner(session, organisation, principal)
    if await service.resume_outpost(session, outpost, service.OWNER):
        await record(
            session,
            principal,
            "outpost.resume",
            org_id=organisation.id,
            target_type="outpost",
            target_id=outpost.id,
            outpost=outpost.slug,
            side=service.OWNER,
        )
    return await runners.view(session, outpost, organisation.slug, principal.email)


@router.post("/me/runners/{org}/revocation", response_model=PersonalRunnerDto, operation_id="revokeMyRunner")
async def revoke_my_runner(org: str, session: Db, principal: Me) -> PersonalRunnerDto:
    """Revokes the runner and every instance of it, and moves its epoch (ADR 0147 §5). Final, and nothing
    stands in its way: it answers a machine that may be stolen."""
    runners.require_served()
    organisation = await organisation_by_slug(session, org)
    outpost = await runners.my_runner(session, organisation, principal)
    if await service.revoke_outpost(session, outpost, principal):
        await record(
            session,
            principal,
            "outpost.revoke",
            org_id=organisation.id,
            target_type="outpost",
            target_id=outpost.id,
            outpost=outpost.slug,
            epoch=outpost.epoch,
        )
    return await runners.view(session, outpost, organisation.slug, principal.email)
