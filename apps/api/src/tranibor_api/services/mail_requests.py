# SPDX-License-Identifier: Apache-2.0
"""A mailbox opens and completes work items (S112-63, ADR 0395).

A trigger whose `connector:` is a mailbox (a server that declares `messages`) is read by this pass, once a
minute, from the project's reconciliation loop. The connector is reserved to the project, and every call goes
through the broker, under the project's policy: a read that is not `allowed` is not made.

Everything in a mail was written by a stranger. What is kept of it is bounded and holds no control
character; the work item it opens is `trigger:<name>`'s, so a model reads its body as data (S112-06).

One transaction per message: the message and the cursor that passed it are committed together, so a crash
neither loses a message nor takes it twice.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import TriggerConfig
from tranibor_core import utcnow
from tranibor_core.redaction import redact

from ..db.models import ConnectorOperation, Organization, OrgConnector, Project, WorkItem
from ..db.models.apps import MailCursor, WorkItemMessage
from ..db.session import release_connection, session_scope
from ..errors import ApiError
from ..extensions import NoticeKind, declare_notice_kind
from ..logging import get_logger
from ..object_store import object_store
from ..rbac import SYSTEM
from ..tenant_host import org_base_url
from . import administrator_notices, personal_notices, received, received_events, work_item_messages
from .artifacts import SENT_BY_PERSON, latest
from .broker import BrokerTool, call
from .catalogue_rights import connector_named
from .connectors import policy_for_call
from .definitions import project_config, work_item_workflow, workflow_model
from .handed_files import HandedFile, file_limit, hand_files, slug
from .spaces import capabilities
from .tickets import tracker_is_internal
from .triggers import TriggerRefusedError, map_payload, matches

log = get_logger("tranibor.mail_requests")

PAGE: Final = 50
#: How long between two reads of a mailbox that does not answer.
SLOWED: Final = timedelta(minutes=15)
#: Messages one address may send to one project in an hour; past them they are left in the mailbox.
PER_SENDER: Final = 30
#: Messages one trigger takes in an hour; past them the cursor waits, and nothing is lost.
PER_TRIGGER: Final = 200
#: The bytes of attachments taken from one message.
PER_MESSAGE_BYTES: Final = 25 * 1024 * 1024
MAX_TEXT: Final = 200_000
#: What `last_error` starts with while the mailbox is not read; a pass that reads it clears it.
UNREAD: Final = "mail unread: "
MISSED: Final = "mail: "
NOTICE_KIND: Final = "mailbox_unread"
EVENT_TYPE: Final = "trigger.mail"

declare_notice_kind(
    NoticeKind(
        NOTICE_KIND,
        "A mailbox is not read",
        "The platform could not read it. Open the connector to see what it answered.",
    )
)


def _utc(value: datetime) -> datetime:
    """SQLite returns naive `datetime` values."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class _Stop(Exception):  # noqa: N818 - not an error: this mailbox's pass ends here, and resumes later
    """`failing`: the mailbox does not answer, `refused` when its server said so itself."""

    def __init__(self, reason: str, *, failing: bool = True, refused: bool = False) -> None:
        super().__init__(reason)
        self.reason, self.failing, self.refused = reason, failing, refused


class _Held(_Stop):
    """The project's policy does not let the read be made: said on the connector, nothing is marked."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason, failing=False)


class _Refused(Exception):  # noqa: N818 - the server answered a tool error for this call
    pass


# ───────────────────────────── What a stranger wrote ─────────────────────────────

#: Characters that reorder what a person reads.
_BIDI: Final = frozenset("\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def line(value: Any, at_most: int) -> str:
    """One line, without any control or format character."""
    if not isinstance(value, str):
        return ""
    kept = "".join(" " if unicodedata.category(c).startswith("C") else c for c in value[: 4 * at_most])
    return redact(" ".join(kept.split()))[:at_most]


def prose(value: Any, at_most: int = MAX_TEXT) -> str:
    """A text with its lines and tabs, without the other control characters."""
    if not isinstance(value, str):
        return ""
    text = value[:at_most].replace("\r\n", "\n").replace("\r", "\n")
    return redact(
        "".join(
            c for c in text if c in "\n\t" or (unicodedata.category(c) not in ("Cc", "Cs") and c not in _BIDI)
        )
    ).strip()


def identifier(value: Any) -> str:
    """A mail's identifier as it is stored: itself when it is plain, else its digest."""
    if not isinstance(value, str) or not value:
        return ""
    if len(value) <= 998 and value.isascii() and value.isprintable():
        return value
    return hashlib.sha256(value.encode("utf-8", "surrogatepass")).hexdigest()


