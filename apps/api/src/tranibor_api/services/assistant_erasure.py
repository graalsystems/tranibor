# SPDX-License-Identifier: Apache-2.0
"""Erasure and export of an assistant's personal data (S63-16, ADR 0133 point 6, ADR 0136).

- `by_user` (`DELETE /me/assistants/{org}/{slug}`): everything of the caller's in one installation: the
  artifacts its discussions wrote for them, kept or not, shared or not, with the grants that name them on
  other people's (S95-08, ADR 0295 §12, `person_artifacts.erase_of_person`: first, so that the receipt
  counts every one of them), their conversations with the transcripts, their `user` and `user_subject`
  memories (stores, facts, profiles), and whatever the holders registered in `USER_ERASERS` hold of a
  person: standing delegations (S63-14), task subscriptions, task artifacts and connected accounts
  (`task_erasure`, S63-16). Always open to the person: it is their right, and the manifest cannot take it
  away. Nor can their removal from the organisation (`erase_as_former_member`): what they left behind is
  still theirs to erase, and the artifacts they kept wait for exactly that.
- `by_subject` (`POST /orgs/{org}/assistants/{slug}/erasure`, `assistant:audit`, only when the manifest's
  `policy.data.erasure` lists `by_subject`): `export` returns every memory of the subject across every user of
  the installation and the conversations where it was resolved; `erase` deletes those memories and redacts
  those conversations (their messages and transcript events replaced by a marker, their metadata kept) or
  deletes them, deletes the artifacts of the task runs whose reads (the reads journal) were about it, and
  deletes the revisions of people's artifacts written in a discussion once it had read about it (S95-08,
  ADR 0295 §12, `discussions_about`). The rows of other people are under row-level security, so this runs
  in the platform scope once the caller's right is checked, and every statement names the installation.

Both are written in the audit log: who, which installation, how many rows. The subject's key is recorded as a
digest, never in clear. The reads journal keeps its lines (it is the accountability record) but loses the key
of an erased subject.
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record as audit
from ..db.models import (
    AgentSessionEvent,
    AgentSessionRecord,
    AssistantInstallation,
    AssistantRead,
    MemoryFact,
    MemoryProfile,
    MemoryStore,
)
from ..db.session import in_platform_scope
from ..errors import ApiError, conflict, forbidden
from ..object_store import object_store
from ..rbac import Principal
from ..schemas.assistant_memory import MemorySubject
from ..schemas.assistant_reads import (
    SubjectConversation,
    SubjectErasure,
    SubjectErasureRequest,
    SubjectMemory,
    SubjectMemoryFact,
    UserErasure,
)
from . import assistants, person_artifacts
from .assistant_reads import ERASED
from .conversations import delete_conversation
from .organisations import organisation_by_slug

REDACTED = "[redacted]"

#: What else holds a person's data in an installation, by name: `(session, installation, user_id)` removes
#: it and answers how many rows went. Delegations, task data and connected accounts register here.
UserEraser = Callable[[AsyncSession, AssistantInstallation, str], Awaitable[int]]
USER_ERASERS: dict[str, UserEraser] = {}


#: The prefix of the pseudonym a journal line carries once its person was erased.
ERASED_USER = "erased-user"


def digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


# -- by user ---------------------------------------------------------------------------------------------


async def pseudonymise_reads(session: AsyncSession, installation: AssistantInstallation, user_id: str) -> int:
    """The person's lines of the reads journal keep what was read (need, operation, subject, when) but lose
    who: `user_id` becomes `erased-user:<random>`, one token for this erasure so that the lines still read as
    one person's, a value nothing links back (no hash of the id, which anyone with the user list could
    recompute). ADR 0133 point 6 says the journal is the evidence of what the installation read and lists
    no deletion of it: erasing the person's data removes the reference to the person, not the evidence."""
    token = f"{ERASED_USER}:{secrets.token_hex(8)}"
    done = await session.execute(
        update(AssistantRead)
        .where(AssistantRead.installation_id == installation.id, AssistantRead.user_id == user_id)
        .values(user_id=token)
        .execution_options(synchronize_session=False)
    )
    return int(done.rowcount or 0)  # type: ignore[attr-defined]


async def _delete_stores(session: AsyncSession, stores: list[MemoryStore]) -> tuple[int, int, int]:
    """Deletes the stores with their facts and profiles: `(stores, facts, profiles)`."""
    ids = [s.id for s in stores]
    if not ids:
        return 0, 0, 0
    facts = await session.execute(delete(MemoryFact).where(MemoryFact.memory_store_id.in_(ids)))
    profiles = await session.execute(delete(MemoryProfile).where(MemoryProfile.memory_store_id.in_(ids)))
    for store in stores:
        await session.delete(store)
    await session.flush()
    return len(ids), int(facts.rowcount or 0), int(profiles.rowcount or 0)  # type: ignore[attr-defined]


