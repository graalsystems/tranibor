# SPDX-License-Identifier: Apache-2.0
"""A recipe's run proposes its writes as one batch, confirmed once, each write played once (ADR 0334 §4).

**During the run** (`record`): a write the script calls through the tool bridge never reaches the server. It
is recorded as a line of the run's batch (`WriteBatch`, created at the first write, `recording`) and answered
as data, `{"status": "proposed", ...}` (202, no action: the generated client returns it as it is). The script
gives each write a `key`, the source's id of the line, as the argument `key`; it is taken out of the
operation's arguments unless the operation itself declares one. The line's `action_key` is the SHA-256 of the
recipe's script digest, the connector, the operation and the key (`action_key`). A key whose earlier action
succeeded is answered `already_done` and its line is never proposed again; an operation the organisation's
policy forbids is refused, never recorded; past `MAX_WRITES` writes the call is refused and the run proposes
nothing.

**At the run's end** (`close`, from the make's delivery): the batch becomes ONE proposal (`waiting`, expiring
after `EXPIRES_AFTER`), or nothing (`void`) for a run that failed, wanted more than `MAX_WRITES` writes or
whose every line was already done. A run that wrote nothing has no batch.

**Confirmed once** (`confirm`) by its owner only (anyone else is answered 404), with a person's session
authenticated less than `FRESH_MINUTES` before (ADR 0278 §3), within its 7 days. The confirmation is the human
gesture each line's `human_approval` floor asks for (ADR 0282 §1): each `proposed` line becomes a governed
action (`broker.tool_action`), approved by the decision `{"by": <email>, "decision": "approve", "confirms":
true}` that `member_secrets.confirmer_of` reads, so the write is played as the confirmer
(`acting_of_confirmed`), and started once the confirmation is committed. The action's id is derived from the
line's `action_key` (`action_id`): a batch confirmed twice, or the same key confirmed from two batches, finds
the same action and plays nothing again; an attempt is a new id only after the previous one failed or was
refused. A line refused at play (forbidden since, no longer offered) does not stop the others. Each line's
outcome is its action's status (`outcome_of`).

**Refused** (`refuse`) or **expired** (`expire_due`, the task loop's pass): its lines are `not_played`.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Final

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ActionStatus, EventType
from tranibor_core import utcnow
from tranibor_core.domain import aware

from ..db.models import Action, Membership, Project, Run, User, WorkItem, WriteBatch, WriteBatchLine
from ..errors import ApiError, conflict, not_found
from ..logging import get_logger
from ..rbac import Principal
from .broker import BrokerTool
from .identity_exchange import USER_CONSENT, USER_EXCHANGE, Acting
from .recipe_tools import RecipeRun

logger = get_logger("tranibor.write_batches")

#: The most writes one batch holds (ADR 0334 §4): a run that asks for more proposes nothing.
MAX_WRITES: Final = 200
#: How long a proposed batch waits for its owner (ADR 0334 §4).
EXPIRES_AFTER: Final = timedelta(days=7)
#: How long before a batch expires its owner is told it is about to (S102-08).
EXPIRING_NOTICE_BEFORE: Final = timedelta(days=1)
#: How recent the owner's authentication must be to confirm (ADR 0334 §4, as ADR 0278 §3).
FRESH_MINUTES: Final = 15
#: The argument a recipe's write names its source's key in.
KEY: Final = "key"
#: The longest key and the longest line a person reads.
MAX_KEY: Final = 256
MAX_SUMMARY: Final = 500
#: How many attempts of one key may be played, each after the previous one failed or was refused.
MAX_ATTEMPTS: Final = 20

RECORDING: Final = "recording"
WAITING: Final = "waiting"
CONFIRMED: Final = "confirmed"
REFUSED: Final = "refused"
EXPIRED: Final = "expired"
VOID: Final = "void"
#: A line's states.
PROPOSED: Final = "proposed"
ALREADY_DONE: Final = "already_done"
PLAYED: Final = "played"
NOT_PLAYED: Final = "not_played"
#: What the script is answered (`status`), and the types of a refused write.
FULL: Final = "batch_full"
KEY_MISSING: Final = "write_key_missing"
KEY_REPEATED: Final = "write_key_repeated"
FORBIDDEN: Final = "write_forbidden"
#: Who proposes a recipe's action, as `actions.proposed_by` says it.
PROPOSER_KIND: Final = "recipe"

_NAMESPACE: Final = uuid.UUID("6c1d4e8a-2f70-5b3d-9a41-0e7f1c2b8d55")
#: An action of these statuses lets the key be played again by a new attempt.
_SETTLED_WITHOUT_EFFECT: Final = frozenset({ActionStatus.FAILED.value, ActionStatus.REJECTED.value})

__all__ = [
    "ALREADY_DONE",
    "CONFIRMED",
    "EXPIRED",
    "EXPIRES_AFTER",
    "FRESH_MINUTES",
    "KEY",
    "MAX_WRITES",
    "NOT_PLAYED",
    "PLAYED",
    "PROPOSED",
    "RECORDING",
    "REFUSED",
    "VOID",
    "WAITING",
    "Line",
    "acting_of_confirmed",
    "action_id",
    "action_key",
    "close",
    "confirm",
    "expire_due",
    "key_of",
    "lines_of",
    "mine",
    "owned",
    "record",
    "refuse",
]


def action_key(digest: str, connector: str, operation: str, key: str) -> str:
    """A write's key across runs (ADR 0334 §4): the recipe's script digest, the connector, the operation and
    the source's key, hashed. The same line proposed again next week has the same one."""
    return hashlib.sha256("\0".join((digest, connector, operation, key)).encode("utf-8")).hexdigest()