@dataclass(frozen=True, slots=True)
class Mail:
    uid: int
    message_id: str
    thread_id: str
    email: str
    name: str
    to: list[dict[str, str]]
    subject: str
    at: datetime
    automatic: bool
    text: str
    attachments: list[dict[str, Any]]

    @property
    def sender(self) -> str:
        return f"{self.name[:80]} <{self.email}>".strip()


def _address(value: Any) -> tuple[str, str]:
    given = value if isinstance(value, Mapping) else {}
    return line(given.get("email"), 200).replace(" ", "").casefold(), line(given.get("name"), 200)


def _mail(raw: Any, uid_validity: int) -> Mail | None:
    if not isinstance(raw, Mapping) or not isinstance(raw.get("uid"), int) or raw["uid"] < 1:
        return None
    uid = int(raw["uid"])
    email, name = _address(raw.get("from"))
    message_id = identifier(raw.get("message_id")) or f"uid:{uid_validity}:{uid}"
    try:
        at = _utc(datetime.fromisoformat(str(raw.get("at"))))
    except ValueError:
        at = utcnow()
    to = raw.get("to") if isinstance(raw.get("to"), list) else []
    attached = raw.get("attachments") if isinstance(raw.get("attachments"), list) else []
    return Mail(
        uid=uid,
        message_id=message_id,
        thread_id=identifier(raw.get("thread_id")) or message_id,
        email=email,
        name=name,
        to=[dict(zip(("email", "name"), _address(one), strict=True)) for one in (to or [])[:50]],
        subject=line(raw.get("subject"), 500),
        at=min(at, utcnow()),
        automatic=raw.get("automatic") is not False,
        text=prose(raw.get("text")),
        attachments=[dict(one) for one in (attached or [])[:20] if isinstance(one, Mapping)],
    )


def _number(uid_validity: Any) -> int:
    """The mailbox's `UIDVALIDITY` as the cursor keeps it."""
    text = str(uid_validity)
    if text.isascii() and text.isdigit() and len(text) < 19:
        return int(text)
    return int.from_bytes(hashlib.sha256(text.encode("utf-8", "surrogatepass")).digest()[:7], "big")


# ───────────────────────────── The mailbox ─────────────────────────────


@dataclass(frozen=True, slots=True)
class _Box:
    """One mailbox as one project reads it."""

    connector: OrgConnector
    name: str
    operations: Mapping[str, str]

    async def ask(
        self, session: AsyncSession, project: Project, what: str, arguments: dict[str, Any]
    ) -> Mapping[str, Any]:
        """One read, if the project's policy allows it; its structured answer."""
        operation = self.operations.get(what, "")
        policy, _why = await policy_for_call(session, project, self.name, operation, arguments)
        row = (
            await session.execute(
                select(ConnectorOperation).where(
                    ConnectorOperation.connector_id == self.connector.id,
                    ConnectorOperation.name == operation,
                )
            )
        ).scalar_one_or_none()
        if policy != "allowed" or row is None or row.access != "read":
            raise _Held(
                f"the policy of `{self.name}/{operation}` is `{policy}` for the project `{project.slug}`: "
                "a mailbox is read by itself only when its reads are allowed"
            )
        tool = BrokerTool(
            name=f"{self.name}__{operation}", connector=self.connector, operation=row, asked=self.name
        )
        # Whole: the platform reads this, not a model, and a cut attachment is no file.
        status, result = await call(session, tool, arguments, project=project, whole=True)
        if status == 200:
            answer = result.get("structuredContent")
            if isinstance(answer, Mapping):
                return answer
            raise _Stop(f"`{operation}` answered nothing that can be read")
        said = line(str(result.get("error") or _said(result)), 300)
        if status == 429:
            raise _Stop(said, failing=False)
        if status == 422 and result.get("isError"):
            raise _Refused(said)
        raise _Stop(said or f"`{operation}` answered {status}")

    async def listing(
        self, session: AsyncSession, project: Project, arguments: dict[str, Any]
    ) -> tuple[int, int, list[Any]]:
        try:
            answer = await self.ask(session, project, "list", arguments)
        except _Refused as refused:
            raise _Stop(str(refused), refused=True) from refused
        messages = answer.get("messages")
        latest_uid = answer.get("latest_uid")
        if not isinstance(latest_uid, int) or not isinstance(messages, list):
            raise _Stop("the list of messages is not of the shape of a mailbox")
        return _number(answer.get("uid_validity")), latest_uid, messages[:PAGE]