async def _erase_user(
    session: AsyncSession, principal: Principal, installation: AssistantInstallation
) -> tuple[UserErasure, int]:
    """Removes what belongs to the caller in the installation: the receipt, and how many lines of the
    reads journal lost their name (the receipt does not count them)."""
    from . import assistant_delegations, task_erasure  # noqa: F401 - both register their erasers on import

    user_id = principal.user_id
    # Before the discussions go: each would take the artifacts nobody kept with it, and the receipt
    # would count the kept ones only. The object store refusing one object fails the whole erasure (502).
    # The work items whose artifacts go further down are named now: a work item is held before any artifact.
    artifacts = await person_artifacts.erase_of_person(
        session,
        object_store(),
        installation,
        principal,
        work_items=await task_erasure.items_of_person(session, installation, user_id),
    )
    lines = await pseudonymise_reads(session, installation, user_id)
    conversations = list(
        (
            await session.execute(
                select(AgentSessionRecord).where(
                    AgentSessionRecord.installation_id == installation.id,
                    AgentSessionRecord.user_id == user_id,
                    AgentSessionRecord.kind == "conversation",
                )
            )
        ).scalars()
    )
    for conversation in conversations:
        await delete_conversation(session, conversation)
    stores = list(
        (
            await session.execute(
                select(MemoryStore).where(
                    MemoryStore.installation_id == installation.id, MemoryStore.user_id == user_id
                )
            )
        ).scalars()
    )
    n_stores, n_facts, n_profiles = await _delete_stores(session, stores)
    others = {name: await eraser(session, installation, user_id) for name, eraser in USER_ERASERS.items()}
    others.update(artifacts)
    report = UserErasure(
        conversations=len(conversations),
        memory_stores=n_stores,
        memory_facts=n_facts,
        memory_profiles=n_profiles,
        others=others,
    )
    return report, lines


async def _journal(
    session: AsyncSession,
    principal: Principal,
    org: str,
    installation: AssistantInstallation,
    report: UserErasure,
) -> None:
    await audit(
        session,
        principal,
        "assistant.erasure.by_user",
        org_id=installation.org_id,
        target_type="assistant",
        target_id=installation.id,
        organisation=org,
        **report.model_dump(),
    )


async def erase_user(
    session: AsyncSession, principal: Principal, org: str, installation: AssistantInstallation
) -> UserErasure:
    """Removes what belongs to the caller in the installation, and journals it."""
    report, _ = await _erase_user(session, principal, installation)
    await _journal(session, principal, org, installation, report)
    return report


def not_a_members(org: str) -> ApiError:
    """What the person's own erasure answers someone the organisation holds nothing of."""
    return forbidden(f"the data of an assistant of {org} is its members'")


async def erase_as_former_member(
    session: AsyncSession, principal: Principal, org: str, slug: str
) -> UserErasure:
    """The erasure by user of someone who holds no role in the organisation any more (S95-08): removed
    from it first, erased later. What they left in the installation is still theirs, and nobody else's
    request erases it: the artifacts they kept stay until this (ADR 0295 §12).

    Their session sees nothing of the organisation (row-level security), so this runs at the platform
    scope, and every statement names the installation and the caller. It answers the SAME refusal whether
    the organisation does not exist, the assistant does not exist, or nothing of the caller's is held
    there: someone who never was a member learns nothing of an organisation by asking, not even which
    assistants it installed. Asked again once everything went, it therefore refuses: there is nothing left
    to say yes to."""
    async with in_platform_scope(session):
        try:
            organisation = await organisation_by_slug(session, org)
            installation = await assistants.installation(session, organisation.id, slug)
        except ApiError as missing:
            if missing.status_code != 404:
                raise
            raise not_a_members(org) from None
        report, lines = await _erase_user(session, principal, installation)
        held = lines + sum(report.model_dump(exclude={"others"}).values()) + sum(report.others.values())
        if not held:
            raise not_a_members(org)
        await _journal(session, principal, org, installation, report)
        # Written here, not at the commit: the audit row is the organisation's, and the caller's own scope
        # names no organisation once this block is left.
        await session.flush()
    return report


# -- by subject ------------------------------------------------------------------------------------------


async def require_mode(session: AsyncSession, installation: AssistantInstallation, mode: str) -> None:
    """The manifest must list the mode in `policy.data.erasure`: a plugin that declared none offers none."""
    document = await assistants.manifest(session, installation)
    offered = (((document or {}).get("policy") or {}).get("data") or {}).get("erasure") or []
    if mode not in offered:
        raise conflict(f"the manifest of `{installation.slug}` does not offer erasure `{mode}`")


