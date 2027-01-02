# SPDX-License-Identifier: Apache-2.0
"""A run offered to a person's runner: the platform's side of the door's runs lane (ADR 0262 §4-6).

A run placed on a person's runner is a row of `outpost_runs`, an offer, under the run's id (or a
conversation turn's). Two sides meet on it, as a call's two sides meet on a row of `outpost_calls`:

- **the platform** places the offer (`offer_run`), reads it (`status`) and withdraws it (`withdraw`); the
  outpost executor (S89-17) calls these three, from the orchestrator, under the platform's scope;
- **the door** claims it for the instance that polls, mints the run token, seals it and signs it, renews its
  lease and records its end (`outposts/runs.py`).

The life of an offer, in `state`: `offered` until one instance claims it (`claimed`), which it ends
(`ended`, with an exit code); `lost` when its lease lapses or its instance is revoked; `cancelled` when the
platform withdraws it; `expired` when nobody claimed it within its queue bound. Each move is a
compare-and-set on the state it leaves.

A lost offer's run is closed through ADR 0143's closure (`tranibor_core.run_closure.close_run`, the reason
`lost`), here and nowhere else (`close_lost`): by the platform's sweep (`rendezvous.sweep`), by `status`, and
by a revocation, each under a scope that sees the run's row. The door marks an offer lost and does not close
the run: it works under one organisation's scope and names no person (ADR 0148 §6), so the run's row in a
personal space is not visible to it. From the close on, the run's API answers 409 `run_closed`
(ADR 0143 §5); the claimed process can still call in between, the same window any executor's lost run has
(ADR 0262 §5).

Row-level security (ADR 0148 §6, ADR 0262 §1). Every statement here names the offer's outpost
(`in_outpost_scope`); a personal outpost's offers exist only under the platform's scope, for the door, and
for a session of their owner (`outpost_runs_personal_owner`). Only the platform's scope places one
(`outpost_runs_insert_platform`); the platform and the door move one, the owner's session only to `lost`
(`outpost_runs_update_writers`); what an offer names is frozen once placed (`outpost_runs_frozen`).

This module is imported by the door: it imports nothing that reaches an organisation's connectors
(ADR 0148 §12), and the rendezvous only when it wakes a poll.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import OutpostStatus, StageResult
from tranibor_contracts.enums import OfferKind, RunCredential, SubscriptionProvider
from tranibor_contracts.outpost import MAX_SEALED_RUN_BYTES, RunIsolation
from tranibor_contracts.outpost import OutpostRun as OfferPlaintext
from tranibor_core import utcnow
from tranibor_core.offer_environment import OFFER_VARIABLES, refused_offer_variables
from tranibor_core.placement import OUTPOST_PREFIX
from tranibor_core.production import is_personal
from tranibor_core.redaction import redact
from tranibor_core.run_closure import OPEN_RUN_STATUSES, close_run
from tranibor_core.subscription_credentials import SUBSCRIPTION_VARIABLES, shapes_in

from ..config import get_settings
from ..db.models import AgentSessionRecord, Outpost, OutpostRun, Project, Run, WorkItem
from ..db.session import in_outpost_scope
from ..logging import get_logger
from .spaces import capabilities

logger = get_logger("tranibor.outposts.runs")


class OutpostRunState(StrEnum):
    """The life of an offer of the runs lane (ADR 0262 §4-6)."""

    OFFERED = "offered"
    CLAIMED = "claimed"
    ENDED = "ended"
    LOST = "lost"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


OFFERED, CLAIMED, ENDED = OutpostRunState.OFFERED, OutpostRunState.CLAIMED, OutpostRunState.ENDED
LOST, CANCELLED, EXPIRED = OutpostRunState.LOST, OutpostRunState.CANCELLED, OutpostRunState.EXPIRED

#: An offer's lease when its placement names none: four polls of the longest wait, and a margin.
DEFAULT_LEASE_S: Final = 120
#: How long an offer waits for a claim when its placement names no bound: the orchestrator's queue bound
#: (`QUEUE_MAX_MINUTES`).
DEFAULT_QUEUE_MINUTES: Final = 360
#: What a run token minted at the claim adds to the offer's maximum minutes (ADR 0262 §4, §11).
TOKEN_MARGIN_MINUTES: Final[dict[OfferKind, int]] = {OfferKind.STAGE_RUN: 15, OfferKind.CONVERSATION_TURN: 5}
#: The reason a run whose offer was lost is closed with (ADR 0143 §2).
LOST_REASON: Final = "lost"
#: Room kept for the run token when an offer is weighed before it has one: an ES256 token of the
#: platform is about 600 bytes.
TOKEN_ROOM: Final = 2048
#: A run token's shape, for the check of an offer's plaintext before any token exists.
_NO_TOKEN_YET: Final = "x.y.z"  # noqa: S105 - a shape, not a token

#: Why `offer_run` wrote nothing.
NOT_PERSONAL: Final = "not_personal"
NOT_WORK_OWNER: Final = "not_work_owner"
REVOKED: Final = "revoked"
NOT_SUBSCRIPTION: Final = "not_subscription"
INVALID: Final = "invalid"
SECRET: Final = "secret"  # noqa: S105 - a reason, not a secret
ENV_NOT_ALLOWED: Final = "env_not_allowed"
TOO_LARGE: Final = "too_large"
ID_TAKEN: Final = "id_taken"
NO_RUN_DOOR: Final = "no_run_door"

#: The names of the runner's own machine: a run's API there is reached over no network.
_LOOPBACK_NAMES: Final = frozenset({"localhost"})


def _on_the_runner_s_machine(host: str) -> bool:
    if host in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _named(host: str, doors: Iterable[str]) -> bool:
    """`host` is one of `doors` (`TRANIBOR_RUN_DOOR_HOSTS`; a leading `*.` names every sub-domain)."""
    for entry in doors:
        door = entry.strip().lower().rstrip(".")
        if host == door or (door.startswith("*.") and host.endswith(door[1:])):
            return True
    return False


def run_door_refusal(api_url: str, *, doors: Iterable[str], environment: str | None) -> str | None:
    """Why a person's runner may not be told to call the run's API at `api_url`, None when it may (ADR 0262
    §12, ADR 0144). The runner calls back from the person's own network, which the platform does not know:

    - a run door (`TRANIBOR_RUN_DOOR_HOSTS`), never the cluster's own address (the chart's callback,
      `http://tranibor-api:8000`), which a laptop's network may resolve to anyone (a search domain, LLMNR,
      mDNS), and which would receive the run token minted at the claim;
    - over TLS, but in a personal installation, whose `runs` network is a Docker network of one machine;
    - or the runner's own machine (a loopback address), which no network carries.

    The sentence names the host and the setting, never the run's token or anything of the offer."""
    parts = urlsplit(api_url.strip())
    try:
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        host = ""
    if parts.scheme not in {"http", "https"} or not host:
        return "the run's API address is no `http(s)://` address a runner can call"
    if _on_the_runner_s_machine(host):
        return None
    if not _named(host, doors):
        return (
            f"the run's API is at `{host}`, which is no run door (TRANIBOR_RUN_DOOR_HOSTS, the chart's "
            "`runDoor.hostnames`): a person's runner calls the run's API at a run door only, never at the "
            "cluster's own address, which its network may resolve to anyone (ADR 0262 §12)"
        )
    if parts.scheme != "https" and not is_personal(environment):
        return (
            f"the run door `{host}` is reached over plain HTTP: outside a personal installation, whose "
            "`runs` network is one machine's, the run token minted at the claim would cross the person's "
            "network in the clear (ADR 0262 §12)"
        )
    return None


