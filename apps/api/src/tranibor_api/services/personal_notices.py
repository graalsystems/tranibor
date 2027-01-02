# SPDX-License-Identifier: Apache-2.0
"""A person is told in person, by a link (ADR 0246): the notice outbox, its payload and its delivery.

- **`queue`** writes one row per (person, kind, reference) in the act's own transaction, inside a savepoint:
  its own failure is logged (`notice.queue_failed`) and the act commits. Nothing is sent from the act.
- **`payload_of`** is the one place a notice's words are built, for every channel: a closed title per kind, a
  line of references (the project's slug and the work item's key), a link on the organisation's console
  address. A step's notice also says what is asked, the work item's title and when the answer is expected
  (`notice_steps`). Never a step's question or an event's text; a marked work item (ADR 0114 §6) gets
  `WITHHELD` as its line and nothing more. `shared_artifact_of` is the same for an artifact shared with the
  person (`artifact_shared`, ADR 0295 §11): its line is a fixed sentence, never the artifact's title or
  content.
  `version_ready_of` tells an artifact's owner that a later version waits for them to publish it
  (`artifact_version_ready`, ADR 0335), or that a scheduled run of their automation wrote one (ADR 0356 §6),
  readers or not: its line names the output and version numbers.
- **`promotion_notice_of`** tells whoever decides a personal agent's promotion that it waits for them, and its
  owner that it was accepted or refused (ADR 0348 §13): a fixed line, never the agent's description, the
  owner's message or the refusal's reason, which are read behind the link.
- **`tell_the_step`** tells the person a step names and, when its group may answer it, each member of that
  group who may decide it (ADR 0246, amendment of 2026-12-24).
- **`deliver_due`** is the API loop's: it claims the rows due (`FOR UPDATE SKIP LOCKED`), closes `moot` the
  ones whose thing no longer waits for the person, and tries the person's channels in their order. A channel
  answers `sent`, `not_reachable` (the next channel at once) or fails (retried with a growing delay, five
  attempts, then the next channel). A row no channel took is closed `undelivered`: recorded, never silent.
  More than `SEVERAL_ABOVE` rows due for one person in one pass become one message of kind `several`.

A channel is `web_push`, the installation's own (ADR 0194's sender, not plugged in here: always
`not_reachable`), or the name of one of the organisation's connectors whose type declares `notifies.person`
(ADR 0294 §1, §2): no provider is named in this module. Nobody types a destination: it is the address the
person signs in with, or the id of their VERIFIED linked account in the connector's own instance. The
organisation lists the connectors it offers, in order, in `organizations.settings["notice_connectors"]`,
written by `PUT /orgs/{org}/notice-connectors`; `offered` is what its members may put in their order.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final, Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import ConnectorTypeSpec, offered_connector_types, spec_of
from tranibor_adapters.errors import NotReachableError
from tranibor_adapters.notices import NoticeSpec, send_notice
from tranibor_core import Message, utcnow
from tranibor_core.restricted import WITHHELD, is_marked

from ..config import get_settings
from ..db.models import (
    HumanRequest,
    LinkedAccount,
    Membership,
    NoticeChannel,
    Organization,
    OrgConnector,
    PersonalNotice,
    Project,
    PushSubscription,
    User,
    WorkItem,
)
from ..db.models.gateway import ModelRequestRow
from ..db.models.notices import MOOT, QUEUED, SENT, UNDELIVERED
from ..db.session import in_platform_scope, release_connection, session_scope
from ..extensions import declared_notice_kind
from ..logging import get_logger
from ..tenant_host import org_base_url
from .human_assignee import StepAssignee, assignee_of_the_request, sla_passed
from .human_groups import members_of_group
from .notice_steps import FACTS, SAID, said_of
from .notice_words import language_of, translated
from .work_failure import died

log = get_logger("tranibor.personal_notices")

#: The kinds this build queues and delivers; an extension declares its own beside them (ADR 0364).
#: ADR 0246 §1 lists six; each of the others joins with the story
#: that queues it (proposals S89-67, event notices S89-66, offers S89-76 on, waiting runs S89-55), with its
#: title and its line here.
HUMAN_STEP: Final = "human_step"
HUMAN_STEP_REMINDER: Final = "human_step_reminder"
#: An artifact shared with the person (S95-06, ADR 0295 §11): its reference is the artifact's id, so the
#: same artifact shared with them again tells them once.
ARTIFACT_SHARED: Final = "artifact_shared"
#: What someone shared has a new owner, this person, because the former one left the organisation (ADR 0295
#: §7, amended). Its reference is the artifact's id and who left.
ARTIFACT_HANDED_OVER: Final = "artifact_handed_over"
#: A start asked while a work item was blocked will not happen by itself: one of its blockers ended without
#: being done (S96-03, ADR 0308 §2). Its reference is the waiting work item's id and the blocker's.
DEPENDENCY_ABANDONED: Final = "dependency_abandoned"
#: A later version of an artifact its owner shares waits for them to publish it (S103-02, ADR 0335 point 4),
#: or a scheduled run wrote a version, readers or not (S108-05, ADR 0356 §6): its reference is the artifact's
#: id and that version, so each version tells its owner once.
ARTIFACT_VERSION_READY: Final = "artifact_version_ready"
#: An automation's run failed, its schedule stopped, its batch of writes waits, or expires tomorrow (S102-08,
#: ADR 0334 §9). Their reference is the run's work item, the schedule's stop, and the batch.
AUTOMATION_FAILED: Final = "automation_failed"
AUTOMATION_STOPPED: Final = "automation_stopped"
BATCH_PROPOSED: Final = "batch_proposed"
BATCH_EXPIRING: Final = "batch_expiring"
#: An administrator suspended the person's automation, or resumed it (S108-03, ADR 0356 §4). Their reference
#: is the schedule and the suspension's instant, so each gesture tells once.
AUTOMATION_SUSPENDED: Final = "automation_suspended"
AUTOMATION_RESUMED: Final = "automation_resumed"
#: The owner's agreement to an automation's reads ends soon (S108-06, ADR 0356 §8): its reference is the
#: delegation's id, so each agreement tells them once.
AUTOMATION_AGREEMENT_ENDING: Final = "automation_agreement_ending"
AUTOMATION_KINDS: Final = (
    AUTOMATION_FAILED,
    AUTOMATION_STOPPED,
    BATCH_PROPOSED,
    BATCH_EXPIRING,
    AUTOMATION_SUSPENDED,
    AUTOMATION_RESUMED,
    AUTOMATION_AGREEMENT_ENDING,
)
#: A code session ended without its person: it stopped beating or reached its expiry (S104-06, ADR 0344 §6).
#: Its reference is the session's id.
CODE_SESSION_EXPIRED: Final = "code_session_expired"
#: A work item of the person's space was stopped because nothing had moved for a day (S105-08, ADR 0348 §9).
#: Its reference is the work item's id, so it is told once.
RUN_STALE: Final = "run_stale"
#: A work item of the person stopped on an error and will not move until it is restarted. Its reference
#: is the work item's id and the interpreter's run, so each stop is told once.
WORK_STOPPED: Final = "work_stopped"
#: A personal agent's owner asks for its promotion: whoever decides it is told it waits for them; once it
#: is accepted or refused, its owner is told (S105-20, ADR 0348 §13). Their reference is the request's id,
#: so each request tells each person once.
AGENT_PROMOTION_ASKED: Final = "agent_promotion_asked"
AGENT_PROMOTION_ACCEPTED: Final = "agent_promotion_accepted"
AGENT_PROMOTION_REFUSED: Final = "agent_promotion_refused"
PROMOTION_KINDS: Final = (AGENT_PROMOTION_ASKED, AGENT_PROMOTION_ACCEPTED, AGENT_PROMOTION_REFUSED)
#: The person's account at a source that renews no token ends soon (S100-23, ADR 0388). Its reference is the
#: account's id and the instant it ends, so each connection tells once.
ACCOUNT_ENDING: Final = "account_ending"
#: Two notices to whoever administers the platform (ADR 0100, amended). A directory withdrew an organisation's
#: last administrator: its reference is the membership that ended. A sign-in no longer gives them the role,
#: which was kept: its reference is the membership and the month, so a lasting doubt is told again.
NO_ADMINISTRATOR_LEFT: Final = "no_administrator_left"
LAST_ADMINISTRATOR_KEPT: Final = "last_administrator_kept"
#: A member asked for a model in a project, told to the organisation's administrators; and their request was
#: approved or refused, told to them (S106-42, ADR 0384). The reference of both is the request's id.
MODEL_REQUESTED: Final = "model_requested"
MODEL_REQUEST_DECIDED: Final = "model_request_decided"
SEVERAL: Final = "several"
KINDS: Final = (
    HUMAN_STEP,
    HUMAN_STEP_REMINDER,
    ARTIFACT_SHARED,
    ARTIFACT_HANDED_OVER,
    DEPENDENCY_ABANDONED,
    ARTIFACT_VERSION_READY,
    *AUTOMATION_KINDS,
    CODE_SESSION_EXPIRED,
    RUN_STALE,
    WORK_STOPPED,
    *PROMOTION_KINDS,
    ACCOUNT_ENDING,
    NO_ADMINISTRATOR_LEFT,
    LAST_ADMINISTRATOR_KEPT,
    MODEL_REQUESTED,
    MODEL_REQUEST_DECIDED,
)

TITLES: Final = {
    HUMAN_STEP: "A step is waiting for you",
    HUMAN_STEP_REMINDER: "A step is still waiting for you",
    ARTIFACT_SHARED: "An artifact was shared with you",
    ARTIFACT_HANDED_OVER: "An artifact is now yours",
    DEPENDENCY_ABANDONED: "A work item will not start by itself",
    ARTIFACT_VERSION_READY: "A new version is ready to publish",
    AUTOMATION_FAILED: "A run of your automation failed",
    AUTOMATION_STOPPED: "The schedule of your automation stopped",
    BATCH_PROPOSED: "Your automation proposes writes",
    BATCH_EXPIRING: "Your automation's writes expire tomorrow",
    AUTOMATION_SUSPENDED: "An administrator suspended your automation",
    AUTOMATION_RESUMED: "An administrator resumed your automation",
    AUTOMATION_AGREEMENT_ENDING: "Your agreement to an automation's reads ends soon",
    CODE_SESSION_EXPIRED: "Your code session ended",
    RUN_STALE: "A run in your space was stopped",
    WORK_STOPPED: "Your work stopped on an error",
    AGENT_PROMOTION_ASKED: "An agent's promotion waits for your decision",
    AGENT_PROMOTION_ACCEPTED: "Your agent's promotion was accepted",
    AGENT_PROMOTION_REFUSED: "Your agent's promotion was refused",
    ACCOUNT_ENDING: "One of your connected accounts ends soon",
    NO_ADMINISTRATOR_LEFT: "An organisation has no administrator left",
    LAST_ADMINISTRATOR_KEPT: "The last administrator of an organisation is in doubt",
    MODEL_REQUESTED: "A model was asked for",
    MODEL_REQUEST_DECIDED: "Your request for a model was decided",
    SEVERAL: "Several things are waiting for you",
}
#: The line of an `artifact_shared` notice: the same for every artifact, since nothing of it is said.
ARTIFACT_SHARED_LINE: Final = "Open it in the console to read its published version."
#: The lines of an automation's notices: fixed, since what failed and why are said on its page, behind the
#: link, to its owner alone (the server's answer or the script's output never travels on a channel).
AUTOMATION_LINES: Final = {
    AUTOMATION_FAILED: "Open it in the console to read what went wrong and run it again.",
    AUTOMATION_STOPPED: "Open it in the console to read why, and set the schedule again once settled.",
    BATCH_PROPOSED: "Nothing is written until you confirm them in the console.",
    BATCH_EXPIRING: "Confirm them in the console today, or they expire unwritten.",
    AUTOMATION_SUSPENDED: "Nothing runs on its schedule. Open it in the console to read why.",
    AUTOMATION_RESUMED: "Its schedule goes on as you set it. Open it in the console to check it.",
    AUTOMATION_AGREEMENT_ENDING: "Renew it in the console to keep its scheduled runs going.",
}
#: The lines of a promotion's notices: fixed, since the owner's message and the refusal's reason are read on
#: the agent's page, behind the link, by whoever may read them.
PROMOTION_LINES: Final = {
    AGENT_PROMOTION_ASKED: "Open it in the console to read the agent, then accept or refuse it.",
    AGENT_PROMOTION_ACCEPTED: "Open it in the console to see where it is shared now.",
    AGENT_PROMOTION_REFUSED: "Open it in the console to read why.",
}

#: The installation's own channel; a connector's name holds no underscore, so none can take it.
WEB_PUSH: Final = "web_push"
SETTING: Final = "notice_connectors"
MAX_ATTEMPTS: Final = 5
BACKOFF_S: Final = 60
BATCH: Final = 200
#: A claimed row is leased this long: its owner commits each result as it goes, and a crash leaves the rest
#: to come due again after the lease.
LEASE_S: Final = 300
SEVERAL_ABOVE: Final = 3
#: A `several` message names this many of the things that wait; its line counts them all.
SEVERAL_NAMED: Final = 8
Outcome = Literal["sent", "not_reachable"]


# ───────────────────────────────── the payload ──────────────────────────────────


def payload_of(
    kind: str, *, project_slug: str, tracker_key: str, url: str, marked: bool, request_id: str | None = None
) -> dict[str, Any]:
    """The notice's words, for every channel: a title from the closed table, one line of references, a link.

    It takes no content: a step's question, a work item's title, an event's text have no parameter here."""
    if kind not in TITLES or kind == SEVERAL:
        raise ValueError(f"`{kind}` is not a personal notice kind")
    line = WITHHELD if marked else f"{project_slug} · {tracker_key}"
    return {
        "kind": kind,
        "title": TITLES[kind],
        "line": line,
        "url": url,
        "refs": {"request_id": request_id} if request_id else {},
    }