def action_id(key: str, attempt: int = 0) -> str:
    """The governed action of `attempt` of the write keyed `key`: the same for whoever confirms it."""
    return str(uuid.uuid5(_NAMESPACE, f"{key}#{attempt}"))


def _canonical(arguments: dict[str, Any]) -> str:
    return json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)


def _summary(connector: str, operation: str, key: str, arguments: dict[str, Any]) -> str:
    return f"{connector} {operation} [{key}]: {_canonical(arguments)}"[:MAX_SUMMARY]


def _refused(code: int, kind: str, sentence: str) -> tuple[int, dict[str, Any]]:
    return code, {"error": sentence, "type": kind}


def key_of(tool: BrokerTool, arguments: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    """The source's key the script gave, and the operation's arguments: without `key` unless the operation's
    own input names it."""
    value = arguments.get(KEY)
    key = str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else None
    if key is not None and not (0 < len(key) <= MAX_KEY):
        key = None
    properties = (tool.operation.input_schema or {}).get("properties") or {}
    kept = arguments if KEY in properties else {k: v for k, v in arguments.items() if k != KEY}
    return key, kept


async def _succeeded(session: AsyncSession, key: str) -> Action | None:
    """The action that made the write keyed `key`, when one did."""
    for attempt in range(MAX_ATTEMPTS):
        found = await session.get(Action, action_id(key, attempt))
        if found is None:
            return None
        if found.status == ActionStatus.SUCCEEDED.value:
            return found
    return None


async def _batch_of_run(
    session: AsyncSession, run: Run, item: WorkItem, project: Project, recipe: RecipeRun
) -> WriteBatch | None:
    """The run's batch, created at its first write; None when the run has no owner to propose it to."""
    found = (
        await session.execute(select(WriteBatch).where(WriteBatch.run_id == run.id))
    ).scalar_one_or_none()
    if found is not None or not project.owner_user_id:
        return found
    batch = WriteBatch(
        org_id=project.org_id,
        owner_user_id=project.owner_user_id,
        project_id=project.id,
        work_item_id=item.id,
        run_id=run.id,
        recipe_digest=recipe.digest,
        state=RECORDING,
    )
    try:
        async with session.begin_nested():
            session.add(batch)
            await session.flush()
    except IntegrityError:
        # Another call of the same run created it first.
        return (await session.execute(select(WriteBatch).where(WriteBatch.run_id == run.id))).scalar_one()
    return batch


async def record(
    session: AsyncSession,
    run: Run,
    item: WorkItem,
    project: Project,
    recipe: RecipeRun,
    tool: BrokerTool,
    arguments: dict[str, Any],
) -> tuple[int, dict[str, Any]]:
    """A recipe's write, recorded in its run's batch and never sent: `(status_code, result)` of the tool call.
    The arguments were checked against the operation's schema by the caller."""
    from .broker import without_confirm
    from .connectors import policy_for_project

    key, arguments = key_of(tool, arguments)
    if key is None:
        return _refused(
            422,
            KEY_MISSING,
            f"`{tool.name}` is a write: a recipe gives each write the argument `{KEY}`, the source's id of "
            f"the line (a string of at most {MAX_KEY} characters), so that the same line is never written "
            "twice",
        )
    arguments = without_confirm(tool, arguments)  # ADR 0290: the platform's
    connector, operation = tool.connector.name, tool.operation.name
    policy = await policy_for_project(session, project, connector, operation, chosen=tool.connector.id)
    if policy == "forbidden":
        return _refused(
            403,
            FORBIDDEN,
            f"`{tool.name}`: the organisation's policy forbids this operation, so a recipe never proposes it",
        )
    written = action_key(recipe.digest, connector, operation, key)
    from ..db.session import in_platform_scope

    async with in_platform_scope(session):
        batch = await _batch_of_run(session, run, item, project, recipe)
        if batch is None:
            return _refused(422, FULL, "this run has no owner to propose its writes to: nothing is recorded")
        locked = (
            await session.execute(select(WriteBatch).where(WriteBatch.id == batch.id).with_for_update())
        ).scalar_one()
        if locked.state != RECORDING:
            return _refused(409, FULL, f"this run's batch is {locked.state}: it records nothing more")
        lines = list(
            (
                await session.execute(select(WriteBatchLine).where(WriteBatchLine.batch_id == locked.id))
            ).scalars()
        )
        same = next((line for line in lines if line.action_key == written), None)
        if same is not None:
            if _canonical(same.arguments or {}) != _canonical(arguments):
                return _refused(
                    422,
                    KEY_REPEATED,
                    f"the key `{key}` already names another write of `{tool.name}` in this run: "
                    "a key names one",
                )
            return _answer(locked, same)
        if len(lines) >= MAX_WRITES:
            locked.overflowed = True
            await session.flush()
            return _refused(
                422,
                FULL,
                f"a run proposes at most {MAX_WRITES} writes: this one wanted more, so it proposes none; "
                "make the recipe write fewer lines per run (a filter, a period)",
            )
        line = WriteBatchLine(
            org_id=locked.org_id,
            owner_user_id=locked.owner_user_id,
            batch_id=locked.id,
            position=len(lines) + 1,
            connector=connector,
            operation=operation,
            arguments=arguments,
            key=key,
            action_key=written,
            summary=_summary(connector, operation, key, arguments),
            state=PROPOSED,
        )
        # A key an earlier confirmed write already made is kept as a line, never proposed again.
        done = await _succeeded(session, written)
        if done is not None:
            line.state, line.action_id = ALREADY_DONE, done.id
            line.sentence = "an earlier write of the same key was made"
        session.add(line)
        await session.flush()
        return _answer(locked, line)


def _answer(batch: WriteBatch, line: WriteBatchLine) -> tuple[int, dict[str, Any]]:
    """What the script reads of its recorded write: data, never an action."""
    said = {"batch": batch.id, "line": line.position, "key": line.key, "action_key": line.action_key}
    if line.state == ALREADY_DONE:
        return 200, {
            "status": ALREADY_DONE,
            **said,
            "message": "an earlier write of the same key was made: it is not proposed again",
        }
    return 202, {
        "status": "proposed",
        **said,
        "message": (
            "recorded in this run's batch of writes, NOT written: its owner confirms the batch once the run "
            "has ended, and only then is it written"
        ),
    }


async def close(session: AsyncSession, item: WorkItem, *, failed: bool) -> WriteBatch | None:
    """The end of a recipe's run (its make's delivery): each batch of `item` still recording becomes one
    proposal, or nothing. Replayed, it changes nothing."""
    from ..db.session import in_platform_scope

    async with in_platform_scope(session):
        batches = list(
            (
                await session.execute(
                    select(WriteBatch).where(
                        WriteBatch.work_item_id == item.id, WriteBatch.state == RECORDING
                    )
                )
            ).scalars()
        )
        latest: WriteBatch | None = None
        for batch in batches:
            proposed = [line for line in await lines_of(session, batch) if line.state == PROPOSED]
            now = utcnow()
            if failed:
                batch.state, batch.reason = VOID, "the run failed: what it called is not proposed"
            elif batch.overflowed:
                batch.state, batch.reason = VOID, f"the run wanted more than {MAX_WRITES} writes"
            elif not proposed:
                batch.state, batch.reason = VOID, "every write was already done"
            else:
                batch.state, batch.proposed_at, batch.expires_at = WAITING, now, now + EXPIRES_AFTER
            if batch.state == VOID:
                for line in proposed:
                    line.state = NOT_PLAYED
            latest = batch
        await session.flush()
        for batch in batches:
            if batch.state == WAITING:
                await _tell(session, batch, "batch_proposed")
        return latest


async def _tell(session: AsyncSession, batch: WriteBatch, kind: str) -> None:
    """Its owner is told of a batch that waits for them (S102-08, ADR 0334 §9): once each, by kind."""
    from .automations import tell_batch

    await tell_batch(session, batch, kind)


async def lines_of(session: AsyncSession, batch: WriteBatch) -> list[WriteBatchLine]:
    return list(
        (
            await session.execute(
                select(WriteBatchLine)
                .where(WriteBatchLine.batch_id == batch.id)
                .order_by(WriteBatchLine.position)
            )
        ).scalars()
    )


# -- the owner's gestures ------------------------------------------------------------------------------------


async def _member_orgs(session: AsyncSession, principal: Principal) -> set[str]:
    rows = await session.execute(select(Membership.org_id).where(Membership.user_id == principal.user_id))
    return {str(row) for row in rows.scalars()}


async def owned(session: AsyncSession, principal: Principal, batch_id: str) -> WriteBatch:
    """The batch `principal` owns, in an organisation they still belong to; 404 for anyone else."""
    found = await session.get(WriteBatch, batch_id) if 0 < len(batch_id) <= 36 else None
    if (
        found is None
        or found.owner_user_id != principal.user_id
        or found.org_id not in await _member_orgs(session, principal)
    ):
        raise not_found("Write batch", batch_id)
    return found


async def mine(session: AsyncSession, principal: Principal, *, limit: int = 50) -> list[WriteBatch]:
    """The batches `principal` owns that were proposed (or voided), the newest first."""
    rows = await session.execute(
        select(WriteBatch)
        .where(
            WriteBatch.owner_user_id == principal.user_id,
            WriteBatch.state != RECORDING,
            WriteBatch.org_id.in_(await _member_orgs(session, principal)),
        )
        .order_by(WriteBatch.created_at.desc())
        .limit(limit)
    )
    return list(rows.scalars())


def _expired(batch: WriteBatch) -> bool:
    expires = aware(batch.expires_at)
    return expires is not None and expires <= utcnow()


async def _decided(session: AsyncSession, batch: WriteBatch, state: str, principal: Principal) -> WriteBatch:
    """The batch moved from `waiting` to `state` by one conditional update: two gestures never move it
    both."""
    if batch.state == WAITING and _expired(batch):
        await _expire(session, batch)
    if batch.state != WAITING:
        raise conflict(
            f"the batch is {batch.state}: it is decided once", extra={"code": f"batch_{batch.state}"}
        )
    moved = await session.execute(
        update(WriteBatch)
        .where(WriteBatch.id == batch.id, WriteBatch.state == WAITING)
        .values(state=state, decided_at=utcnow(), decided_by=principal.email)
        .execution_options(synchronize_session=False)
    )
    if getattr(moved, "rowcount", 0) != 1:
        raise conflict("another decision on this batch has just been made", extra={"code": "batch_decided"})
    await session.refresh(batch)
    return batch


async def refuse(session: AsyncSession, principal: Principal, batch: WriteBatch) -> WriteBatch:
    """The owner refuses the batch: nothing of it is written."""
    batch = await _decided(session, batch, REFUSED, principal)
    for line in await lines_of(session, batch):
        if line.state == PROPOSED:
            line.state = NOT_PLAYED
    await session.flush()
    return batch


async def confirm(session: AsyncSession, principal: Principal, batch: WriteBatch, age: int) -> WriteBatch:
    """The owner confirms the batch once; each proposed line is played once as a governed action, approved by
    this confirmation, and a line refused at play does not stop the others."""
    from .ask_sources import person_reach

    batch = await _decided(session, batch, CONFIRMED, principal)
    space = await session.get(Project, batch.project_id)
    if space is None:
        raise not_found("Write batch", batch.id)
    offered, _ = await person_reach(session, space, principal.user_id)
    for line in await lines_of(session, batch):
        if line.state == PROPOSED:
            await _play(
                session,
                space,
                batch,
                line,
                offered.get(f"{line.connector}__{line.operation}"),
                principal,
                age,
            )
    await session.flush()
    return batch


async def _play(
    session: AsyncSession,
    space: Project,
    batch: WriteBatch,
    line: WriteBatchLine,
    tool: BrokerTool | None,
    principal: Principal,
    age: int,
) -> None:
    """One line, played once: its key's action found or proposed and approved by the confirmation."""
    if tool is None or not tool.is_write:
        line.state = REFUSED
        line.sentence = f"`{line.connector}__{line.operation}` is no longer a write you may propose in Ask"
        return
    for attempt in range(MAX_ATTEMPTS):
        found = await session.get(Action, action_id(line.action_key, attempt))
        if found is not None and found.status in _SETTLED_WITHOUT_EFFECT:
            continue
        if found is not None:
            # The key's write is made, or on its way, by a confirmation already given: never twice.
            line.action_id = found.id
            line.state = ALREADY_DONE if found.status == ActionStatus.SUCCEEDED.value else PLAYED
            if line.state == ALREADY_DONE:
                line.sentence = "an earlier write of the same key was made"
            return
        try:
            async with session.begin_nested():
                action = await _approved_action(
                    session, space, batch, line, tool, action_id(line.action_key, attempt), principal, age
                )
        except IntegrityError:
            continue  # confirmed from another batch at the same instant: that one is the key's action
        except ApiError as refused:
            line.state, line.sentence = REFUSED, refused.detail
            return
        line.action_id, line.state = action.id, PLAYED
        return
    line.state, line.sentence = REFUSED, f"the key was attempted {MAX_ATTEMPTS} times"


async def _approved_action(
    session: AsyncSession,
    space: Project,
    batch: WriteBatch,
    line: WriteBatchLine,
    tool: BrokerTool,
    identifier: str,
    principal: Principal,
    age: int,
) -> Action:
    from ..temporal import action_id as workflow_id
    from .actions import start_once_committed
    from .broker import tool_action
    from .events import persist_event
    from .member_secrets import CONFIRMS

    action: Action = await tool_action(
        session,
        space,
        tool,
        dict(line.arguments or {}),
        action_id=identifier,
        proposed_by={
            "kind": PROPOSER_KIND,
            "id": f"recipe:{batch.recipe_digest[:12]}",
            "run_id": batch.run_id,
            "batch_id": batch.id,
        },
        justification=(
            f"proposed by a recipe's run {batch.run_id} as line {line.position} of its batch {batch.id} "
            f"(key `{line.key}`), confirmed by its owner"
        ),
        run_id=batch.run_id,
        work_item_id=batch.work_item_id,
        decided_by="caller",
    )
    action.status = ActionStatus.APPROVED.value
    action.temporal_wf_id = workflow_id(action.id)
    action.decisions = [
        {
            "by": principal.email,
            "decision": "approve",
            CONFIRMS: True,
            "reason": f"confirmed with its batch {batch.id}",
            "batch": batch.id,
            "at": utcnow().isoformat(),
            "auth_age_seconds": age,
        }
    ]
    await persist_event(
        session,
        EventType.ACTION_DECIDED,
        project_id=space.id,
        work_item_id=action.work_item_id,
        project_slug=space.slug,
        subject=action.id,
        decision="approve",
        by=principal.email,
        status=action.status,
    )
    await session.flush()
    start_once_committed(session, action)
    return action


# -- what each line became -----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Line:
    """A line as its owner reads it: its state and, once played, its outcome and the server's sentence."""

    row: WriteBatchLine
    outcome: str
    sentence: str | None


_OUTCOMES: Final = {
    ActionStatus.SUCCEEDED.value: "written",
    ActionStatus.FAILED.value: "failed",
    ActionStatus.REJECTED.value: "refused",
    ActionStatus.IN_DOUBT.value: "in_doubt",
}


async def outcome_of(session: AsyncSession, batch: WriteBatch) -> list[Line]:
    """Each line of the batch with its outcome: `waiting`, `already_done`, `not_played`, `refused`, or, once
    played, its action's: `written`, `failed`, `refused`, `in_doubt`, else `playing`."""
    lines: list[Line] = []
    for row in await lines_of(session, batch):
        if row.state == PLAYED and row.action_id:
            action = await session.get(Action, row.action_id)
            status = action.status if action is not None else ""
            lines.append(
                Line(row, _OUTCOMES.get(status, "playing"), action.error if action is not None else None)
            )
        elif row.state == PROPOSED:
            lines.append(Line(row, "waiting", None))
        else:
            lines.append(Line(row, row.state, row.sentence))
    return lines


# -- the expiry ----------------------------------------------------------------------------------------------


async def _expire(session: AsyncSession, batch: WriteBatch) -> None:
    batch.state = EXPIRED
    batch.reason = f"not confirmed within {EXPIRES_AFTER.days} days"
    for line in await lines_of(session, batch):
        if line.state == PROPOSED:
            line.state = NOT_PLAYED
    await session.flush()


async def expire_due(session: AsyncSession) -> int:
    """The task loop's pass (platform scope): a batch not confirmed within `EXPIRES_AFTER` expires, and one
    still recording that long after its run began (its make never delivered) proposes nothing."""
    now = utcnow()
    waiting = (
        await session.execute(
            select(WriteBatch).where(WriteBatch.state == WAITING, WriteBatch.expires_at <= now)
        )
    ).scalars()
    count = 0
    for batch in list(waiting):
        await _expire(session, batch)
        count += 1
    stale = (
        await session.execute(
            select(WriteBatch).where(
                WriteBatch.state == RECORDING, WriteBatch.created_at <= now - EXPIRES_AFTER
            )
        )
    ).scalars()
    for batch in list(stale):
        batch.state, batch.reason = VOID, "its run never ended: nothing it called is proposed"
        count += 1
    await session.flush()
    # The day before a batch expires, its owner is told once more (S102-08, ADR 0334 §9).
    expiring = (
        await session.execute(
            select(WriteBatch).where(
                WriteBatch.state == WAITING, WriteBatch.expires_at <= now + EXPIRING_NOTICE_BEFORE
            )
        )
    ).scalars()
    for batch in list(expiring):
        await _tell(session, batch, "batch_expiring")
    if count:
        logger.info("write_batches.expired", count=count)
    return count


# -- the identity a confirmed write is played under ----------------------------------------------------------


async def acting_of_confirmed(session: AsyncSession, action: Any, instance: Any) -> Acting | None:
    """Who a recipe's confirmed write is made as (ADR 0334 §4): its confirmer, in the person's mode Ask calls
    the connector in, when the connector declares one; None otherwise (any other action, or a connector called
    in its own identity, the confirmer's member secrets still sent by `person_of_action`). A confirmer who is
    no longer a member is an empty person, whose exchange fails: never the connector's own identity."""
    from .ask_sources import reach_identity
    from .member_secrets import confirmer_of, person_of_action

    proposed_by = getattr(action, "proposed_by", None) or {}
    if proposed_by.get("kind") != PROPOSER_KIND or confirmer_of(action) is None:
        return None
    mode = reach_identity(instance)
    if mode not in (USER_EXCHANGE, USER_CONSENT):
        return None
    user_id = await person_of_action(session, action, instance.org_id)
    user = await session.get(User, user_id) if user_id else None
    return Acting(
        USER_CONSENT if mode == USER_CONSENT else USER_EXCHANGE,
        user_id=user.id if user is not None else "",
        subject=(user.oidc_sub or user.id) if user is not None else "",
        org_id=instance.org_id,
        actor=PROPOSER_KIND,
    )