def _is_subject(entry: Any, subject: MemorySubject) -> bool:
    return isinstance(entry, dict) and entry.get("type") == subject.type and entry.get("key") == subject.key


async def _stores_of(
    session: AsyncSession, installation: AssistantInstallation, subject: MemorySubject
) -> list[MemoryStore]:
    rows = await session.execute(
        select(MemoryStore)
        .where(
            MemoryStore.installation_id == installation.id,
            MemoryStore.scope == "user_subject",
            MemoryStore.subject_type == subject.type,
            MemoryStore.subject_key == subject.key,
        )
        .order_by(MemoryStore.user_id, MemoryStore.slug)
    )
    return list(rows.scalars())


async def _conversations_of(
    session: AsyncSession, installation: AssistantInstallation, subject: MemorySubject
) -> list[AgentSessionRecord]:
    rows = await session.execute(
        select(AgentSessionRecord)
        .where(
            AgentSessionRecord.installation_id == installation.id,
            AgentSessionRecord.kind == "conversation",
        )
        .order_by(AgentSessionRecord.created_at, AgentSessionRecord.id)
    )
    # The column is JSON, read on both dialects: the filter is made here.
    return [r for r in rows.scalars() if any(_is_subject(e, subject) for e in r.resolved_subjects or [])]


def redact_message(message: dict[str, Any]) -> dict[str, Any]:
    """The message with what was said replaced: its content and the arguments of its tool calls."""
    out = dict(message)
    out.pop("mentions", None)  # their titles are words about the subject too
    if out.get("content"):
        out["content"] = REDACTED
    if isinstance(out.get("tool_calls"), list):
        out["tool_calls"] = [
            {**c, "function": {**c["function"], "arguments": REDACTED}}
            if isinstance(c, dict) and isinstance(c.get("function"), dict)
            else c
            for c in out["tool_calls"]
        ]
    return out


async def _redact(session: AsyncSession, record: AgentSessionRecord, subject: MemorySubject) -> None:
    record.messages = [redact_message(m) for m in record.messages or []]
    record.archived_messages = [redact_message(m) for m in record.archived_messages or []]
    record.title = REDACTED if record.title else None
    record.context = {"redacted": True} if record.context else None
    record.resolved_subjects = [e for e in record.resolved_subjects or [] if not _is_subject(e, subject)]
    events = await session.execute(select(AgentSessionEvent).where(AgentSessionEvent.session_id == record.id))
    for event in events.scalars():
        # Numbers and flags (the turn, its cost) are metadata; every text or structure is content.
        event.payload = {
            k: v for k, v in (event.payload or {}).items() if isinstance(v, bool | int | float)
        } | {"redacted": True}


async def discussions_about(
    session: AsyncSession,
    installation: AssistantInstallation,
    subject: MemorySubject,
    resolved: list[AgentSessionRecord],
) -> dict[str, datetime | None]:
    """The discussions of the installation that read about `subject`, each with the moment of its first
    such read: what `person_artifacts.erase_of_subject` erases the revisions from (ADR 0295 §12).

    A revision's provenance holds references (a base, a document, a connector's operation, a host), never
    a subject: the subject of a read is in the reads journal alone, which names the discussion and the
    moment and outlives the discussion. So a revision "names the subject" when its discussion had read
    about it by the time it was written.

    A line of the journal names ONE subject, the first its result carried, while a resolver may answer
    several. So for a discussion that resolved the subject (`resolved`, what this erasure redacts or
    deletes) the moment is the earlier of its first line about the subject and its first line under the need
    that resolved it, whatever subject that line names. Without any line of that need there is no moment
    (`None`): every revision the discussion wrote goes."""
    rows = await session.execute(
        select(AssistantRead.conversation_id, func.min(AssistantRead.at))
        .where(
            AssistantRead.installation_id == installation.id,
            AssistantRead.subject_type == subject.type,
            AssistantRead.subject_key == subject.key,
            AssistantRead.conversation_id.is_not(None),
        )
        .group_by(AssistantRead.conversation_id)
    )
    since: dict[str, datetime | None] = {str(conversation): first for conversation, first in rows.tuples()}
    if not resolved:
        return since
    under = await session.execute(
        select(AssistantRead.conversation_id, AssistantRead.need, func.min(AssistantRead.at))
        .where(
            AssistantRead.installation_id == installation.id,
            AssistantRead.conversation_id.in_([conversation.id for conversation in resolved]),
        )
        .group_by(AssistantRead.conversation_id, AssistantRead.need)
    )
    first_under = {(str(conversation), need): first for conversation, need, first in under.tuples()}
    for conversation in resolved:
        moments = [
            first_under.get((conversation.id, str(entry.get("need"))))
            for entry in conversation.resolved_subjects or []
            if _is_subject(entry, subject)
        ]
        if conversation.id in since:
            moments.append(since[conversation.id])
        known = [moment for moment in moments if moment is not None]
        since[conversation.id] = min(known) if len(known) == len(moments) else None
    return since