def no_administrator_left_of(*, slug: str, url: str) -> dict[str, Any]:
    """The words of a `no_administrator_left` notice: the organisation, and what to do. Nobody is named."""
    return {
        "kind": NO_ADMINISTRATOR_LEFT,
        "title": TITLES[NO_ADMINISTRATOR_LEFT],
        "line": f"{slug}: name another one.",
        "url": url,
        "refs": {},
        "words": {"key": "no_administrator_left", "params": {"organisation": slug}},
    }


def last_administrator_kept_of(*, slug: str, url: str, membership_id: str) -> dict[str, Any]:
    """The words of a `last_administrator_kept` notice: the organisation, what happened, what to do. Nobody is
    named."""
    return {
        "kind": LAST_ADMINISTRATOR_KEPT,
        "title": TITLES[LAST_ADMINISTRATOR_KEPT],
        "line": f"{slug}: the identity provider no longer gives them the role, which was kept. "
        "Have their group restored, or name another administrator.",
        "url": url,
        "refs": {"membership_id": membership_id},
        "words": {"key": "last_administrator_kept", "params": {"organisation": slug}},
    }


def shared_artifact_of(*, artifact_id: str, url: str) -> dict[str, Any]:
    """The words of an `artifact_shared` notice (ADR 0295 §11): the closed title, a fixed line and a link.

    It takes no content: the artifact's title, its owner's name and what it says have no parameter here.
    `refs` holds the artifact's id, which the delivery reads to ask whether the person still reads it
    (`_still_waits`)."""
    return {
        "kind": ARTIFACT_SHARED,
        "title": TITLES[ARTIFACT_SHARED],
        "line": ARTIFACT_SHARED_LINE,
        "url": url,
        "refs": {"artifact_id": artifact_id},
    }