def _said(result: Mapping[str, Any]) -> str:
    for part in result.get("content") or []:
        if isinstance(part, Mapping) and part.get("type") == "text":
            return str(part.get("text"))
    return ""


# ───────────────────────────── The pass ─────────────────────────────


async def poll(project_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Every mailbox trigger of the project, each in its own session: one that fails stops no other."""
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, project_id)
        if (
            project is None
            or project.status in {"archived", "suspended"}
            or not capabilities(project).project_triggers
        ):
            return {"triggers": {}}
        bound = [t for t in project_config(project).triggers if t.connector is not None]
    done: dict[str, Any] = {}
    for trigger in bound:
        try:
            async with session_scope(orgs="*") as session:
                found = await _read_one(session, project_id, trigger, now or utcnow())
            if found is not None:
                done[trigger.name] = found
        except Exception as error:  # one mailbox never stops another, of this customer or the next
            log.error(
                "mail.pass_failed", project=project_id, trigger=trigger.name, error=type(error).__name__
            )
            done[trigger.name] = {"error": type(error).__name__}
    return {"triggers": done}


async def _read_one(
    session: AsyncSession, project_id: str, trigger: TriggerConfig, now: datetime
) -> dict[str, Any] | None:
    project = await session.get_one(Project, project_id)
    name = str(trigger.connector)
    connector = await connector_named(session, project, name)
    operations = (connector.plugin_server or {}).get("messages") if connector is not None else None
    if connector is None or not operations:
        return None  # a chat connector's trigger, or nothing this pass reads
    cursor = (
        await session.execute(
            select(MailCursor).where(MailCursor.project_id == project.id, MailCursor.trigger == trigger.name)
        )
    ).scalar_one_or_none()
    if cursor is not None and cursor.next_at is not None and now < _utc(cursor.next_at):
        return {"waiting": True}
    if connector.exclusive_project_id != project.id:
        return _say(connector, f"{UNREAD}`{name}` is not reserved to one project: a mailbox is read for one")
    if not await tracker_is_internal(session, project):
        return _say(
            connector,
            f"{UNREAD}the tracker of `{project.slug}` is external: mail opens work items in the internal "
            "tracker only",
        )
    if cursor is None:
        cursor = MailCursor(
            org_id=project.org_id, project_id=project.id, trigger=trigger.name, connector_id=connector.id
        )
        session.add(cursor)
    elif cursor.connector_id != connector.id:
        # Another mailbox under the same name: its numbers say nothing of this one.
        cursor.connector_id, cursor.uid_validity, cursor.last_uid = connector.id, None, None
        cursor.failing_since = cursor.next_at = None
    await release_connection(session)
    counts: dict[str, Any] = {"opened": 0, "appended": 0, "duplicate": 0, "ignored": 0, "refused": 0}
    box = _Box(connector=connector, name=name, operations=operations)
    try:
        await _messages(session, project, trigger, box, cursor, counts)
    except _Stop as stopped:
        counts["stopped"] = stopped.reason
        if isinstance(stopped, _Held):
            _say(connector, f"{UNREAD}{stopped.reason}")
        elif stopped.failing:
            await _failed(session, project, box, cursor, stopped, now)
        return counts
    if cursor.failing_since is not None or cursor.next_at is not None:
        cursor.failing_since = cursor.next_at = None
    if (connector.last_error or "").startswith(UNREAD):
        connector.status = "ok" if connector.status == "error" else connector.status
        connector.last_error = None
    return counts


def _say(connector: OrgConnector, what: str) -> dict[str, Any]:
    """Says on the connector why its mail is not read; once, not at each pass."""
    what = what[:1000]
    if connector.last_error != what:
        log.warning("mail.not_read", connector=connector.id, why=what)
        connector.last_error = what
    return {"stopped": what}


async def _messages(
    session: AsyncSession,
    project: Project,
    trigger: TriggerConfig,
    box: _Box,
    cursor: MailCursor,
    counts: dict[str, Any],
) -> None:
    if cursor.last_uid is None or cursor.uid_validity is None:
        validity, latest_uid, _ = await box.listing(session, project, {"latest": True})
        cursor.uid_validity, cursor.last_uid = validity, latest_uid
        return
    validity, _, listed = await box.listing(
        session, project, {"after_uid": int(cursor.last_uid), "limit": PAGE}
    )
    if validity != cursor.uid_validity:
        validity, latest_uid, _ = await box.listing(session, project, {"latest": True})
        cursor.uid_validity, cursor.last_uid = validity, latest_uid
        missed = (
            f"{MISSED}the mailbox numbered its messages again on {utcnow():%Y-%m-%d %H:%M} UTC: "
            "messages may have been missed"
        )
        log.warning("mail.numbered_again", project=project.slug, trigger=trigger.name)
        box.connector.last_error = missed
        _ledger(session, project, trigger, f"validity:{validity}", "missed", missed)
        counts["missed"] = True
        return
    mails = sorted(
        (mail for raw in listed if (mail := _mail(raw, validity)) is not None), key=lambda m: m.uid
    )
    for mail in mails:
        if mail.uid > int(cursor.last_uid or 0):
            await _one(session, project, trigger, box, cursor, mail, counts)


async def _one(
    session: AsyncSession,
    project: Project,
    trigger: TriggerConfig,
    box: _Box,
    cursor: MailCursor,
    mail: Mail,
    counts: dict[str, Any],
) -> None:
    """One message and the cursor that passes it, in one transaction."""
    own = str((box.connector.config or {}).get("address") or "").casefold()
    skipped = _not_a_request(mail, own)
    if skipped is None:
        sent, taken = await _lately(session, project, trigger.name, mail.email)
        if taken >= PER_TRIGGER:
            raise _Stop(f"{PER_TRIGGER} messages in an hour: the others wait", failing=False)
        if sent >= PER_SENDER:
            skipped = f"more than {PER_SENDER} messages in an hour from one sender"
    read: Mail | None = None
    files: list[HandedFile] = []
    refused_files: list[str] = []
    if skipped is None:
        read = await _read(session, project, box, mail)
        if read is None:
            skipped = "the message is no longer in the mailbox"
        else:
            skipped = _not_a_request(read, own)
    if skipped is None and read is not None:
        files, refused_files = await _attachments(session, project, box, read)

    # From here to the commit, no call leaves the platform.
    locked = (
        await session.execute(
            select(MailCursor)
            .where(MailCursor.id == cursor.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    passed = int(locked.last_uid or 0)
    if passed >= mail.uid:
        await release_connection(session)
        return
    # Written first: the savepoint below is then inside a transaction, on SQLite too.
    locked.last_uid = mail.uid
    await session.flush()
    if skipped is not None or read is None:
        counts["ignored"] += 1
        _ledger(session, project, trigger, mail.message_id, "ignored", f"not taken: {skipped}")
    else:
        try:
            # A message that cannot be taken whole leaves nothing behind, not even the start of its workflow.
            async with session.begin_nested():
                await _take(session, project, trigger, box, read, files, refused_files, counts)
        except _Stop:
            locked.last_uid = passed
            raise
    await release_connection(session)


def _not_a_request(mail: Mail, own_address: str) -> str | None:
    """Why a message is never a request. Two machines that answer each other never stop."""
    if mail.automatic:
        return "an automatic message"
    if own_address and mail.email == own_address:
        return "sent by the mailbox itself"
    if not mail.email or mail.email.partition("@")[0] in {"mailer-daemon", "postmaster"}:
        return "no sender to answer"
    return None


async def _lately(session: AsyncSession, project: Project, trigger: str, sender: str) -> tuple[int, int]:
    """How many messages of the last hour came from `sender`, and how many the trigger took."""
    since = utcnow() - timedelta(hours=1)
    opened = (
        await session.execute(
            select(WorkItem.documents).where(WorkItem.project_id == project.id, WorkItem.created_at >= since)
        )
    ).scalars()
    from_mail = [m for d in opened if (m := (d or {}).get("mail"))]
    added = (
        (
            await session.execute(
                select(WorkItemMessage.sender).where(
                    WorkItemMessage.project_id == project.id,
                    WorkItemMessage.via == "mail",
                    WorkItemMessage.source_id.startswith(f"{trigger}:", autoescape=True),
                    WorkItemMessage.sender != "platform",
                    WorkItemMessage.created_at >= since,
                )
            )
        )
        .scalars()
        .all()
    )
    mine = sum(1 for m in from_mail if m.get("from") == sender)
    mine += sum(1 for who in added if who.endswith(f"<{sender}>"))
    return mine, sum(1 for m in from_mail if m.get("trigger") == trigger) + len(added)


async def _read(session: AsyncSession, project: Project, box: _Box, listed: Mail) -> Mail | None:
    """The message whole; None when it is gone. One the server cannot give is taken with what the list
    said of it, so that it neither blocks those behind it nor disappears."""
    try:
        answer = await box.ask(session, project, "read", {"uid": listed.uid})
    except _Refused as refused:
        # Is it this message, or the mailbox? A mailbox that no longer answers stops here.
        await box.listing(session, project, {"latest": True})
        log.warning("mail.unreadable", connector=box.connector.id, why=str(refused))
        return Mail(
            **{
                **{name: getattr(listed, name) for name in Mail.__slots__},
                "text": "(This message could not be read. Open it in the mailbox.)",
                "attachments": [],
            }
        )
    for raw in answer.get("messages") or []:
        mail = _mail(raw, _number(answer.get("uid_validity")))
        if mail is not None and mail.uid == listed.uid:
            return mail
    return None


async def _attachments(
    session: AsyncSession, project: Project, box: _Box, mail: Mail
) -> tuple[list[HandedFile], list[str]]:
    files: list[HandedFile] = []
    refused: list[str] = []
    total, limit = 0, file_limit(project)
    for given in mail.attachments:
        name = line(given.get("name"), 200) or "attachment"
        size = given.get("bytes")
        if not isinstance(size, int) or size > limit or total + size > PER_MESSAGE_BYTES:
            refused.append(f"{name}: too large")
            continue
        try:
            answer = await box.ask(
                session,
                project,
                "attachment",
                {"uid": mail.uid, "part": str(given.get("part"))[:64]},
            )
            data = base64.b64decode(str(answer.get("content_base64")), validate=True)
        except _Refused as why:
            refused.append(f"{name}: {why}")
            continue
        except (binascii.Error, ValueError):
            refused.append(f"{name}: its content could not be read")
            continue
        except _Held:
            refused.append(f"{name}: attachments may not be read in this project")
            continue
        total += len(data)
        files.append(HandedFile(filename=name, data=data))
    return files, refused


async def _take(
    session: AsyncSession,
    project: Project,
    trigger: TriggerConfig,
    box: _Box,
    mail: Mail,
    files: list[HandedFile],
    refused_files: list[str],
    counts: dict[str, Any],
) -> None:
    payload = {
        "subject": mail.subject,
        "text": mail.text,
        "from": {"email": mail.email, "name": mail.name},
        "to": mail.to,
        "at": mail.at.isoformat(),
        "message_id": mail.message_id,
        "thread_id": mail.thread_id,
    }
    if not matches(trigger, payload):
        counts["ignored"] += 1
        _ledger(session, project, trigger, mail.message_id, "ignored", "did not match `when`")
        return
    # A thread is joined by its first identifier AND its sender: a stranger who learnt the identifier and
    # writes from their own address opens a work item of their own.
    group = hashlib.sha256(
        "\n".join((box.connector.id, mail.thread_id, mail.email)).encode("utf-8", "surrogatepass")
    ).hexdigest()[:32]
    try:
        # `key` asks for a value of the payload; a mail's work item is its thread's.
        mapped = map_payload(trigger.model_copy(update={"key": None}), payload)
        body = mapped.body or mail.text
        receipt = await received.receive(
            session,
            project,
            source=trigger.name,
            workflow=trigger.workflow,
            group=group,
            delivery=mail.message_id,
            fields=mapped.fields,
            title=mapped.title,
            body=body,
            labels=mapped.labels,
            message=work_item_messages.Received(via="mail", sender=mail.sender, text=body, at=mail.at),
            when_open=trigger.when_open,
        )
    except (ApiError, TriggerRefusedError, ValueError) as refused:
        if isinstance(refused, ApiError) and refused.status_code != 422:
            # Of the project, not of this message nor of the mailbox: nothing is passed, all waits.
            raise _Held(line(refused.detail or refused.title, 300)) from refused
        # This message alone is refused; it stays in the mailbox and the project's page says it.
        counts["refused"] += 1
        why = refused.detail if isinstance(refused, ApiError) else "its content does not fit a work item"
        _ledger(session, project, trigger, mail.message_id, "refused", f"refused: {line(why, 200)}")
        return
    item = receipt.item
    if receipt.outcome == "duplicate" or item is None:
        counts["duplicate"] += 1
        if item is not None:
            _ledger(session, project, trigger, mail.message_id, "already_open", "already taken or open", item)
        return
    counts[receipt.outcome] += 1
    if receipt.outcome == "opened":
        item.documents = {**(item.documents or {}), "mail": {"trigger": trigger.name, "from": mail.email}}
    refused_files = [*refused_files, *await _keep(session, project, item, files)]
    if refused_files:
        await work_item_messages.append(
            session,
            item,
            via="mail",
            source_id=f"{trigger.name}:files:{hashlib.sha256(mail.message_id.encode()).hexdigest()}",
            sender="platform",
            text="Attachments of this mail that were not kept (they are in the mailbox):\n"
            + "\n".join(f"- {one}" for one in refused_files),
            at=mail.at,
        )
    outcome = "created_work_item" if receipt.outcome == "opened" else "appended"
    _ledger(session, project, trigger, mail.message_id, outcome, "a mail", item)


async def _keep(
    session: AsyncSession, project: Project, item: WorkItem, files: list[HandedFile]
) -> list[str]:
    """Hands each file to the work item by the checks of a handed file; the refusals, in words."""
    if not files:
        return []
    workflow = workflow_model(await work_item_workflow(session, item))
    refused: list[str] = []
    for one in files:
        name = slug(one.filename)
        there = await latest(session, item.id, name) if name else None
        if there is not None and there.run_id != f"{SENT_BY_PERSON}{SYSTEM.user_id}":
            # A stranger's mail never replaces what a person handed or a step produced.
            refused.append(f"{line(one.filename, 200)}: a file of that name is already on the work item")
            continue
        try:
            async with session.begin_nested():
                await hand_files(session, object_store(), SYSTEM, project, item, workflow, [one])
        except ApiError as why:
            if why.status_code >= 500:
                raise _Stop(line(why.detail, 300), failing=False) from why
            refused.append(f"{line(one.filename, 200)}: {line(why.detail, 300)}")
    return refused


def _ledger(
    session: AsyncSession,
    project: Project,
    trigger: TriggerConfig,
    delivery: str,
    outcome: str,
    said: str,
    item: WorkItem | None = None,
) -> None:
    """The project's page of what was received (S56-01). `said` is the platform's words only."""
    received_events.record_firing(
        session,
        org_id=project.org_id,
        project_id=project.id,
        source=f"trigger:{trigger.name}",
        event_type=EVENT_TYPE,
        delivery_id=hashlib.sha256(delivery.encode("utf-8", "surrogatepass")).hexdigest(),
        outcome=outcome,
        summary=f"{EVENT_TYPE} · {trigger.name} · {said}",
        item_id=item.id if item is not None else None,
        item_key=item.tracker_key if item is not None else None,
    )


# ───────────────────────────── A mailbox that does not answer ─────────────────────────────


async def _failed(
    session: AsyncSession,
    project: Project,
    box: _Box,
    cursor: MailCursor,
    stopped: _Stop,
    now: datetime,
) -> None:
    """A refusal marks the connector at once; a server that cannot be reached, once it has lasted. Marked,
    the mailbox is read every fifteen minutes, and its owner was told once."""
    cursor.failing_since = cursor.failing_since or now
    if not stopped.refused and cursor.next_at is None and now - _utc(cursor.failing_since) < SLOWED:
        return
    first = cursor.next_at is None
    cursor.next_at = now + SLOWED
    box.connector.status = "error"
    box.connector.last_error = f"{UNREAD}{stopped.reason}"[:1000]
    if not first:
        return
    log.warning("mail.unread", connector=box.connector.id, project=project.slug, why=stopped.reason)
    reference = f"{box.connector.id}:{int(_utc(cursor.failing_since).timestamp())}"
    await administrator_notices.tell_administrators(
        session, NOTICE_KIND, reference, org_id=project.org_id, path="/admin/connectors"
    )
    await _tell_its_owner(session, project, box.connector, reference)


async def _tell_its_owner(
    session: AsyncSession, project: Project, connector: OrgConnector, reference: str
) -> None:
    """The person who declared the connector, when they are not told as an administrator already."""
    owner = await personal_notices.member_by_address(session, project.org_id, connector.created_by or "")
    organisation = await session.get(Organization, project.org_id)
    if owner is None or organisation is None:
        return
    await personal_notices.queue(
        session,
        org_id=project.org_id,
        user_id=owner.id,
        kind=NOTICE_KIND,
        reference=reference,
        payload={
            "kind": NOTICE_KIND,
            "title": "A mailbox is not read",
            "line": f"{organisation.slug} · {project.slug} · {connector.name}",
            "url": f"{await org_base_url(organisation.slug)}/projects/{project.slug}",
            "refs": {},
        },
    )