async def _export(
    session: AsyncSession, stores: list[MemoryStore], conversations: list[AgentSessionRecord]
) -> tuple[list[SubjectMemory], list[SubjectConversation]]:
    memories: list[SubjectMemory] = []
    for store in stores:
        facts = (
            await session.execute(
                select(MemoryFact)
                .where(MemoryFact.memory_store_id == store.id)
                .order_by(MemoryFact.created_at, MemoryFact.id)
            )
        ).scalars()
        profiles = (
            await session.execute(
                select(MemoryProfile)
                .where(MemoryProfile.memory_store_id == store.id)
                .order_by(MemoryProfile.version)
            )
        ).scalars()
        memories.append(
            SubjectMemory(
                user_id=store.user_id or "",
                space=store.slug,
                facts=[
                    SubjectMemoryFact(id=f.id, content=f.content, status=f.status, created_at=f.created_at)
                    for f in facts
                ],
                profiles=[
                    {"version": p.version, "status": p.status, "document": p.document} for p in profiles
                ],
            )
        )
    listed = [
        SubjectConversation(
            id=c.id,
            user_id=c.user_id,
            title=c.title,
            created_at=c.created_at,
            last_activity_at=c.last_activity_at,
        )
        for c in conversations
    ]
    return memories, listed


async def by_subject(
    session: AsyncSession,
    principal: Principal,
    org: str,
    installation: AssistantInstallation,
    request: SubjectErasureRequest,
) -> SubjectErasure:
    """Exports or erases one subject across every user of the installation; journaled with who did it."""
    from . import task_erasure  # which registers its erasers here on import

    await require_mode(session, installation, "by_subject")
    subject = request.subject
    report = SubjectErasure(mode=request.mode, subject=subject)
    async with in_platform_scope(session):
        stores = await _stores_of(session, installation, subject)
        conversations = await _conversations_of(session, installation, subject)
        since = await discussions_about(session, installation, subject, conversations)
        items = await task_erasure.items_about(session, installation, subject)
        if request.mode == "export":
            report.memories, report.conversations = await _export(session, stores, conversations)
            report.task_artifacts = await task_erasure.export_subject_artifacts(
                session, installation, subject
            )
            report.person_artifact_revisions = await person_artifacts.count_of_subject(
                session, installation, since, items
            )
        else:
            # Before anything else goes: the object store refusing one object fails the erasure (502)
            # with no row deleted, and before the discussions, which would take what nobody kept whole.
            artifacts = await person_artifacts.erase_of_subject(
                session, object_store(), installation, since, principal, work_items=items
            )
            report.person_artifact_revisions_erased = artifacts.revisions
            report.person_artifacts_erased = artifacts.heads
            report.memories_erased = (await _delete_stores(session, stores))[0]
            report.task_artifacts_erased = await task_erasure.erase_subject_artifacts(
                session, items, principal
            )
            for conversation in conversations:
                if request.conversations == "delete":
                    await delete_conversation(
                        session, conversation, principal, why=person_artifacts.BY_SUBJECT
                    )
                    report.conversations_deleted += 1
                else:
                    await _redact(session, conversation, subject)
                    report.conversations_redacted += 1
            await session.execute(
                update(AssistantRead)
                .where(
                    AssistantRead.installation_id == installation.id,
                    AssistantRead.subject_type == subject.type,
                    AssistantRead.subject_key == subject.key,
                )
                .values(subject_key=ERASED)
            )
            await session.flush()
    await audit(
        session,
        principal,
        f"assistant.{request.mode}.by_subject",
        org_id=installation.org_id,
        target_type="assistant",
        target_id=installation.id,
        organisation=org,
        subject_type=subject.type,
        subject_digest=digest(subject.key),
        memories=len(stores) if request.mode == "export" else report.memories_erased,
        conversations=len(conversations),
        conversation_mode=request.conversations if request.mode == "erase" else None,
        task_artifacts=len(report.task_artifacts)
        if request.mode == "export"
        else report.task_artifacts_erased,
        person_artifact_revisions=report.person_artifact_revisions
        if request.mode == "export"
        else report.person_artifact_revisions_erased,
        person_artifacts=report.person_artifacts_erased,
    )
    return report