def handed_over_of(*, artifact_id: str, url: str, title: str, restricted: bool) -> dict[str, Any]:
    """The words of an `artifact_handed_over` notice: the closed title, a line that names the artifact by
    the title its readers are shown and says why it is theirs, and a link. It takes no content and nobody's
    name; for a restricted version the line is withheld, as a marked work item's is (ADR 0114 §6)."""
    line = f"{title}: the person who shared it left the organisation, so you hold it now."
    words = {"words": {"key": "handed_over", "params": {"title": title}}}
    return {
        "kind": ARTIFACT_HANDED_OVER,
        "title": TITLES[ARTIFACT_HANDED_OVER],
        "line": WITHHELD if restricted else line,
        "url": url,
        "refs": {"artifact_id": artifact_id},
        **({} if restricted else words),
    }


def version_ready_of(
    *,
    artifact_id: str,
    url: str,
    name: str,
    version: int,
    published: int | None,
    scheduled: bool = False,
    check_failed: bool = False,
) -> dict[str, Any]:
    """The words of an `artifact_version_ready` notice (ADR 0335 point 4), told to the artifact's OWNER: a
    closed title, a line that names the output and version numbers, and a link to the artifact's page, where
    one button publishes that version. `name` is an output's file name, with its task's for a task's head:
    never the artifact's content. `published` is the version its readers read, `None` when nobody reads it,
    which only a `scheduled` run's notice says (ADR 0356 §6). `refs` holds what the delivery reads to ask
    whether that version still waits, and to say its readers as they are then (`_still_behind`)."""
    line = f"Version {version} of {name} is ready"
    if published is not None:
        line += f"; its readers still read version {published}"
    line += "."
    if check_failed:
        line += " Its check found problems: open it before you use it."
    key = "version_ready" if published is not None else "version_ready_unread"
    if check_failed:
        key += "_check_failed"
    refs: dict[str, Any] = {"artifact_id": artifact_id, "version": version}
    if scheduled:
        refs.update(scheduled=True, name=name, check_failed=check_failed)
    return {
        "kind": ARTIFACT_VERSION_READY,
        # With no reader there is nothing to publish: the title does not say there is.
        "title": TITLES[ARTIFACT_VERSION_READY] if published is not None else "A new version is ready",
        "line": line,
        "words": {
            "key": key,
            "params": {"version": version, "name": name, "published": published},
        },
        "url": url,
        "refs": refs,
    }


def automation_notice_of(kind: str, *, url: str, refs: dict[str, str]) -> dict[str, Any]:
    """The words of an automation's notice (S102-08, ADR 0334 §9): the closed title, a fixed line and a link
    to its page. It takes no content: neither the artifact's title, the server's answer nor the script's
    output have a parameter here. `refs` holds the ids the delivery reads (`batch_id`: whether the batch
    still waits)."""
    if kind not in AUTOMATION_LINES:
        raise ValueError(f"`{kind}` is not an automation's notice")
    return {"kind": kind, "title": TITLES[kind], "line": AUTOMATION_LINES[kind], "url": url, "refs": refs}


def promotion_notice_of(kind: str, *, url: str, request_id: str) -> dict[str, Any]:
    """The words of a personal agent's promotion notice (S105-20, ADR 0348 §13): the closed title, a fixed
    line and a link to the agent's promotion card. It takes no content: neither the agent's name or
    description, the owner's message nor the refusal's reason have a parameter here. `refs` holds the
    request's id, which the delivery reads to ask whether it still waits for the person
    (`agent_promotions.still_told`)."""
    if kind not in PROMOTION_LINES:
        raise ValueError(f"`{kind}` is not a promotion's notice")
    return {
        "kind": kind,
        "title": TITLES[kind],
        "line": PROMOTION_LINES[kind],
        "url": url,
        "refs": {"promotion_id": request_id},
    }


def code_session_expired_of(*, url: str, project_slug: str, tracker_key: str | None) -> dict[str, Any]:
    """The words of a `code_session_expired` notice (S104-06): the closed title, the project and the work
    item's key, and what became of them. It takes no content: no prompt, no file, no spend."""
    held = f" · {tracker_key} stays paused" if tracker_key else ""
    return {
        "kind": CODE_SESSION_EXPIRED,
        "title": TITLES[CODE_SESSION_EXPIRED],
        "line": f"{project_slug}{held}: its key and token are revoked.",
        "words": {
            "key": "code_session_held" if tracker_key else "code_session",
            "params": {"project": project_slug, "item": tracker_key},
        },
        "url": url,
        "refs": {},
    }


def stale_run_of(*, url: str, tracker_key: str, hours: int, marked: bool) -> dict[str, Any]:
    """The words of a `run_stale` notice (S105-08, ADR 0348 §9): the closed title, the work item's key and
    why it was stopped. It takes no content: no title, no step, no output; a marked work item (ADR 0114 §6)
    gets `WITHHELD` as its line, as `payload_of` does."""
    line = WITHHELD if marked else f"{tracker_key}: nothing had moved for {hours} hours."
    words = {} if marked else {"words": {"key": "run_stale", "params": {"item": tracker_key, "hours": hours}}}
    return {"kind": RUN_STALE, "title": TITLES[RUN_STALE], "line": line, "url": url, "refs": {}, **words}