class NotOffered(Exception):  # noqa: N818 - a decision at placement, not a failure
    """An offer the platform does not place: nothing was written, and no runner will see it. `reason` is
    one of the constants above."""

    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Offer:
    """An offer as the platform reads it: what the outpost executor maps to a run's status (S89-17)."""

    id: str
    outpost_id: str
    kind: OfferKind
    state: OutpostRunState
    #: The instance that claimed it, and when; until when its lease runs.
    instance_id: str | None
    claimed_at: datetime | None
    lease_until: datetime | None
    finished_at: datetime | None
    exit_code: int | None
    expires_at: datetime
    #: False when a row already answered for this id: a retried placement met the first offer.
    created: bool = False


def _aware(moment: datetime) -> datetime:
    """SQLite returns naive datetimes; PostgreSQL returns UTC ones."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _when(moment: datetime | None) -> datetime | None:
    return None if moment is None else _aware(moment)


def _of(row: OutpostRun, *, created: bool = False) -> Offer:
    return Offer(
        id=row.id,
        outpost_id=row.outpost_id,
        kind=OfferKind(row.kind),
        state=OutpostRunState(row.state),
        instance_id=row.instance_id,
        claimed_at=_when(row.claimed_at),
        lease_until=_when(row.lease_until),
        finished_at=_when(row.finished_at),
        exit_code=row.exit_code,
        expires_at=_aware(row.expires_at),
        created=created,
    )


def plaintext(row: OutpostRun, run_token: str) -> dict[str, Any]:
    """What the claiming instance reads once it has opened the envelope: `outpost-run.schema.json`. The
    offer's id is its run's for a stage's run, its turn's for a conversation turn."""
    turn = row.kind == OfferKind.CONVERSATION_TURN.value
    return {
        "id": row.id,
        "kind": row.kind,
        "run_id": None if turn else row.id,
        "conversation_id": row.conversation_id if turn else None,
        "turn_id": row.id if turn else None,
        "api_url": row.api_url,
        "run_token": run_token,
        "env": dict(row.env or {}),
        "credential": row.credential,
        "provider": row.provider,
        "isolation": row.isolation,
        "lease_s": row.lease_s,
        "max_minutes": row.max_minutes,
    }


def would_weigh(row: OutpostRun) -> int:
    """What the offer will weigh as a poll's answer carries it, before it has a token or a claimer: the
    envelope is the plaintext with 60 bytes around it, in base64url; its id, its kind, the signature and
    the element's punctuation are under a kilobyte more. The claim weighs the real thing."""
    plain = len(json.dumps(plaintext(row, "x" * TOKEN_ROOM)).encode("utf-8"))
    return len(row.id) + len(row.kind) + 4 * ((plain + 60 + 2) // 3) + 1024


def _refuse_secrets(env: Mapping[str, str]) -> None:
    """An offer carries no secret of the platform's and no subscription's credential (ADR 0262 §9,
    ADR 0264 §4): a value that holds a subscription's shape, a variable that holds one by name, or a
    value the log redaction would mask is refused. The refusal names the variable, never its value."""
    for name, value in env.items():
        assignment = f"{name}={value}"
        if name in SUBSCRIPTION_VARIABLES or shapes_in(value) or redact(assignment) != assignment:
            raise NotOffered(
                SECRET,
                f"the offer's environment carries a secret under `{name}`: an offer is read by a machine the "
                "platform verifies nothing on, and carries names and addresses only",
            )


def _refuse_other_variables(env: Mapping[str, str]) -> None:
    """An offer's environment holds the names `tranibor_core.offer_environment` lists, each value checked,
    and nothing else (ADR 0264 §4-5): the person's runner hands its environment to the vendor's CLI, which
    holds their subscription token, and a variable such as `NODE_EXTRA_CA_CERTS`, `NODE_OPTIONS` or a proxy
    off the runner's loopback would let a platform component end that CLI's TLS or run beside it. The daemon
    drops any other name it receives; the platform does not write one. The refusal names the variables and
    why, never a value."""
    refused = refused_offer_variables(env)
    if refused:
        why = "; ".join(f"`{name}`: {problem}" for name, problem in sorted(refused.items()))
        carried = ", ".join(f"`{name}`" for name in sorted(OFFER_VARIABLES))
        raise NotOffered(
            ENV_NOT_ALLOWED,
            f"the offer's environment holds what a person's runner does not take ({why}); an offer carries "
            f"{carried} and nothing else",
        )


async def _still_holds(session: AsyncSession, work_item_id: str, owner: str) -> bool:
    """The person is still the item's accepted holder, read under `FOR SHARE`: a hand-over committing next
    waits, then cancels the run this offer makes (ADR 0248 §8)."""
    row = (
        await session.execute(
            select(
                WorkItem.responsible_user_id,
                WorkItem.responsible_state,
                WorkItem.responsible_agreement_id,
                WorkItem.responsible_by_token,
            )
            .where(WorkItem.id == work_item_id)
            .with_for_update(read=True)
        )
    ).one_or_none()
    # Neither an agreement made in advance nor a token lends their machine (ADR 0404 §4, ADR 0405).
    return (
        row is not None
        and row.responsible_user_id == owner
        and row.responsible_state == "accepted"
        and row.responsible_agreement_id is None
        and not row.responsible_by_token
    )


async def _refuse_another_persons_work(
    session: AsyncSession,
    outpost: Outpost,
    *,
    kind: OfferKind,
    offer_id: str,
    work_owner_user_id: str,
    project_id: str | None,
    project_slug: str,
    conversation_id: str | None,
) -> None:
    """A run goes to its work owner's runner and to no other person's (ADR 0262 §8, §11): the outpost's
    owner is the run's work owner, and the work is that person's own, in the outpost's organisation. A
    stage's run is of a personal space whose owner is the outpost's, or of another project of the outpost's
    organisation whose run recorded the outpost's owner as its work owner (the item's accepted responsible
    person, ADR 0248 §4), and the run named by the offer is of that project;
    a conversation's turn is of a conversation its owner opened.
    Read under the session's scope: what it cannot see is nobody's work it may offer."""
    owner = outpost.owner_user_id
    elsewhere = f"`{outpost.slug}` is another person's runner"
    if work_owner_user_id != owner:
        raise NotOffered(NOT_WORK_OWNER, f"{elsewhere}: a run goes to its work owner's runner only")
    if kind is OfferKind.STAGE_RUN:
        if project_id is None:
            raise NotOffered(INVALID, "a stage's run names its project, whose owner the runner must be")
        project = await session.get(Project, project_id)
        placed = (
            await session.execute(
                select(
                    Run.project_id, Run.work_owner_user_id, Run.executed_at, Run.credential, Run.work_item_id
                ).where(Run.id == offer_id)
            )
        ).one_or_none()
        # A personal space is its owner's. Any other project's run is the runner owner's only when the run
        # recorded them as its work owner at placement: the item's accepted responsible person (ADR 0248 §4),
        # never the initiator, never a teammate.
        # And the run was placed at this very runner on a subscription: a work owner recorded by the
        # platform's fallback (`executed_at=platform`, the switch off) is not an offer a runner takes.
        at_this_runner = (
            placed is not None
            and placed.executed_at == f"{OUTPOST_PREFIX}{outpost.id}"
            and placed.credential == RunCredential.SUBSCRIPTION.value
        )
        theirs = project is not None and (
            project.owner_user_id == owner
            or (
                capabilities(project).members
                and placed is not None
                and placed.work_owner_user_id == owner
                and at_this_runner
            )
        )
        if project is None or project.org_id != outpost.org_id or not theirs:
            raise NotOffered(
                NOT_WORK_OWNER,
                f"{elsewhere}: the run's project is not its owner's personal space, and the run does not "
                "name its owner as the person who accepted its work item",
            )
        if project.slug != project_slug:
            raise NotOffered(INVALID, "the offer's project slug is not its project's")
        if (
            placed is not None
            and project.owner_user_id != owner
            and not await _still_holds(session, placed.work_item_id, owner)
        ):
            raise NotOffered(
                NOT_WORK_OWNER,
                f"{elsewhere}: the work item changed hands since the run was placed (ADR 0248 §8)",
            )
        if placed is None or placed.project_id != project_id:
            raise NotOffered(NOT_WORK_OWNER, f"{elsewhere}: the run is not of its owner's project")
        return
    if conversation_id is None:
        raise NotOffered(INVALID, "a conversation turn's offer names its conversation")
    conversation = await session.get(AgentSessionRecord, conversation_id)
    if conversation is None or conversation.org_id != outpost.org_id or conversation.user_id != owner:
        raise NotOffered(NOT_WORK_OWNER, f"{elsewhere}: the conversation is not its owner's")
    if project_id is not None and project_id != conversation.project_id:
        raise NotOffered(INVALID, "the offer's project is not its conversation's")


async def _announce(session: AsyncSession, outpost_id: str) -> None:
    """Wake the polls that wait at this outpost, once this transaction has committed."""
    from ..outposts import rendezvous  # the door's module imports this one

    await rendezvous.announce(session, rendezvous.calls_key(outpost_id))


async def _row(session: AsyncSession, outpost_id: str, offer_id: str) -> OutpostRun | None:
    """The offer as the database holds it now. The session names the outpost."""
    return (
        await session.execute(
            select(OutpostRun)
            .where(OutpostRun.outpost_id == outpost_id, OutpostRun.id == offer_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


# ───────────────────────── placing, reading, withdrawing an offer ─────────────────────────


async def offer_run(  # noqa: PLR0913 - one offer is these facts, keyword-only
    session: AsyncSession,
    outpost: Outpost,
    *,
    offer_id: str,
    work_owner_user_id: str,
    project_slug: str,
    work_item_key: str,
    api_url: str,
    credential: RunCredential,
    isolation: RunIsolation,
    max_minutes: int,
    provider: SubscriptionProvider | None = None,
    kind: OfferKind = OfferKind.STAGE_RUN,
    project_id: str | None = None,
    conversation_id: str | None = None,
    token_subject: str | None = None,
    env: Mapping[str, str] | None = None,
    lease_s: int = DEFAULT_LEASE_S,
    queue_minutes: int = DEFAULT_QUEUE_MINUTES,
    now: datetime | None = None,
) -> Offer:
    """Offer a run to a person's runner, and wake its polls. Nothing is minted here: the run token is the
    claim's (ADR 0262 §4). `work_owner_user_id` is whose run it is, and must be the outpost's owner: a run is
    never offered to another person's runner (ADR 0262 §8).

    Replayable (ADR 0008): an offer is under its run's id, and placing it again meets the first row
    (`Offer.created` is false), whatever became of it. `NotOffered` when the outpost is an organisation's or
    revoked, when the offer is not a subscription run (an offer carries no gateway key in phase A,
    ADR 0262 §9), when the outpost's owner is not the run's work owner or the work is not theirs
    (`not_work_owner`: a stage's run of their personal space, `project_id` required; a turn of a
    conversation they opened; ADR 0262 §8, §11), when its `api_url` is no run door the runner may call
    (`no_run_door`, `run_door_refusal`), when its plaintext is not the contract's, when its environment
    carries a secret or a variable an offer does not carry (`tranibor_core.offer_environment`), when it
    would weigh more than the door carries, or when its id is another offer's."""
    if outpost.owner_user_id is None:
        raise NotOffered(NOT_PERSONAL, f"`{outpost.slug}` is an organisation's outpost: it takes no run")
    if outpost.status == OutpostStatus.REVOKED.value:
        raise NotOffered(REVOKED, f"`{outpost.slug}` is revoked: no machine of it will claim a run")
    if RunCredential(credential) is not RunCredential.SUBSCRIPTION:
        raise NotOffered(
            NOT_SUBSCRIPTION,
            "a person's runner takes subscription runs only: an offer carries no gateway key (ADR 0262 §9)",
        )
    kind = OfferKind(kind)
    subject = token_subject or (offer_id if kind is OfferKind.STAGE_RUN else None)
    if subject is None:
        raise NotOffered(INVALID, "a conversation turn's offer names the subject of its token (`turn-…`)")
    if queue_minutes < 1:
        raise NotOffered(INVALID, "an offer waits one minute at least")
    settings = get_settings()
    door_refused = run_door_refusal(api_url, doors=settings.run_door_hosts, environment=settings.env)
    if door_refused is not None:
        raise NotOffered(NO_RUN_DOOR, door_refused)
    await _refuse_another_persons_work(
        session,
        outpost,
        kind=kind,
        offer_id=offer_id,
        work_owner_user_id=work_owner_user_id,
        project_id=project_id,
        project_slug=project_slug,
        conversation_id=conversation_id,
    )
    environment = {str(name): str(value) for name, value in (env or {}).items()}
    _refuse_secrets(environment)
    _refuse_other_variables(environment)
    now = now or utcnow()
    row = OutpostRun(
        id=offer_id,
        org_id=outpost.org_id,
        outpost_id=outpost.id,
        project_id=project_id,
        kind=kind.value,
        state=OFFERED.value,
        credential=RunCredential.SUBSCRIPTION.value,
        provider=SubscriptionProvider(provider).value if provider is not None else None,
        isolation=isolation,
        env=environment,
        api_url=api_url,
        token_subject=subject,
        project_slug=project_slug,
        work_item_key=work_item_key,
        conversation_id=conversation_id,
        max_minutes=max_minutes,
        lease_s=lease_s,
        expires_at=now + timedelta(minutes=queue_minutes),
    )
    try:
        OfferPlaintext.model_validate(plaintext(row, _NO_TOKEN_YET))
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "offer"
        raise NotOffered(
            INVALID, f"the offer is not the contract's `OutpostRun`: {where}: {first['msg']}"
        ) from None
    if would_weigh(row) > MAX_SEALED_RUN_BYTES:
        raise NotOffered(
            TOO_LARGE, f"the offer would weigh more than the {MAX_SEALED_RUN_BYTES} bytes the door carries"
        )
    taken = NotOffered(ID_TAKEN, f"`{offer_id}` is already another offer")
    async with in_outpost_scope(session, outpost.id):
        existing = await _row(session, outpost.id, offer_id)
        if existing is None:
            try:
                async with session.begin_nested():
                    session.add(row)
                    await session.flush()
            except IntegrityError:
                # Placed at the same moment by a replay of the same activity, or the id of another
                # outpost's offer, which this session does not see.
                existing = await _row(session, outpost.id, offer_id)
                if existing is None:
                    raise taken from None
            else:
                await _announce(session, outpost.id)
                logger.info("outpost_runs.offered", offer=offer_id, outpost=outpost.id, kind=kind.value)
                return _of(row, created=True)
    if existing.kind != kind.value:
        raise taken
    return _of(existing)


async def status(
    session: AsyncSession, outpost_id: str, offer_id: str, *, now: datetime | None = None
) -> Offer | None:
    """The offer as it stands now, `None` when there is none. A lease that lapsed or a queue bound that
    passed is taken into account here, whoever looks first, and a lost offer's run is closed (`close_lost`)
    when the session sees the run's row, as the orchestrator's does."""
    now = now or utcnow()
    async with in_outpost_scope(session, outpost_id):
        await lapse(session, outpost_id, now, offer_id=offer_id)
        await close_lost(session, outpost_id, now, offer_id=offer_id)
        row = await _row(session, outpost_id, offer_id)
        return _of(row) if row is not None else None


async def withdraw(
    session: AsyncSession, outpost_id: str, offer_id: str, *, now: datetime | None = None
) -> OutpostRunState | None:
    """The platform stops waiting for an offer: `cancelled`, while it was `offered` or `claimed`. A claimed
    one is carried in `cancel_runs` to the instance that runs it, at its next poll, which is woken. Returns
    the state the offer is left in, `None` when there is none; an offer that already ended, was lost or
    expired stays what it is."""
    now = now or utcnow()
    async with in_outpost_scope(session, outpost_id):
        moved = await session.execute(
            update(OutpostRun)
            .where(
                OutpostRun.outpost_id == outpost_id,
                OutpostRun.id == offer_id,
                OutpostRun.state.in_([OFFERED.value, CLAIMED.value]),
            )
            .values(state=CANCELLED.value, finished_at=now)
            .execution_options(synchronize_session=False)
        )
        if moved.rowcount == 1:  # type: ignore[attr-defined]
            await _announce(session, outpost_id)
        state = (
            await session.execute(
                select(OutpostRun.state).where(OutpostRun.outpost_id == outpost_id, OutpostRun.id == offer_id)
            )
        ).scalar_one_or_none()
    return OutpostRunState(state) if state is not None else None


# ───────────────────────── runs that wait for a runner that is offline ─────────────────────────

#: A person is told at most once an hour, per runner, that runs wait for it (S89-55).
NOTICE_EVERY: Final = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class WaitingRun:
    run_id: str
    work_item_key: str
    project_slug: str
    #: What is left before the run's queue bound closes it `queue_timeout`.
    time_left: timedelta


@dataclass(frozen=True, slots=True)
class WaitingNotice:
    """What a person is told: which of their runs wait for their runner, and for how long more."""

    org_id: str
    outpost_id: str
    owner_user_id: str
    runs: tuple[WaitingRun, ...]
    #: The hour this notice took on the runner's row, and the one it replaced: what `give_back` undoes.
    taken_at: datetime | None = None
    previous: datetime | None = None

    @property
    def line(self) -> str:
        """The notice as one line: it names the runs and the time left, never a run's content."""
        names = ", ".join(f"{run.work_item_key} ({_left(run.time_left)} left)" for run in self.runs)
        noun = "run waits" if len(self.runs) == 1 else "runs wait"
        return (
            f"{len(self.runs)} {noun} for your runner, which is offline: {names}, before the queue timeout."
        )


def _left(span: timedelta) -> str:
    minutes = max(0, -(-int(span.total_seconds()) // 60))
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


class NoticeSink(Protocol):
    """Where a notice goes: Web Push once S89-45 lands (`set_notice_sink`)."""

    async def send(self, notice: WaitingNotice) -> None: ...


class _LogSink:
    async def send(self, notice: WaitingNotice) -> None:
        logger.info(
            "outpost_runs.waiting_notice",
            outpost=notice.outpost_id,
            owner=notice.owner_user_id,
            runs=[run.run_id for run in notice.runs],
            line=notice.line,
        )


_sink: NoticeSink = _LogSink()


def set_notice_sink(sink: NoticeSink) -> None:
    global _sink  # noqa: PLW0603 - the one place a notice is delivered, set once at startup
    _sink = sink


async def notify_waiting(
    session: AsyncSession, outpost_id: str, now: datetime, *, online: bool
) -> WaitingNotice | None:
    """Take the hour to tell the runner's owner that runs wait for it, once per `NOTICE_EVERY`, and
    return the notice to deliver (`deliver`), after the caller's transaction committed the hour: a
    failure after a send would otherwise send the same notice again. Delivery is at-least-once.
    Nothing is said while a machine of the runner is online (it will claim them), when nothing waits within
    its queue bound, or within the hour of the last notice: the hour is taken by a compare-and-set on the
    outpost's row, so replicas that sweep together send one. The session is under the platform's scope."""
    if online:
        return None
    async with in_outpost_scope(session, outpost_id):
        waiting = (
            await session.execute(
                select(OutpostRun, Outpost.owner_user_id, Outpost.runs_noticed_at)
                .join(Outpost, Outpost.id == OutpostRun.outpost_id)
                .where(
                    OutpostRun.outpost_id == outpost_id,
                    OutpostRun.state == OFFERED.value,
                    OutpostRun.expires_at > now,
                    Outpost.owner_user_id.is_not(None),
                )
                .order_by(OutpostRun.expires_at, OutpostRun.id)
            )
        ).all()
        if not waiting:
            return None
        owner, last = waiting[0][1], waiting[0][2]
        was = None if last is None else _aware(last)
        if was is not None and now - was < NOTICE_EVERY:
            return None
        taken = await session.execute(
            update(Outpost)
            .where(Outpost.id == outpost_id, Outpost.runs_noticed_at.is_not_distinct_from(last))
            .values(runs_noticed_at=now)
            .execution_options(synchronize_session=False)
        )
        if taken.rowcount != 1:  # type: ignore[attr-defined]
            return None  # another replica took the hour
        return WaitingNotice(
            org_id=waiting[0][0].org_id,
            outpost_id=outpost_id,
            owner_user_id=str(owner),
            runs=tuple(
                WaitingRun(row.id, row.work_item_key, row.project_slug, _aware(row.expires_at) - now)
                for row, _, _ in waiting
            ),
            taken_at=now,
            previous=last,
        )


async def deliver(notice: WaitingNotice) -> bool:
    """Hand a notice whose hour is committed to the sink. True when sent; False when the sink raised, in
    which case the caller gives the hour back (`give_back`) in a transaction of its own."""
    try:
        await _sink.send(notice)
    except Exception as error:
        logger.warning("outpost_runs.notice_failed", outpost=notice.outpost_id, error=type(error).__name__)
        return False
    return True


async def give_back(session: AsyncSession, notice: WaitingNotice) -> None:
    """Undo the hour a notice took, unless a later one took it since. Under the platform's scope."""
    async with in_outpost_scope(session, notice.outpost_id):
        await session.execute(
            update(Outpost)
            .where(
                Outpost.id == notice.outpost_id, Outpost.runs_noticed_at.is_not_distinct_from(notice.taken_at)
            )
            .values(runs_noticed_at=notice.previous)
            .execution_options(synchronize_session=False)
        )


@dataclass(frozen=True, slots=True)
class Load:
    """What waits for a person's runner and what its machines run, as its owner's list shows it."""

    #: Offers nobody claimed yet, within their queue bound.
    waiting: int
    #: Claimed offers, by the instance that holds them.
    running: dict[str, int]


async def load(session: AsyncSession, outpost_id: str, *, now: datetime | None = None) -> Load:
    """Count the offers that wait for the outpost and those each of its instances runs. The session names
    no outpost or this one, and sees the outpost's offers (its owner's, or the platform's scope)."""
    now = now or utcnow()
    async with in_outpost_scope(session, outpost_id):
        rows = await session.execute(
            select(OutpostRun.state, OutpostRun.instance_id, func.count())
            .where(
                OutpostRun.outpost_id == outpost_id,
                (OutpostRun.state == CLAIMED.value)
                | ((OutpostRun.state == OFFERED.value) & (OutpostRun.expires_at > now)),
            )
            .group_by(OutpostRun.state, OutpostRun.instance_id)
        )
        counted = rows.all()
    waiting = sum(int(count) for state, _, count in counted if state == OFFERED.value)
    running = {
        str(holder): int(count) for state, holder, count in counted if state == CLAIMED.value and holder
    }
    return Load(waiting=waiting, running=running)


# ───────────────────────── leases that lapse, runs that close ─────────────────────────


async def lapse(session: AsyncSession, outpost_id: str, now: datetime, *, offer_id: str | None = None) -> int:
    """Close what ran out of time at an outpost: a claimed offer past its lease is `lost`, an offer nobody
    claimed past its queue bound is `expired`. Each is a compare-and-set on the state it leaves. The session
    names the outpost. Returns how many offers moved."""
    moved = 0
    for was, becomes, clock in (
        (CLAIMED, LOST, OutpostRun.lease_until),
        (OFFERED, EXPIRED, OutpostRun.expires_at),
    ):
        conditions = [OutpostRun.outpost_id == outpost_id, OutpostRun.state == was.value, clock <= now]
        if offer_id is not None:
            conditions.append(OutpostRun.id == offer_id)
        done = await session.execute(
            update(OutpostRun)
            .where(*conditions)
            .values(state=becomes.value, finished_at=now)
            .execution_options(synchronize_session=False)
        )
        moved += int(done.rowcount or 0)  # type: ignore[attr-defined]
    return moved


async def lose_held(
    session: AsyncSession, outpost_id: str, *, instance_id: str | None = None, now: datetime | None = None
) -> int:
    """A revocation loses the offers its instances held, at once (ADR 0262 §5): those of one instance, or of
    every instance of the outpost. The session names the outpost. Returns how many were lost."""
    conditions = [OutpostRun.outpost_id == outpost_id, OutpostRun.state == CLAIMED.value]
    if instance_id is not None:
        conditions.append(OutpostRun.instance_id == instance_id)
    done = await session.execute(
        update(OutpostRun)
        .where(*conditions)
        .values(state=LOST.value, finished_at=now or utcnow())
        .execution_options(synchronize_session=False)
    )
    return int(done.rowcount or 0)  # type: ignore[attr-defined]


async def close_lost(
    session: AsyncSession, outpost_id: str, now: datetime | None = None, *, offer_id: str | None = None
) -> int:
    """Close the runs of the outpost's lost offers that are still open, through ADR 0143's closure: status
    `failed`, the reason `lost`, the end date, written together, under the lock an update takes, and never
    over a result already there (`close_run`: the runner's own result, posted first, stays). The session
    names the outpost and must see the runs' rows: the platform's scope, or the run's owner's; a run it does
    not see is left for the sweep. Returns how many runs this call closed."""
    query = (
        select(OutpostRun.id)
        .join(Run, Run.id == OutpostRun.id)
        .where(
            OutpostRun.outpost_id == outpost_id,
            OutpostRun.state == LOST.value,
            OutpostRun.kind == OfferKind.STAGE_RUN.value,
            Run.status.in_(sorted(OPEN_RUN_STATUSES)),
        )
    )
    if offer_id is not None:
        query = query.where(OutpostRun.id == offer_id)
    closed = 0
    for run_id in list((await session.execute(query)).scalars()):
        run = await session.get(Run, run_id, populate_existing=True, with_for_update={"key_share": True})
        lost = StageResult.failure(
            "the person's runner that claimed this run lost it: its lease lapsed, or its machine was revoked",
            LOST_REASON,
        )
        if run is not None and close_run(run, lost, status="failed", at=now):
            closed += 1
            logger.info("outpost_runs.run_closed", run_id=run_id, outpost=outpost_id, reason=LOST_REASON)
    await session.flush()
    return closed


async def sweep_outpost(session: AsyncSession, outpost_id: str, now: datetime) -> int:
    """What the platform's sweep does at one outpost (`rendezvous.sweep`), under its scope: lapse what ran
    out of time, then close the runs of the lost offers. Returns how many offers moved."""
    moved = await lapse(session, outpost_id, now)
    await close_lost(session, outpost_id, now)
    return moved


__all__ = [
    "DEFAULT_LEASE_S",
    "DEFAULT_QUEUE_MINUTES",
    "ENV_NOT_ALLOWED",
    "LOST_REASON",
    "NOTICE_EVERY",
    "NOT_WORK_OWNER",
    "NO_RUN_DOOR",
    "TOKEN_MARGIN_MINUTES",
    "Load",
    "NotOffered",
    "NoticeSink",
    "Offer",
    "OutpostRunState",
    "WaitingNotice",
    "WaitingRun",
    "close_lost",
    "deliver",
    "give_back",
    "lapse",
    "load",
    "lose_held",
    "notify_waiting",
    "offer_run",
    "plaintext",
    "run_door_refusal",
    "set_notice_sink",
    "status",
    "sweep_outpost",
    "withdraw",
    "would_weigh",
]