def stopped_work_of(*, url: str, tracker_key: str, work_item_id: str, marked: bool) -> dict[str, Any]:
    """The words of a `work_stopped` notice: the closed title, the work item's key, what to do, and a link to
    its page. It takes no content: neither the title nor the error's text have a parameter here; a marked
    work item (ADR 0114 §6) gets `WITHHELD` as its line."""
    line = WITHHELD if marked else f"{tracker_key}: open it and restart it."
    refs = {"work_item_id": work_item_id}
    words = {} if marked else {"words": {"key": "work_stopped", "params": {"item": tracker_key}}}
    title = TITLES[WORK_STOPPED]
    return {"kind": WORK_STOPPED, "title": title, "line": line, "url": url, "refs": refs, **words}


def model_requested_of(*, url: str, project_slug: str, request_id: str) -> dict[str, Any]:
    """The words of a `model_requested` notice (S106-42): the closed title, the project and a link. It takes
    no content: not the reason, not who asks. `refs` holds the request, which the delivery reads to ask
    whether it still waits."""
    return {
        "kind": MODEL_REQUESTED,
        "title": TITLES[MODEL_REQUESTED],
        "line": f"{project_slug}: a request for a model waits for your decision.",
        "url": url,
        "refs": {"model_request_id": request_id},
        "words": {"key": "model_requested", "params": {"project": project_slug}},
    }


def model_request_decided_of(
    *, url: str, project_slug: str, model_name: str, approved: bool
) -> dict[str, Any]:
    """The words of a `model_request_decided` notice (S106-42): the closed title, the project, the model and
    what was decided. The administrator's reason has no parameter: it is read in the console."""
    said = "approved" if approved else "refused"
    return {
        "kind": MODEL_REQUEST_DECIDED,
        "title": TITLES[MODEL_REQUEST_DECIDED],
        "line": f"{project_slug} · {model_name}: {said}.",
        "url": url,
        "refs": {},
        "words": {"key": f"model_request_{said}", "params": {"project": project_slug, "model": model_name}},
    }


def account_ending_of(*, url: str, connector: str, account_id: str, ends: datetime) -> dict[str, Any]:
    """The words of an `account_ending` notice (S100-23): the closed title, the connector's name, the day the
    connection ends (UTC) and a link to the page that connects it again. The person's name at the source has
    no parameter here. `refs` holds what the delivery reads to ask whether that connection is still the one
    they have."""
    day = f"{ends:%Y-%m-%d}"
    return {
        "kind": ACCOUNT_ENDING,
        "title": TITLES[ACCOUNT_ENDING],
        "line": f"{connector}: connect it again before {day} to keep using it.",
        "words": {"key": "account_ending", "params": {"connector": connector, "day": day}},
        "url": url,
        "refs": {"account_id": account_id, "ends": int(ends.timestamp())},
    }


def several_of(count: int, url: str, named: dict[str, str] | None = None) -> dict[str, Any]:
    """One message for what is due in numbers: the count, a link to the console, and the steps among them by
    their work item (`named`: its reference and its title)."""
    return {
        "kind": SEVERAL,
        "title": TITLES[SEVERAL],
        "line": f"{count} things are waiting for you.",
        "words": {"key": "several", "params": {"count": count}},
        "url": url,
        "refs": {},
        **({"named": named} if named else {}),
    }


def payload_of_test(url: str) -> dict[str, Any]:
    """What an administrator sends themself to try a channel: no reference, nothing waits behind it."""
    return {
        "kind": "test",
        "title": "Test notice",
        "line": "Personal notices reach you on this channel.",
        "url": url,
        "refs": {},
    }


# ───────────────────────────────── queueing ─────────────────────────────────────


async def queue(
    session: AsyncSession,
    *,
    org_id: str,
    user_id: str,
    kind: str,
    reference: str,
    payload: dict[str, Any],
    now: datetime | None = None,
) -> bool:
    """Queue one notice; `True` when a row was written or a `moot` one reopened. A second call with the same
    person, kind and reference writes nothing (the unique constraint is the guard). It never raises: a failure
    is logged and the caller's act goes on."""
    if kind not in KINDS and declared_notice_kind(kind) is None:
        log.warning("notice.queue_failed", kind=kind, error="unknown kind")
        return False
    try:
        async with session.begin_nested(), in_platform_scope(session):
            stand = (
                await session.execute(
                    select(PersonalNotice).where(
                        PersonalNotice.user_id == user_id,
                        PersonalNotice.kind == kind,
                        PersonalNotice.reference == reference,
                    )
                )
            ).scalar_one_or_none()
            if stand is not None:
                if stand.status != MOOT:
                    return False  # told, waiting to be told, or given up on: once is enough
                # It closed `moot` because the thing stopped waiting for the person (a request moved to
                # someone else); it waits for them again (moved back), so they are told after all.
                stand.status = QUEUED
                stand.closed_at = None
                stand.channel_index = 0
                stand.attempts = 0
                stand.payload = payload
                stand.next_attempt_at = now or utcnow()
                await session.flush()
                return True
            session.add(
                PersonalNotice(
                    org_id=org_id,
                    user_id=user_id,
                    kind=kind,
                    reference=reference,
                    payload=payload,
                    next_attempt_at=now or utcnow(),
                )
            )
            await session.flush()
        return True
    except IntegrityError:
        return False  # another replica queued it first
    except Exception as error:  # a notice never fails the act
        log.warning("notice.queue_failed", kind=kind, error=f"{type(error).__name__}: {error}"[:200])
        return False


async def stands(session: AsyncSession, user_id: str, kind: str, reference: str) -> bool:
    """Whether the person has a row for this notice, whatever became of it."""
    async with in_platform_scope(session):
        found = await session.execute(
            select(PersonalNotice.id).where(
                PersonalNotice.user_id == user_id,
                PersonalNotice.kind == kind,
                PersonalNotice.reference == reference,
            )
        )
        return found.first() is not None


async def member_by_address(session: AsyncSession, org_id: str, address: str) -> User | None:
    """The member of the organisation an address names, or `None`."""
    async with in_platform_scope(session):
        return (
            await session.execute(
                select(User)
                .join(Membership, Membership.user_id == User.id)
                .where(Membership.org_id == org_id, func.lower(User.email) == address.strip().lower())
                .limit(1)
            )
        ).scalar_one_or_none()


async def tell_the_step(
    session: AsyncSession,
    *,
    item: WorkItem,
    row: HumanRequest,
    kind: str = HUMAN_STEP,
    assignee: StepAssignee | None = None,
) -> bool:
    """Queue the notices of a request (`assignee`, else the request's own): for the person it names and, when
    its group may answer it now (no person named, or their SLA passed), for each member of the group who may
    decide it. A group member is told once per request, as `human_step`, whatever `kind` says: the reminder is
    the named person's. An address that names no member is journaled `notice.no_addressee`. Never raises."""
    try:
        who = assignee if assignee is not None else await assignee_of_the_request(session, item, row)
        if who is None or not (who.user or who.group):
            return False
        project = await session.get(Project, item.project_id)
        if project is None:
            return False
        person = await member_by_address(session, project.org_id, who.user) if who.user else None
        if who.user and person is None:
            log.info("notice.no_addressee", request_id=row.id, kind=kind)
        recipients: list[tuple[str, str]] = [(person.id, kind)] if person is not None else []
        if who.group and (who.user is None or sla_passed(row)):
            named = person.id if person is not None else None
            recipients += [
                (user_id, HUMAN_STEP)
                for user_id in await _group_to_tell(session, project, row, who.group)
                if user_id != named
            ]
        if project.app_person_id is not None:
            recipients = [each for each in recipients if each[0] == project.app_person_id]
        if not recipients:
            return False
        organisation = await session.get(Organization, project.org_id)
        base = await org_base_url(organisation.slug if organisation is not None else None)
        told = False
        for user_id, its_kind in recipients:
            payload = payload_of(
                its_kind,
                project_slug=project.slug,
                tracker_key=item.tracker_key,
                url=f"{base}/p/{project.slug}/items/{item.id}",
                marked=is_marked(item),
                request_id=row.id,
            )
            if not is_marked(item):
                payload |= await said_of(
                    session, project=project, item=item, row=row, reminder=its_kind == HUMAN_STEP_REMINDER
                )
            told |= await queue(
                session,
                org_id=project.org_id,
                user_id=user_id,
                kind=its_kind,
                reference=row.id,
                payload=payload,
            )
        return told
    except Exception as error:
        log.warning("notice.queue_failed", kind=kind, error=f"{type(error).__name__}: {error}"[:200])
        return False


async def _group_to_tell(session: AsyncSession, project: Project, row: HumanRequest, group: str) -> list[str]:
    """The members of a step's group whose role lets them decide it, by user id; none above the limit
    (`TRANIBOR_NOTICE_GROUP_LIMIT`): a very large group is told by the project's channels, not one by one.
    What else the decision asks (reading the work item, a restricted base) is judged at delivery."""
    limit = get_settings().notice_group_limit
    if limit <= 0:
        return []
    async with in_platform_scope(session):
        organisation = await session.get(Organization, project.org_id)
        if organisation is None:
            return []
        members = await members_of_group(session, project.org_id, organisation.slug, project.id, group)
    found = [user.id for user, decides in members if decides and user.email and not user.is_service]
    if len(found) > limit:
        log.info("notice.group_too_large", request_id=row.id, members=len(found), limit=limit)
        return []
    return found


# ───────────────────────────────── the channels ─────────────────────────────────


@dataclass(frozen=True)
class Recipient:
    organisation: Organization
    user: User


class Channel(Protocol):
    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome: ...


#: What sends through a connector: `(kind, type, configuration, address, message)`.
Sender = Callable[[str, str, dict[str, Any], str, Message], Awaitable[None]]
#: For tests: `{channel name: Channel}` in place of the real channels, and a sender in place of the adapters'.
_CHANNELS: dict[str, Channel] = {}
_SENDERS: list[Sender] = []


def set_channels(channels: dict[str, Channel] | None) -> None:
    _CHANNELS.clear()
    if channels:
        _CHANNELS.update(channels)


def set_sender(sender: Sender | None) -> None:
    _SENDERS.clear()
    if sender is not None:
        _SENDERS.append(sender)


def _message(payload: dict[str, Any]) -> Message:
    """A link and words, never an action: a notice is no decision (ADR 0246 §6)."""
    facts = payload.get("facts") or {}
    subject = "\n\n".join(str(payload[name]) for name in ("about", "question") if payload.get(name))
    labels = payload.get("labels") or FACTS
    return Message(
        title=str(payload["title"]),
        # A step's line is its work item's reference, which its facts say under the title.
        body=subject or ("" if facts else str(payload["line"])),
        url=str(payload["url"]),
        # In the order of `FACTS`: PostgreSQL's `jsonb` does not keep the order the facts were written in.
        context={labels[key]: facts[key] for key in FACTS if key in facts} or payload.get("named") or {},
    )


def named_connectors(organisation: Organization) -> list[str]:
    """The connectors the organisation offers, in its order, whether or not they still exist."""
    stored = (organisation.settings or {}).get(SETTING)
    return [name for name in stored if isinstance(name, str)] if isinstance(stored, list) else []


def provider_of(connector: OrgConnector) -> NoticeSpec | None:
    """How the connector tells a person, or `None` when its type tells none."""
    spec = spec_of(connector.kind, connector.type)
    return spec.notifies if spec is not None and spec.notifies is not None and spec.notifies.person else None


def providers() -> list[tuple[str, str, ConnectorTypeSpec, NoticeSpec]]:
    """The connector types of this installation that tell a person, extensions' included."""
    offered_types = offered_connector_types(get_settings().env)
    return [
        (k, t, s, s.notifies) for k, t, s in offered_types if s.notifies is not None and s.notifies.person
    ]


async def carriers(session: AsyncSession, organisation: Organization) -> dict[str, OrgConnector]:
    """The organisation's connectors that can tell a person, by name."""
    rows = await session.execute(
        select(OrgConnector).where(OrgConnector.org_id == organisation.id).order_by(OrgConnector.name)
    )
    return {c.name: c for c in rows.scalars() if provider_of(c) is not None}


def can_send(connector: OrgConnector) -> bool:
    """Whether the connector holds the secret its type sends with (a Slack connector may only listen)."""
    provider = provider_of(connector)
    return provider is not None and (
        provider.needs is None or provider.needs in (connector.secret_refs or {})
    )


async def _offered_connector(
    session: AsyncSession, organisation: Organization, name: str
) -> OrgConnector | None:
    """The connector of a channel while the organisation offers it: withdrawn, it carries nothing more."""
    if name not in named_connectors(organisation):
        return None
    return (await carriers(session, organisation)).get(name)


async def offered(session: AsyncSession, organisation: Organization) -> list[str]:
    """The channels the organisation's members may be told on, in the default order: `web_push` where the
    installation sends it, then the connectors the organisation named that exist and can send."""
    from .web_push import enabled as web_push_enabled

    found = await carriers(session, organisation)
    ready = [n for n in named_connectors(organisation) if n in found and can_send(found[n])]
    return [WEB_PUSH, *ready] if web_push_enabled() else ready


async def _address_of(session: AsyncSession, who: Recipient, connector: OrgConnector) -> str | None:
    """Where the person is told through this connector: their own sign-in address, or the id of their
    VERIFIED linked account in the connector's own instance. A declared account, or another team's or
    directory's, is none."""
    provider = provider_of(connector)
    if provider is None:
        return None
    if provider.account_provider is None:
        return who.user.email or None
    instance = provider.instance(connector.config or {}) if provider.instance else None
    if instance is None:
        return None
    account = (
        await session.execute(
            select(LinkedAccount).where(
                LinkedAccount.org_id == who.organisation.id,
                LinkedAccount.user_id == who.user.id,
                LinkedAccount.provider == provider.account_provider,
                LinkedAccount.base_url == instance,
                LinkedAccount.verified.is_(True),
            )
        )
    ).scalar_one_or_none()
    return account.external_id if account is not None else None


Reach = Literal["ready", "link_account", "no_device"]


async def reach_of(session: AsyncSession, who: Recipient, channel: str) -> Reach:
    """What an offered channel still needs from the person: nothing, their linked account, or a device."""
    if channel == WEB_PUSH:
        device = await session.execute(
            select(PushSubscription.id)
            # An app's device is told what waits in its app, never a console notice (S112-27).
            .where(PushSubscription.user_id == who.user.id, PushSubscription.installation_id.is_(None))
            .limit(1)
        )
        return "ready" if device.first() is not None else "no_device"
    connector = await _offered_connector(session, who.organisation, channel)
    address = await _address_of(session, who, connector) if connector is not None else None
    return "ready" if address is not None else "link_account"


async def _resolved(session: AsyncSession, connector: OrgConnector) -> dict[str, Any] | None:
    from ..secret_store import resolved_configuration

    try:
        return await resolved_configuration(
            session, connector.org_id, connector.kind, connector.type, connector.config, connector.secret_refs
        )
    except Exception as error:  # a connector that cannot be read has nothing to send through
        log.info("notice.connector_unreadable", connector=connector.name, error=type(error).__name__)
        return None


class ConnectorChannel:
    """A message to the person alone through one of the organisation's connectors. Never through a project's
    `notify` connector, which posts to a place several people read."""

    def __init__(self, name: str) -> None:
        self._name = name

    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome:
        """Raises `NotReachableError` when the tool refuses this person; `_walk` reads it as the answer."""
        connector = await _offered_connector(session, who.organisation, self._name)
        provider = provider_of(connector) if connector is not None else None
        if connector is None or provider is None:
            return "not_reachable"
        address = await _address_of(session, who, connector)
        if address is None:
            return "not_reachable"
        configuration = await _resolved(session, connector)
        if configuration is None or (provider.needs and not configuration.get(provider.needs)):
            return "not_reachable"
        from .egress import egress_scope

        sender = _SENDERS[0] if _SENDERS else send_notice
        async with egress_scope(session, who.organisation, "api", "personal.notice"):
            await sender(connector.kind, connector.type, configuration, address, _message(payload))
        return "sent"


class WebPushChannel:
    """ADR 0194's sender, which is S89-45's and is not built: nothing is sent, the next channel is tried."""

    async def send(self, session: AsyncSession, who: Recipient, payload: dict[str, Any]) -> Outcome:
        return "not_reachable"


def channel_named(name: str) -> Channel:
    return _CHANNELS.get(name) or (WebPushChannel() if name == WEB_PUSH else ConnectorChannel(name))


async def order_of(session: AsyncSession, organisation: Organization, user_id: str) -> list[str]:
    """The person's own order, or the organisation's; an empty list tells them nothing outside the console.
    A name no longer offered stays in it: the delivery finds it `not_reachable`, and records that."""
    row = (
        await session.execute(
            select(NoticeChannel).where(
                NoticeChannel.org_id == organisation.id, NoticeChannel.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    return list(row.channels) if row is not None else [WEB_PUSH, *named_connectors(organisation)]


async def carried_by_a_connector(session: AsyncSession, org_id: str, user: User) -> bool:
    """Whether one of the person's channels is a connector that can tell them now. `web_push` does not count:
    a device is not certain to receive."""
    async with in_platform_scope(session):
        organisation = await session.get(Organization, org_id)
        if organisation is None:
            return False
        ready = set(await offered(session, organisation)) - {WEB_PUSH}
        for name in await order_of(session, organisation, user.id):
            if name in ready and await reach_of(session, Recipient(organisation, user), name) == "ready":
                return True
    return False


# ───────────────────────────────── delivery ─────────────────────────────────────


async def _still_waits(session: AsyncSession, notice: PersonalNotice, user: User) -> bool:
    """Whether the thing the notice tells of still waits for the person, by the rule of the route that
    decides it (`own_requests`): the request is undecided and they may still answer it, as the person it
    names or as a member of its group (`_request_waits`)."""
    refs = notice.payload.get("refs") or {}
    if notice.kind in (ARTIFACT_SHARED, ARTIFACT_HANDED_OVER):
        return await _still_reads(session, notice, user, str(refs.get("artifact_id") or ""))
    if notice.kind == ARTIFACT_VERSION_READY:
        return await _still_behind(session, notice, user, refs)
    if notice.kind == WORK_STOPPED:
        stopped = await session.get(WorkItem, str(refs.get("work_item_id") or ""))
        return stopped is not None and died(stopped.failure)  # restarted meanwhile: nothing to say
    if notice.kind in (BATCH_PROPOSED, BATCH_EXPIRING):
        return await _batch_waits(session, str(refs.get("batch_id") or ""), user)
    if notice.kind == NO_ADMINISTRATOR_LEFT:
        from .memberships import people_who_administer

        return not await people_who_administer(session, notice.org_id)  # one was named meanwhile
    if notice.kind == LAST_ADMINISTRATOR_KEPT:
        from .memberships import people_who_administer

        kept = await session.get(Membership, str(refs.get("membership_id") or ""))
        return kept is not None and await people_who_administer(session, notice.org_id) == {kept.user_id}
    if notice.kind == AUTOMATION_AGREEMENT_ENDING:
        return await _agreement_still_ends(session, str(refs.get("delegation_id") or ""), user)
    if notice.kind in PROMOTION_KINDS:
        from .agent_promotions import still_told

        return await still_told(session, notice.kind, str(refs.get("promotion_id") or ""), user)
    if notice.kind == MODEL_REQUESTED:
        asked = await session.get(ModelRequestRow, str(refs.get("model_request_id") or ""))
        return asked is not None and asked.status == "pending"
    if notice.kind == ACCOUNT_ENDING:
        from .account_reminders import still_ends

        return await still_ends(session, str(refs.get("account_id") or ""), refs.get("ends"))
    request_id = refs.get("request_id")
    return await _request_waits(session, notice, user, str(request_id)) if request_id else True


async def _request_waits(session: AsyncSession, notice: PersonalNotice, user: User, request_id: str) -> bool:
    """Whether the person may still answer this undecided request. When they may and the work item has been
    marked since the notice was queued (ADR 0114 §6), the line is withheld now: the mark is read at delivery,
    not only at queue time."""
    row = await session.get(HumanRequest, request_id)
    if row is None or row.decided_at is not None:
        return False
    item = await session.get(WorkItem, row.work_item_id)
    if item is None:
        return False
    who = await assignee_of_the_request(session, item, row)
    waits = bool(who is not None and who.user and user.email and who.user == user.email.strip().lower())
    if not waits and who is not None and who.group:
        waits = await _may_answer_it(session, notice.org_id, user, item, row.id)
    if waits and is_marked(item) and notice.payload.get("line") != WITHHELD:
        kept = {name: value for name, value in notice.payload.items() if name not in SAID}
        notice.payload = {**kept, "title": TITLES[notice.kind], "line": WITHHELD}
    return waits


async def _may_answer_it(
    session: AsyncSession, org_id: str, user: User, item: WorkItem, request_id: str
) -> bool:
    """Whether the person may answer the request NOW, by the very reading `GET /me/pending` lists: their
    rank, the step's group, and their right to read the work item (a restricted base, ADR 0114)."""
    from ..knowledge.on_behalf import principal_in_org
    from .decision_drafts import own_requests

    if user.is_service or not user.email:
        return False
    principal = await principal_in_org(session, org_id, user.email)
    if principal is None or principal.user_id != user.id:
        return False
    found = await own_requests(session, principal, work_item_id=item.id, org_id=org_id)
    return any(own.request.id == request_id for own in found)


async def _batch_waits(session: AsyncSession, batch_id: str, user: User) -> bool:
    """Whether the batch of writes still waits for its owner's confirmation: one they decided, or that expired
    or went with its work item since the notice was queued, is not told of."""
    from ..db.models import WriteBatch
    from .write_batches import WAITING

    batch = await session.get(WriteBatch, batch_id) if batch_id else None
    return batch is not None and batch.state == WAITING and batch.owner_user_id == user.id


async def _agreement_still_ends(session: AsyncSession, delegation_id: str, user: User) -> bool:
    """Whether the agreement the notice tells of still stands and has not ended: one renewed or revoked since
    is not told of."""
    from ..db.models import Delegation
    from .assistant_delegations import end_of

    found = await session.get(Delegation, delegation_id) if delegation_id else None
    return (
        found is not None
        and found.user_id == user.id
        and found.revoked_at is None
        and end_of(found)[0] > utcnow()
    )


async def _still_reads(session: AsyncSession, notice: PersonalNotice, user: User, artifact_id: str) -> bool:
    """Whether the person would be handed the artifact NOW, by the door that hands it (ADR 0295 §8): a
    share undone, an artifact unpublished or erased, a setting turned down, an owner or a reader who left
    since the notice was queued, and nobody is sent a link that answers 404."""
    from ..knowledge.on_behalf import principal_in_org
    from . import person_artifacts

    if not artifact_id or user.is_service or not user.email:
        return False
    principal = await principal_in_org(session, notice.org_id, user.email)
    if principal is None or principal.user_id != user.id:
        return False
    return await person_artifacts.reads_now(session, principal, artifact_id)


async def _still_behind(
    session: AsyncSession, notice: PersonalNotice, user: User, refs: dict[str, Any]
) -> bool:
    """Whether the version the notice tells of still waits for its owner: the artifact is theirs, it is its
    latest version, and not the one its readers read. Erased, published, or followed by a newer version (which
    has its own notice), and the owner is not told.

    A task's head also has to be read by someone still (ADR 0335 point 4). A scheduled run's does not (ADR
    0356 §6): its owner is told of the version whether anyone reads it, and the line says its readers as they
    are now."""
    from ..knowledge.on_behalf import principal_in_org
    from . import person_artifacts

    artifact_id, version = str(refs.get("artifact_id") or ""), refs.get("version")
    if not artifact_id or not isinstance(version, int) or user.is_service or not user.email:
        return False
    principal = await principal_in_org(session, notice.org_id, user.email)
    if principal is None or principal.user_id != user.id:
        return False
    found = await person_artifacts.waiting_version(session, principal, artifact_id, version)
    if found is None:
        return False
    published = found.head.published_version if found.shared else None
    if not refs.get("scheduled"):
        return published is not None
    now = version_ready_of(
        artifact_id=artifact_id,
        url=str(notice.payload.get("url")),
        name=str(refs.get("name")),
        version=version,
        published=published,
        scheduled=True,
        check_failed=bool(refs.get("check_failed")),
    )
    if now != notice.payload:
        notice.payload = now
    return True


def _outcome(
    notice: PersonalNotice, channel: str, outcome: str, now: datetime, error: str | None = None
) -> None:
    entry: dict[str, Any] = {"channel": channel, "outcome": outcome, "at": now.isoformat()}
    if error:
        entry["error"] = error
    notice.outcomes = [*(notice.outcomes or []), entry]


def _close(notice: PersonalNotice, status: str, now: datetime) -> None:
    notice.status = status
    notice.closed_at = now


async def _walk(
    session: AsyncSession,
    unit: Sequence[PersonalNotice],
    payload: dict[str, Any],
    who: Recipient,
    order: list[str],
    now: datetime,
) -> Literal["sent", "waiting", "undelivered"]:
    """Try the person's channels from where the unit stands. A unit is one notice, or the rows folded into a
    `several` message; they stand and move together."""
    lead = unit[0]
    while lead.channel_index < len(order):
        name = order[lead.channel_index]
        try:
            outcome = await channel_named(name).send(session, who, payload)
        except NotReachableError:
            # The tool will refuse this person until something is done there: the next channel at once, not
            # five attempts.
            outcome = "not_reachable"
        except Exception as error:  # a channel's failure is retried, never lost, and never reaches an act
            reason = type(error).__name__
            for notice in unit:
                _outcome(notice, name, "failed", now, reason)
                notice.attempts += 1
            log.warning("notice.channel_failed", channel=name, error=f"{reason}: {error}"[:200])
            if lead.attempts >= MAX_ATTEMPTS:
                for notice in unit:
                    notice.channel_index += 1
                    notice.attempts = 0
                continue
            for notice in unit:
                notice.next_attempt_at = now + timedelta(seconds=BACKOFF_S * 2 ** (lead.attempts - 1))
            return "waiting"
        for notice in unit:
            _outcome(notice, name, outcome, now)
        if outcome == "sent":
            for notice in unit:
                notice.channel = name
                _close(notice, SENT, now)
            return "sent"
        for notice in unit:
            notice.channel_index += 1
            notice.attempts = 0
    for notice in unit:
        _close(notice, UNDELIVERED, now)
    return "undelivered"


def _poisoned(unit: Sequence[PersonalNotice], error: Exception, now: datetime) -> None:
    """A row the pass could not even judge: counted as a failed attempt with the growing delay, closed
    `undelivered` after `MAX_ATTEMPTS`, so one bad row never blocks or replays the others."""
    reason = type(error).__name__
    log.warning("notice.row_failed", error=f"{reason}: {error}"[:200])
    for notice in unit:
        _outcome(notice, "pass", "failed", now, reason)
        notice.attempts += 1
        if notice.attempts >= MAX_ATTEMPTS:
            _close(notice, UNDELIVERED, now)
        else:
            notice.next_attempt_at = now + timedelta(seconds=BACKOFF_S * 2 ** (notice.attempts - 1))


async def _isolated(
    session: AsyncSession, unit: Sequence[PersonalNotice], now: datetime, work: Callable[[], Awaitable[str]]
) -> str:
    """Run one unit's work in a savepoint, and commit what it decided at once: a `sent` mark is durable the
    moment the message has left, whatever happens to the rows after it. A failure rolls back its unit only."""
    try:
        async with session.begin_nested():
            result = await work()
    except Exception as error:
        for notice in unit:
            await session.refresh(notice)
        _poisoned(unit, error, now)
        result = "waiting" if all(n.status == QUEUED for n in unit) else UNDELIVERED
    await release_connection(session)
    return result


async def _renew(session: AsyncSession, notices: Sequence[PersonalNotice], now: datetime) -> None:
    """Lease the rows again from the clock now, and commit it: a pass slower than `LEASE_S` (many rows, slow
    channels) must not let a second replica find the rows it has not reached, or the one in flight, due. A
    row already decided is left alone."""
    until = max(now, utcnow()) + timedelta(seconds=LEASE_S)
    for notice in notices:
        if notice.status == QUEUED:
            notice.next_attempt_at = until
    await release_connection(session)


async def deliver_due(session: AsyncSession, *, now: datetime | None = None) -> dict[str, int]:
    """One pass of the API's loop, at the platform scope: what each row became, counted.

    The rows due are claimed (`FOR UPDATE SKIP LOCKED`), leased and committed, so a second replica finds them
    taken. Each notice, then each unit sent, is judged and walked in its own savepoint and committed as it is
    decided: one failing row is retried alone, and what has left is never sent again by a pass that ends.

    Delivery is at least once: a crash between a message leaving and its commit, or a failure after it left
    but inside the unit's savepoint, sends it again when the lease runs out. The lease is renewed per person
    and per unit, so a slow pass does not hand its unreached rows to another replica."""
    now = now or utcnow()
    counts = {SENT: 0, MOOT: 0, UNDELIVERED: 0, "waiting": 0}
    due = (
        (
            await session.execute(
                select(PersonalNotice)
                .where(PersonalNotice.status == QUEUED, PersonalNotice.next_attempt_at <= now)
                .order_by(PersonalNotice.next_attempt_at)
                .limit(BATCH)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    for notice in due:
        notice.next_attempt_at = now + timedelta(seconds=LEASE_S)
    await release_connection(session)
    by_person: dict[str, list[PersonalNotice]] = defaultdict(list)
    for notice in due:
        by_person[notice.user_id].append(notice)
    for user_id, notices in by_person.items():
        await _serve_person(session, user_id, notices, now, counts)
    return counts


async def _serve_person(
    session: AsyncSession, user_id: str, notices: list[PersonalNotice], now: datetime, counts: dict[str, int]
) -> None:
    await _renew(session, notices, now)
    holder: dict[str, Any] = {}

    async def load() -> str:
        holder["user"] = await session.get(User, user_id)
        holder["organisation"] = await session.get(Organization, notices[0].org_id)
        if holder["user"] is None or holder["organisation"] is None:
            for notice in notices:
                _close(notice, MOOT, now)
            return MOOT
        holder["order"] = await order_of(session, holder["organisation"], user_id)
        holder["base"] = await org_base_url(holder["organisation"].slug)
        return "ready"

    if await _isolated(session, notices, now, load) == MOOT:
        counts[MOOT] += len(notices)
        return
    if "order" not in holder:  # the person's own context failed: every row of theirs is counted a failure
        for notice in notices:
            counts[UNDELIVERED if notice.status == UNDELIVERED else "waiting"] += 1
        return
    user, organisation = holder["user"], holder["organisation"]
    live: list[PersonalNotice] = []
    for notice in notices:
        verdict: dict[str, bool] = {}

        async def judge(notice: PersonalNotice = notice, verdict: dict[str, bool] = verdict) -> str:
            verdict["waits"] = await _still_waits(session, notice, user)
            if not verdict["waits"]:
                _close(notice, MOOT, now)
            return "judged"

        await _isolated(session, [notice], now, judge)
        if notice.status == MOOT:
            counts[MOOT] += 1
        elif verdict.get("waits"):
            live.append(notice)
        else:  # the judgement failed: `_isolated` has already scheduled its retry
            counts[UNDELIVERED if notice.status == UNDELIVERED else "waiting"] += 1
    who = Recipient(organisation, user)
    language = language_of(organisation)
    for unit, stored in _units(live, holder["base"]):
        payload = translated(stored, language)  # the row keeps the English words
        await _renew(session, unit, now)

        async def walk(unit: list[PersonalNotice] = unit, payload: dict[str, Any] = payload) -> str:
            return await _walk(session, unit, payload, who, holder["order"], now)

        result = await _isolated(session, unit, now, walk)
        counts[result if result != "sent" else SENT] += len(unit)


def _units(
    live: list[PersonalNotice], base_url: str
) -> Iterable[tuple[list[PersonalNotice], dict[str, Any]]]:
    """One unit per notice, or, above `SEVERAL_ABOVE` rows standing on the same channel for the person, one
    unit of all of them with a `several` message that names the count and links to the console."""
    standing: dict[int, list[PersonalNotice]] = defaultdict(list)
    for notice in live:
        standing[notice.channel_index].append(notice)
    for rows in standing.values():
        if len(rows) > SEVERAL_ABOVE:
            about = [
                (str(n.payload["line"]), str(n.payload["about"])) for n in rows if n.payload.get("about")
            ]
            yield rows, several_of(len(rows), f"{base_url}/inbox", dict(about[:SEVERAL_NAMED]))
        else:
            for notice in rows:
                yield [notice], notice.payload


async def forget_old(session: AsyncSession, *, now: datetime | None = None, days: int = 30) -> int:
    """Delete the rows closed more than `days` days ago (ADR 0246 §1)."""
    cutoff = (now or utcnow()) - timedelta(days=days)
    old = (
        (await session.execute(select(PersonalNotice).where(PersonalNotice.closed_at < cutoff)))
        .scalars()
        .all()
    )
    for notice in old:
        await session.delete(notice)
    await session.flush()
    return len(old)


async def run_pass(*, now: datetime | None = None) -> None:
    """What the API's loop runs each minute: the delivery, then the forgetting, each in a scope of its own, so
    a failure of one never undoes the other and never reaches the loop."""
    for step in (deliver_due, forget_old):
        try:
            async with session_scope(orgs="*") as session:
                await step(session, now=now)
        except Exception as error:
            log.warning(
                "notice.pass_failed", step=step.__name__, error=f"{type(error).__name__}: {error}"[:200]
            )
