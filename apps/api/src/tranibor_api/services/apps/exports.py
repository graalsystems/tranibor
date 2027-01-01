# SPDX-License-Identifier: Apache-2.0
"""A customer's data written out as one archive (S112-45).

**Asked, then made.** `ask` leaves a row `preparing`; `run`, each minute, takes one under a lease and writes
the ZIP to the object store as it is made (`put_stream`): the database is read in pages, each closed before
its lines go out, and no more than a part of the archive is held.

**One writer.** The lease is also the fence: a worker renews `lease_until` only while it still holds the
value it set, and marks the export `ready` on the same condition. Each attempt writes under a key of its own,
so that a worker that lost its turn overwrites nothing and removes what it wrote.

**What leaves** is the customer's: their work, their messages, their documents, their people. The partner's
is not (prompts, agents, runs, costs, connectors), no secret is, and what a work item marked by a restricted
knowledge base produced is not (ADR 0114, point 6: what leaves the platform carries none of it). `EXPORTED`
and `NOT_EXPORTED` say so for every table that holds something of a project; the archive's `README.txt` says
it to the reader."""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import re
import unicodedata
import zipfile
from collections.abc import AsyncIterator, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from uuid import uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectNotFoundError, ObjectStoreError
from tranibor_core import utcnow
from tranibor_core.prompt_cache import content_text

from ...config import Settings
from ...db.models import (
    Action,
    ActionEffect,
    AgentSessionRecord,
    AppExport,
    AppGrant,
    AppInstallation,
    AppInvitation,
    AppPhoneMessage,
    ArtifactRecord,
    HumanRequest,
    KnowledgeBase,
    KnowledgeDocument,
    MemoryFact,
    Organization,
    Project,
    User,
    WorkItem,
    WorkItemMessage,
)
from ...db.session import session_scope
from ...errors import conflict, not_found
from ...knowledge import originals
from ...knowledge.access import PERSONAL as PERSONAL_BASE
from ...logging import get_logger
from ...object_store import object_store
from ...rbac import Principal
from .. import confidential
from ..artifacts import ArtifactCorruptedError, read_content, sent_by_caller
from ..budgets import lock_budget_scopes
from ..conversation_web import read_restricted
from ..plugin_files import app_at
from . import people

log = get_logger("tranibor.apps.exports")

LEASE: Final = timedelta(minutes=5)
#: How long an archive that is ready is kept.
KEPT: Final = timedelta(days=7)
#: Past this, an export still `preparing` is given up: its worker dies every time.
GIVE_UP: Final = timedelta(days=1)
MEDIA_TYPE: Final = "application/zip"
#: How much of the archive is gathered before it is handed to the store.
_PIECE: Final = 1024 * 1024
_PAGE: Final = 100

#: Where each table's rows are found in the archive.
EXPORTED: Final[Mapping[str, str]] = {
    "work_items": "work-items.jsonl",
    "human_requests": "work-items.jsonl: the decisions, who took them and when",
    "work_item_messages": "messages.jsonl",
    "app_phone_messages": "messages.jsonl",
    "actions": "actions.jsonl",
    "action_effects": "actions.jsonl: what was sent",
    "artifacts": "documents/",
    "knowledge_bases": "knowledge/: the project's own",
    "knowledge_documents": "knowledge/",
    "memory_facts": "knowledge/memory.jsonl",
    "agent_sessions": "conversations.jsonl: the discussions held in the app",
    "app_installations": "settings.json",
    "app_grants": "people.csv",
    "app_invitations": "people.csv: who was invited and has not come",
}

_MACHINERY: Final = "how the work is run, not what it is about: the partner's"
_SECRET: Final = "a secret, or what stands for one: never written out"  # noqa: S105 - a reason, not one
_PASSING: Final = "what a screen or a device needs for a while; its content is in the files above"
_DERIVED: Final = "made from what is exported above"
_PARTNERS: Final = "the partner's own definitions and settings"
_PERSONAL: Final = "one person's own, of the organisation or the platform, not this customer's"

#: Why a table that holds something of a project, or of an installation, is not in the archive.
NOT_EXPORTED: Final[Mapping[str, str]] = {
    "a2a_push_configs": _SECRET,
    "agent_credentials": _SECRET,
    "agent_evaluations": _MACHINERY,
    "agent_notifications": _PERSONAL,
    "agent_promotion_requests": _PARTNERS,
    "agent_releases": _PARTNERS,
    "agent_session_events": "the trace of a turn, prompts and tools included: the partner's",
    "agent_stars": _PERSONAL,
    "agent_suite_checks": _MACHINERY,
    "agent_versions": "the agents' prompts: the partner's",
    "agent_watches": _PERSONAL,
    "agents": "the agents and their prompts: the partner's",
    "api_tokens": _SECRET,
    "app_devices": "a phone's registration: it holds nothing of the customer's business",
    "app_exports": "the archives themselves",
    "app_requests": _PASSING,
    "app_rollout_steps": _MACHINERY,
    "app_sign_in_codes": _SECRET,
    "app_uploads": "files sent and not yet taken: one that was taken is in documents/",
    "app_rollouts": _MACHINERY,
    "audit_log": "the journal of the platform, sealed entry to entry: the README says it",
    "audit_chain_heads": "the head of the organisation's journal, a hash and a number: nothing of a customer",
    "budget_alerts": "costs: the partner's",
    "chat_events": _PASSING,
    "connected_accounts": _SECRET,
    "device_authorizations": _SECRET,
    "event_rules": _PARTNERS,
    "github_installations": _PARTNERS,
    "lent_accounts": _SECRET,
    "linked_accounts": _PERSONAL,
    "mcp_server_requests": _PARTNERS,
    "notice_channels": _SECRET,
    "object_deletions": "keys of files waiting to be deleted",
    "org_workflows": "the partner's workflows",
    "outpost_enrolments": _SECRET,
    "outpost_instances": _MACHINERY,
    "outposts": _PARTNERS,
    "passkey_challenges": _SECRET,
    "passkeys": _SECRET,
    "personal_notices": _PERSONAL,
    "remote_credentials": _SECRET,
    "usage_activity": "who used the platform, and when: the platform's counting",
    "artifact_grants": "who a copy was shared with, inside the organisation",
    "artifact_heads": "copies people made of the documents, which are in documents/",
    "artifact_page_openings": _PERSONAL,
    "artifact_reads": _PERSONAL,
    "artifact_records": "rows people typed into a page of their own",
    "artifact_schedules": _PERSONAL,
    "assistant_knowledge_bindings": _PARTNERS,
    "assistant_launch_bindings": _PARTNERS,
    "assistant_reads": "the journal of what assistants read: the platform's audit",
    "assistant_tool_bindings": _PARTNERS,
    "automation_grants": _PARTNERS,
    "change_requests": "code changes: an app's work makes none",
    "code_sessions": "code sessions of the partner's developers",
    "connector_operations": _PARTNERS,
    "connectors": _SECRET,
    "conversation_actions": "what a discussion proposed: what was done is in actions.jsonl",
    "conversation_feedback": "the partner's quality notes",
    "conversation_interfaces": _PASSING,
    "conversation_sources": "which documents a discussion read: the documents are above",
    "cost_ledger": "costs: the partner's",
    "decision_records": "what a model answered and how sure it was: the partner's",
    "delegations": _PERSONAL,
    "deployments": "software deployments: an app's work makes none",
    "erased_projects": "what is left of a project that was erased",
    "event_proposals": "a person's own proposals from a chat",
    "events": "the platform's internal events",
    "findings": "what agents noticed about their own work: the partner's",
    "gateway_keys": _SECRET,
    "hand_off_receipts": "digests that prove one step read what another wrote",
    "knowledge_chunks": _DERIVED,
    "knowledge_conflicts": _DERIVED,
    "knowledge_distillation_parts": _DERIVED,
    "knowledge_grants": "who reads a knowledge base, inside the organisation",
    "knowledge_ocr_pages": _DERIVED,
    "knowledge_seed_tombstones": _PARTNERS,
    "knowledge_sources": "where the partner's knowledge is synchronised from, and its access",
    "knowledge_update_proposals": _PARTNERS,
    "machine_accounts": _SECRET,
    "mail_cursors": "how far a mailbox was read",
    "memberships": "the partner's people: the app's account screen names them",
    "memory_ingestions": _MACHINERY,
    "memory_profiles": _PARTNERS,
    "memory_stores": "a memory's settings; its facts are in knowledge/memory.jsonl",
    "model_catalogue_grants": _PARTNERS,
    "model_profiles": _PARTNERS,
    "model_requests": _PARTNERS,
    "network_decisions": _MACHINERY,
    "org_connector_projects": _PARTNERS,
    "org_connectors": _SECRET,
    "org_egress_rules": _PARTNERS,
    "org_secrets": _SECRET,
    "outpost_calls": _MACHINERY,
    "outpost_runs": _MACHINERY,
    "output_publications": "which outputs are published inside the organisation",
    "place_notices": _PASSING,
    "policies": _PARTNERS,
    "project_agents": _PARTNERS,
    "project_operation_policies": _PARTNERS,
    "push_deliveries": _PASSING,
    "push_subscriptions": _SECRET,
    "received_events": "the receipts of outside events: what they brought is in the files above",
    "releases": "software releases: an app's work makes none",
    "run_capability_grants": _MACHINERY,
    "run_events": "the trace of each run, prompts and tools included: the partner's",
    "runs": _MACHINERY,
    "scoped_skill_versions": _PARTNERS,
    "scoped_skills": _PARTNERS,
    "skill_share_requests": _PARTNERS,
    "standing_acceptances": "what people of the partner agreed to take on in advance",
    "task_events": _PERSONAL,
    "task_subscriptions": _PERSONAL,
    "tool_offers": _PARTNERS,
    "trigger_tokens": _SECRET,
    "user_avatars": _PERSONAL,
    "user_sessions": _SECRET,
    "users": "the accounts: the app's people are named in people.csv",
    "webhook_deliveries": "receipts of the calls received",
    "work_item_dependencies": "which work waited for which: the order of the work",
    "work_item_responsibility": "who at the partner held each piece of work",
    "workflow_defs": "the partner's workflows",
    "write_batch_lines": "a run's list of writes before approval: what was done is in actions.jsonl",
    "write_batches": "a run's list of writes before approval: what was done is in actions.jsonl",
}

_SECRET_KEY: Final = re.compile(
    r"(?i)pass(word|wd)|secret|token|api[_-]?key|authori[sz]ation|credential|cookie"
)
#: The keys of a declared call that are the platform's own.
_PLATFORMS: Final = frozenset({"as_written", "instance"})
_FORMULA: Final = ("=", "+", "-", "@", "\t", "\r", "\n")
#: A formula that would begin a cell of its own where a spreadsheet splits at `;`, a tab or a line.
_WITHIN: Final = re.compile(r"(?<=[;\t\r\n])(?=[=+\-@])")
_RESERVED: Final = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
)


# ───────────────────────────── asked, read, taken away ─────────────────────────────


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


def described(row: AppExport, *, now: datetime | None = None) -> dict[str, Any]:
    """`AppExport` of the contract. One past its date reads `expired` before the pass has taken it."""
    expires = _aware(row.expires_at)
    status = row.status
    if status == "ready" and expires is not None and expires <= (now or utcnow()):
        status = "expired"
    return {
        "id": row.id,
        "status": status,
        "asked_at": _aware(row.asked_at),
        "expires_at": expires,
        "bytes": row.bytes,
    }


async def ask(session: AsyncSession, principal: Principal, installation: AppInstallation) -> AppExport:
    """A new export that waits; one at a time for a customer."""
    await lock_budget_scopes(session, [f"app-export:{installation.id}"])
    async with confidential.unfiltered(session):
        waiting = await session.execute(
            select(AppExport.id)
            .where(AppExport.installation_id == installation.id, AppExport.status == "preparing")
            .limit(1)
        )
        if waiting.first() is not None:
            raise conflict("an export of this customer is being prepared", extra={"code": "export_running"})
    row = AppExport(
        org_id=installation.org_id,
        installation_id=installation.id,
        asked_by=principal.user_id,
        asked_at=utcnow(),
    )
    session.add(row)
    await session.flush()
    return row


async def one(session: AsyncSession, installation: AppInstallation, export_id: str) -> AppExport:
    async with confidential.unfiltered(session):
        row = await session.get(AppExport, export_id)
    if row is None or row.installation_id != installation.id:
        raise not_found("Export", export_id)
    return row


async def latest(session: AsyncSession, installation_id: str) -> AppExport | None:
    async with confidential.unfiltered(session):
        found = await session.execute(
            select(AppExport)
            .where(AppExport.installation_id == installation_id)
            .order_by(AppExport.asked_at.desc(), AppExport.id.desc())
            .limit(1)
        )
    return found.scalar_one_or_none()


async def content(row: AppExport) -> AsyncIterator[bytes]:
    """The archive of an export that is ready, piece by piece; 404 for any other. The first piece is read
    here, so that a store that does not have it is refused before the answer starts."""
    if described(row)["status"] != "ready" or row.storage_key is None:
        raise not_found("Export", row.id)
    pieces = object_store().get_stream(row.storage_key)
    try:
        first = await anext(pieces, b"")
    except ObjectNotFoundError:
        raise not_found("Export", row.id) from None

    async def whole() -> AsyncIterator[bytes]:
        yield first
        async for piece in pieces:
            yield piece

    return whole()


# ───────────────────────────── the pass ─────────────────────────────


class _LeaseLostError(Exception):
    """Another worker took the export over, or it is gone."""


@dataclass
class _Job:
    export_id: str
    key: str
    #: The value this worker wrote in `lease_until`: its fence.
    lease: datetime
    org_id: str
    installation_id: str
    renewed: datetime = field(default_factory=utcnow)

    def held(self) -> Any:
        return update(AppExport).where(
            AppExport.id == self.export_id,
            AppExport.status == "preparing",
            AppExport.lease_until == self.lease,
        )

    async def renew(self) -> None:
        now = utcnow()
        if now - self.renewed < LEASE / 4:
            return
        lease = now + LEASE
        async with session_scope(orgs="*") as session:
            done = await session.execute(self.held().values(lease_until=lease))
            if getattr(done, "rowcount", 0) != 1:
                raise _LeaseLostError
        self.lease, self.renewed = lease, now


async def _discard(key: str) -> None:
    try:
        await object_store().delete(key)
    except ObjectStoreError as failed:
        log.warning("apps.export.not_deleted", key=key, error=str(failed)[:200])


async def _expire(now: datetime) -> None:
    """The bytes of an archive past its date go; a store that keeps them leaves the row for the next round."""
    async with session_scope(orgs="*") as session:
        due = (
            await session.execute(
                select(AppExport.id, AppExport.storage_key)
                .where(AppExport.status == "ready", AppExport.expires_at <= now)
                .limit(_PAGE)
            )
        ).all()
    for export_id, key in due:
        try:
            if key is not None:
                await object_store().delete(key)
        except ObjectStoreError as failed:
            log.warning("apps.export.not_deleted", error=str(failed)[:200])
            continue
        async with session_scope(orgs="*") as session:
            await session.execute(
                update(AppExport)
                .where(AppExport.id == export_id, AppExport.status == "ready")
                .values(status="expired", storage_key=None)
            )


async def _claim(now: datetime) -> _Job | None:
    """The oldest export nobody holds, held."""
    former: list[str] = []
    job: _Job | None = None
    async with session_scope(orgs="*") as session:
        while job is None:
            row = (
                await session.execute(
                    select(AppExport)
                    .where(
                        AppExport.status == "preparing",
                        or_(AppExport.lease_until.is_(None), AppExport.lease_until < now),
                    )
                    .order_by(AppExport.asked_at, AppExport.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
            ).scalar_one_or_none()
            if row is None:
                break
            if row.storage_key is not None:
                former.append(row.storage_key)
            if now - (_aware(row.asked_at) or now) > GIVE_UP:
                row.status, row.storage_key, row.lease_until = "failed", None, None
                await session.flush()
                continue
            row.lease_until = now + LEASE
            # Written before the bytes are: an erasure finds what this attempt may leave.
            row.storage_key = f"orgs/{row.org_id}/app-exports/{row.id}/{uuid4().hex}.zip"
            job = _Job(row.id, row.storage_key, row.lease_until, row.org_id, row.installation_id)
    for key in former:
        await _discard(key)
    return job


async def run(settings: Settings, *, now: datetime) -> int:
    """Take one export that waits, under a lease, and write it.

    Called every minute by `passes`, on one replica at a time. It opens its own database
    sessions. Returns how many it wrote.
    """
    await _expire(now)
    job = await _claim(now)
    if job is None:
        return 0
    written = 0

    async def counted() -> AsyncIterator[bytes]:
        nonlocal written
        async for piece in _archive(job):
            written += len(piece)
            yield piece

    try:
        await object_store().put_stream(job.key, counted(), MEDIA_TYPE)
    except _LeaseLostError:
        log.warning("apps.export.lease_lost", export=job.export_id)
        return 0
    except Exception as failure:
        log.error("apps.export.failed", export=job.export_id, error=type(failure).__name__)
        async with session_scope(orgs="*") as session:
            await session.execute(job.held().values(status="failed", storage_key=None, lease_until=None))
        return 0
    async with session_scope(orgs="*") as session:
        done = await session.execute(
            job.held().values(status="ready", bytes=written, expires_at=now + KEPT, lease_until=None)
        )
        ready = getattr(done, "rowcount", 0) == 1
    if not ready:
        await _discard(job.key)
    return int(ready)


# ───────────────────────────── the archive ─────────────────────────────


class _Sink(io.RawIOBase):
    """What the ZIP writes to: it cannot seek, so entries carry their sizes after their bytes."""

    def __init__(self) -> None:
        super().__init__()
        self._held: list[bytes] = []
        self.size = 0

    def writable(self) -> bool:
        return True

    def write(self, data: Any) -> int:
        piece = bytes(data)
        self._held.append(piece)
        self.size += len(piece)
        return len(piece)

    def take(self) -> bytes:
        whole = b"".join(self._held)
        self._held, self.size = [], 0
        return whole


@dataclass(frozen=True)
class _Customer:
    """What every file of the archive is read with: plain values."""

    org_id: str
    org_slug: str
    partner: str
    installation_id: str
    project_id: str
    project_slug: str
    customer: str
    #: `settings.json`.
    settings: dict[str, Any]
    #: The work items whose content stays, by id, with their key: marked by a restricted base. It grows while
    #: the archive is made (`_mark`), as work goes on.
    marked: dict[str, str]


@dataclass
class _Notes:
    """What the README says was left out."""

    unreadable: list[str] = field(default_factory=list)
    restricted_bases: list[str] = field(default_factory=list)
    settings_left_out: list[str] = field(default_factory=list)


async def _archive(job: _Job) -> AsyncIterator[bytes]:
    sink = _Sink()
    archive = zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True)
    notes = _Notes()
    customer = await _customer(job, notes)
    async for _ in _files(archive, customer, notes):
        await job.renew()
        if sink.size >= _PIECE:
            yield sink.take()
    archive.writestr("README.txt", _readme(customer, notes))
    archive.close()
    yield sink.take()


async def _customer(job: _Job, notes: _Notes) -> _Customer:
    async with session_scope(orgs="*") as session:
        installation = await session.get(AppInstallation, job.installation_id)
        if installation is None:
            raise _LeaseLostError
        organisation = await session.get(Organization, job.org_id)
        project = await session.get(Project, installation.project_id)
        if organisation is None or project is None:
            raise _LeaseLostError
        files = await app_at(session, job.org_id, installation.plugin_digest, installation.app_name)
        schema = (files.document.get("settings") or {}) if files is not None else None
        settings: dict[str, Any] = {}
        if schema is None:
            notes.settings_left_out = sorted(installation.settings)
        else:
            settings, notes.settings_left_out = without_secrets(installation.settings, schema)
        found = await session.execute(
            select(WorkItem.id, WorkItem.tracker_key, WorkItem.restricted_knowledge).where(
                WorkItem.project_id == project.id
            )
        )
        marked = {item: key for item, key, mark in found.tuples() if mark}
        return _Customer(
            org_id=organisation.id,
            org_slug=organisation.slug,
            partner=organisation.name,
            installation_id=installation.id,
            project_id=project.id,
            project_slug=project.slug,
            customer=installation.customer,
            settings={
                "app": f"{installation.plugin}/{installation.app_name}",
                "version": installation.plugin_version,
                "customer": installation.customer,
                "reference": installation.reference,
                "language": installation.language,
                "time_zone": installation.time_zone,
                "look": installation.look,
                "settings": settings,
            },
            marked=marked,
        )


def _has_secret(node: Any) -> bool:
    if isinstance(node, Mapping):
        if node.get("writeOnly") or node.get("format") == "password":
            return True
        return any(_has_secret(value) for value in node.values())
    return isinstance(node, list) and any(_has_secret(value) for value in node)


def _refers(node: Any) -> bool:
    if isinstance(node, Mapping):
        return "$ref" in node or "$dynamicRef" in node or any(_refers(v) for v in node.values())
    return isinstance(node, list) and any(_refers(v) for v in node)


def without_secrets(values: Mapping[str, Any], schema: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """`values` without what the app marks as not to be read back (`writeOnly`, a password), however deep, and
    the names of what was left out. Where the schema cannot be followed to say, the value is left out."""
    left: list[str] = []
    followed = {"type", "properties", "items", "required", "title", "description", "default", "x-order"}
    indirect = _refers(schema) and _has_secret(schema)

    def walk(value: Any, node: Any, path: str) -> tuple[bool, Any]:
        if isinstance(node, Mapping) and (node.get("writeOnly") or node.get("format") == "password"):
            return False, None
        risky = indirect or (
            isinstance(node, Mapping)
            and any(_has_secret(v) for k, v in node.items() if k not in {"properties", "items"})
        )
        if risky and (path or indirect or set(node) - followed):
            return False, None
        if not _has_secret(node):
            return True, value
        if isinstance(value, Mapping):
            declared = node.get("properties") or {}
            kept: dict[str, Any] = {}
            for name, inner in value.items():
                where = f"{path}.{name}" if path else str(name)
                keep, found = walk(inner, declared.get(name, {}), where)
                if keep:
                    kept[name] = found
                else:
                    left.append(where)
            return True, kept
        if isinstance(value, list) and isinstance(node.get("items"), Mapping):
            walked = [walk(inner, node["items"], f"{path}[]") for inner in value]
            return True, [found for keep, found in walked if keep]
        return False, None

    keep, kept = walk(dict(values), schema, "")
    if not keep:
        return {}, sorted(values)
    return dict(kept), sorted(set(left))


def scrubbed(value: Any) -> Any:
    """The arguments of a call, without what is named like a secret and without the platform's own keys."""
    if isinstance(value, Mapping):
        return {
            str(name): "[removed]" if _SECRET_KEY.search(str(name)) else scrubbed(inner)
            for name, inner in value.items()
            if name not in _PLATFORMS
        }
    if isinstance(value, list):
        return [scrubbed(inner) for inner in value]
    return value


def safe_name(text: str, *, fallback: str = "file") -> str:
    """One name of a path, from text that may come from a stranger: no separator, no leading dot, no control
    character, 80 characters at most, never a name a system keeps for itself."""
    name = unicodedata.normalize("NFC", text)
    name = re.sub(r"[^\w.\- ()]+", "_", name).strip(" .")
    if len(name) > 80:
        stem, dot, ext = name.rpartition(".")
        name = f"{stem[: 79 - len(ext)]}.{ext}" if dot and len(ext) <= 10 else name[:80]
        name = name.strip(" .")
    if name.partition(".")[0].lower() in _RESERVED:
        name = f"_{name}"
    return name or fallback


class _Names:
    """Paths of the archive, never twice the same, whatever the case."""

    def __init__(self) -> None:
        self._taken: set[str] = set()

    def path(self, folder: str, name: str) -> str:
        stem, dot, ext = name.rpartition(".")
        if not dot:
            stem, ext = name, ""
        candidate, number = f"{folder}/{name}", 1
        while candidate.casefold() in self._taken:
            number += 1
            candidate = f"{folder}/{stem}-{number}{dot}{ext}"
        self._taken.add(candidate.casefold())
        return candidate


def cell(value: object) -> str:
    """A cell of a CSV a spreadsheet will not run."""
    text = _WITHIN.sub("'", "" if value is None else str(value))
    return f"'{text}" if text.startswith(_FORMULA) else text


def _when(value: Any) -> Any:
    if isinstance(value, datetime):
        return (_aware(value) or value).isoformat()
    return str(value)


def _line(value: Mapping[str, Any]) -> bytes:
    return (json.dumps(value, ensure_ascii=False, default=_when) + "\n").encode("utf-8", "replace")


async def _jsonl(
    archive: zipfile.ZipFile, name: str, pages: AsyncIterator[list[dict[str, Any]]]
) -> AsyncIterator[None]:
    with archive.open(name, "w", force_zip64=True) as entry:
        async for lines in pages:
            for line in lines:
                entry.write(_line(line))
                yield
    yield


def _bytes(archive: zipfile.ZipFile, path: str, data: bytes) -> Iterable[None]:
    with archive.open(path, "w", force_zip64=True) as entry:
        for start in range(0, len(data), _PIECE):
            entry.write(data[start : start + _PIECE])
            yield


async def _rows(customer: _Customer, query: Any, key: Any, *, size: int = _PAGE) -> AsyncIterator[list[Any]]:
    """The rows of `query` by pages of `key`, each read in a session of its own, closed before it is used."""
    last: Any = None
    while True:
        async with session_scope(orgs=[customer.org_slug]) as session:
            page = query if last is None else query.where(key > last)
            rows = list((await session.execute(page.order_by(key).limit(size))).scalars())
        if not rows:
            return
        last = getattr(rows[-1], key.key)
        yield rows


async def _names_of(customer: _Customer, values: Collection[str | None]) -> dict[str, str]:
    """Who is behind each address: the name this organisation knows them by, never the address."""
    wanted = sorted({v.lower() for v in values if v and "@" in v})
    if not wanted:
        return {}
    async with session_scope(orgs="*") as session:
        users = list((await session.execute(select(User).where(User.email.in_(wanted)))).scalars())
        called = await people.names(session, customer.installation_id, users)
        return {
            user.email.lower(): name for user in users if (name := called.get(user.id)) and "@" not in name
        }


def _who(value: str | None, names: Mapping[str, str]) -> str | None:
    if value is None:
        return None
    if "@" in value:
        return names.get(value.lower(), "somebody without a name")
    return value if value in {"policy", "system"} else names.get(value.lower(), "somebody without a name")


async def _keys_of(customer: _Customer, items: Collection[str | None]) -> dict[str, str]:
    """The keys of these work items. Their marks are read again with them, so it is called after the rows it
    names are read: what a run wrote since the export began is judged by the mark it left."""
    async with session_scope(orgs=[customer.org_slug]) as session:
        found = await session.execute(
            select(WorkItem.id, WorkItem.tracker_key, WorkItem.restricted_knowledge).where(
                WorkItem.id.in_([i for i in items if i]), WorkItem.project_id == customer.project_id
            )
        )
        keys = {}
        for item, key, mark in found.tuples():
            keys[item] = key
            if mark:
                customer.marked[item] = key
        return keys


async def _work_items(customer: _Customer) -> AsyncIterator[list[dict[str, Any]]]:
    query = select(WorkItem).where(WorkItem.project_id == customer.project_id)
    async for items in _rows(customer, query, WorkItem.id):
        async with session_scope(orgs=[customer.org_slug]) as session:
            asked = list(
                (
                    await session.execute(
                        select(HumanRequest)
                        .where(
                            HumanRequest.work_item_id.in_([item.id for item in items]),
                            HumanRequest.decided_at.is_not(None),
                        )
                        .order_by(HumanRequest.decided_at, HumanRequest.id)
                    )
                ).scalars()
            )
        await _keys_of(customer, [item.id for item in items])
        names = await _names_of(customer, [r.decided_by for r in asked])
        decisions: dict[str, list[dict[str, Any]]] = {}
        for request in asked:
            taken = request.decision or {}
            told = {
                "step": request.transition_id,
                "kind": request.kind,
                "asked_at": request.requested_at,
                "decided_at": request.decided_at,
                "by": _who(request.decided_by, names),
            }
            if request.work_item_id not in customer.marked:
                told |= {k: taken[k] for k in ("approved", "answer", "reason", "values") if k in taken}
            decisions.setdefault(str(request.work_item_id), []).append(told)
        lines = []
        for item in items:
            line: dict[str, Any] = {
                "key": item.tracker_key,
                "state": item.state,
                "created_at": item.created_at,
                "closed_at": item.closed_at,
            }
            if item.id in customer.marked:
                line["content_withheld"] = True
            else:
                line |= {"title": item.title, "description": item.body_snapshot, "fields": item.fields}
            lines.append(line | {"decisions": decisions.get(item.id, [])})
        yield lines


async def _messages(customer: _Customer) -> AsyncIterator[list[dict[str, Any]]]:
    query = select(WorkItemMessage).where(WorkItemMessage.project_id == customer.project_id)
    async for rows in _rows(customer, query, WorkItemMessage.id):
        keys = await _keys_of(customer, [r.work_item_id for r in rows])
        yield [
            {
                "work_item": keys.get(r.work_item_id),
                "direction": "received",
                "via": r.via,
                "from": r.sender,
                "text": r.text,
                "at": r.at,
            }
            for r in rows
        ]
    sent = select(AppPhoneMessage).where(AppPhoneMessage.installation_id == customer.installation_id)
    async for messages in _rows(customer, sent, AppPhoneMessage.id):
        async with session_scope(orgs=[customer.org_slug]) as session:
            items = dict(
                (
                    await session.execute(
                        select(Action.id, Action.work_item_id).where(
                            Action.id.in_([m.action_id for m in messages])
                        )
                    )
                )
                .tuples()
                .all()
            )
        keys = await _keys_of(customer, list(items.values()))
        lines = []
        for message in messages:
            item = items.get(message.action_id)
            line = {
                "work_item": keys.get(item or ""),
                "direction": "sent",
                "via": "phone",
                "to": message.to,
                "status": message.status,
                "at": message.reported_at or message.created_at,
            }
            if item not in customer.marked:
                line["text"] = message.text
            lines.append(line)
        yield lines


async def _actions(customer: _Customer) -> AsyncIterator[list[dict[str, Any]]]:
    query = select(Action).where(Action.project_id == customer.project_id)
    async for actions in _rows(customer, query, Action.id):
        async with session_scope(orgs=[customer.org_slug]) as session:
            effects = list(
                (
                    await session.execute(
                        select(ActionEffect)
                        .where(ActionEffect.action_id.in_([a.id for a in actions]))
                        .order_by(ActionEffect.action_id, ActionEffect.position)
                    )
                ).scalars()
            )
        keys = await _keys_of(customer, [a.work_item_id for a in actions])
        names = await _names_of(customer, [d.get("by") for a in actions for d in a.decisions or []])
        lines = []
        for action in actions:
            line: dict[str, Any] = {
                "work_item": keys.get(action.work_item_id or ""),
                "kind": action.kind,
                "status": action.status,
                "created_at": action.created_at,
                "finished_at": action.finished_at,
                "decisions": [
                    {"by": _who(d.get("by"), names), "decision": d.get("decision"), "at": d.get("at")}
                    for d in action.decisions or []
                ],
            }
            if action.work_item_id not in customer.marked:
                line["title"] = action.title
                line["sent"] = [
                    {"operation": e.effect, "status": e.status, "arguments": scrubbed(e.params)}
                    for e in effects
                    if e.action_id == action.id
                ]
            lines.append(line)
        yield lines


async def _conversations(customer: _Customer) -> AsyncIterator[list[dict[str, Any]]]:
    query = select(AgentSessionRecord).where(
        AgentSessionRecord.project_id == customer.project_id,
        AgentSessionRecord.app_installation_id == customer.installation_id,
    )
    async for records in _rows(customer, query, AgentSessionRecord.id, size=10):
        lines = []
        for record in records:
            if read_restricted(record):
                lines.append({"started_at": record.created_at, "content_withheld": True})
                continue
            said = [*(record.archived_messages or []), *(record.messages or [])]
            lines.append(
                {
                    "started_at": record.created_at,
                    # What the person and the assistant said: not the system prompt, not the tools.
                    "messages": [
                        {"role": m["role"], "text": text}
                        for m in said
                        if m.get("role") in {"user", "assistant"} and (text := content_text(m.get("content")))
                    ],
                }
            )
        yield lines


async def _documents(
    archive: zipfile.ZipFile, customer: _Customer, notes: _Notes, names: _Names
) -> AsyncIterator[None]:
    """The outputs of the work items and the files handed to them, every revision."""
    store = object_store()
    query = (
        select(ArtifactRecord)
        .join(WorkItem, WorkItem.id == ArtifactRecord.work_item_id)
        .where(WorkItem.project_id == customer.project_id)
    )
    async for rows in _rows(customer, query, ArtifactRecord.id, size=20):
        keys = await _keys_of(customer, [r.work_item_id for r in rows])
        for row in rows:
            # A file somebody sent is theirs; what a step wrote for a marked work item stays.
            if row.work_item_id in customer.marked and not sent_by_caller(row):
                continue
            key = keys.get(row.work_item_id or "", "")
            label = f"{key}/{row.name} v{row.version}"
            try:
                data = await read_content(store, row)
            except ObjectNotFoundError:
                notes.unreadable.append(label)
                continue
            except ArtifactCorruptedError:
                log.warning("apps.export.artifact_refused", artifact=row.id)
                notes.unreadable.append(label)
                continue
            base = safe_name(row.name)
            extension = mimetypes.guess_extension(row.media_type.partition(";")[0].strip()) or ""
            stem, dot, ext = base.rpartition(".")
            if dot and f".{ext.lower()}" in mimetypes.types_map:
                base, extension = stem, f".{ext}"
            path = names.path(f"documents/{safe_name(key)}", f"{base}-v{row.version}{extension}")
            for _ in _bytes(archive, path, data):
                yield
            yield


def own_bases(org_id: str, project_slug: str) -> Any:
    """The knowledge bases that are this project's and nobody else's."""
    return select(KnowledgeBase).where(
        KnowledgeBase.org_id == org_id,
        KnowledgeBase.owner_project == project_slug,
        KnowledgeBase.scope == "projects",
        KnowledgeBase.kind != PERSONAL_BASE,
    )


def reaches_only(base: KnowledgeBase, project_slug: str) -> bool:
    return set(base.projects or []) <= {project_slug}


async def _knowledge(
    archive: zipfile.ZipFile, customer: _Customer, notes: _Notes, names: _Names
) -> AsyncIterator[None]:
    async with session_scope(orgs=[customer.org_slug]) as session:
        found = await session.execute(own_bases(customer.org_id, customer.project_slug))
        bases = [b for b in found.scalars() if reaches_only(b, customer.project_slug)]
    for base in sorted(bases, key=lambda b: b.slug):
        if base.restricted:
            notes.restricted_bases.append(base.name)
            continue
        query = select(KnowledgeDocument).where(KnowledgeDocument.knowledge_base_id == base.id)
        async for documents in _rows(customer, query, KnowledgeDocument.id, size=20):
            # Each document's bytes are read on their own, one at a time.
            for document in documents:
                async with session_scope(orgs=[customer.org_slug]) as session:
                    found_document = await session.execute(
                        select(
                            KnowledgeDocument.filename,
                            KnowledgeDocument.content,
                            KnowledgeDocument.object_key,
                            KnowledgeDocument.content_sha256,
                            KnowledgeDocument.markdown,
                        ).where(KnowledgeDocument.id == document.id)
                    )
                    filename, inline, key, digest, markdown = found_document.one()
                try:
                    data = await originals.read(customer.org_id, inline, key, digest)
                except originals.OriginalUnavailableError:
                    notes.unreadable.append(f"{base.name}/{filename}")
                    continue
                name = safe_name(filename)
                if data is None:
                    data, name = (markdown or "").encode(), f"{name}.md"
                for _ in _bytes(archive, names.path(f"knowledge/{safe_name(base.slug)}", name), data):
                    yield
                yield


async def _facts(customer: _Customer) -> AsyncIterator[list[dict[str, Any]]]:
    query = select(MemoryFact).where(
        MemoryFact.project_id == customer.project_id, MemoryFact.status == "active"
    )
    async for facts in _rows(customer, query, MemoryFact.id):
        yield [
            {
                "kind": f.kind,
                "subject": f.subject,
                "content": f.content,
                "valid_from": f.valid_from,
                "valid_to": f.valid_to,
            }
            for f in facts
        ]


async def _people(customer: _Customer) -> str:
    async with session_scope(orgs="*") as session:
        granted = (
            (
                await session.execute(
                    select(AppGrant, User)
                    .join(User, User.id == AppGrant.user_id)
                    .where(AppGrant.installation_id == customer.installation_id)
                    .order_by(AppGrant.created_at, AppGrant.id)
                )
            )
            .tuples()
            .all()
        )
        invited = (
            await session.execute(
                select(AppInvitation)
                .where(
                    AppInvitation.installation_id == customer.installation_id,
                    AppInvitation.accepted_at.is_(None),
                    AppInvitation.revoked_at.is_(None),
                )
                .order_by(AppInvitation.created_at, AppInvitation.id)
            )
        ).scalars()
        waiting = list(invited)
        called = await people.names(session, customer.installation_id, [user for _, user in granted])
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["name", "address", "role", "since", "until", "state"])
    for grant, user in granted:
        until = _when(grant.ended_at) if grant.ended_at else ""
        state = "removed" if grant.ended_at else "member"
        row = (called.get(user.id), user.email, grant.role, _when(grant.created_at), until, state)
        writer.writerow([cell(v) for v in row])
    for invitation in waiting:
        sent = _when(invitation.created_at)
        row = (invitation.display_name, invitation.email, invitation.role, sent, "", "invited")
        writer.writerow([cell(v) for v in row])
    return out.getvalue()


async def _files(archive: zipfile.ZipFile, customer: _Customer, notes: _Notes) -> AsyncIterator[None]:
    names = _Names()
    for name, pages in (
        ("work-items.jsonl", _work_items(customer)),
        ("messages.jsonl", _messages(customer)),
        ("actions.jsonl", _actions(customer)),
        ("conversations.jsonl", _conversations(customer)),
        ("knowledge/memory.jsonl", _facts(customer)),
    ):
        async for _ in _jsonl(archive, name, pages):
            yield
    async for _ in _documents(archive, customer, notes, names):
        yield
    async for _ in _knowledge(archive, customer, notes, names):
        yield
    archive.writestr("settings.json", json.dumps(customer.settings, ensure_ascii=False, indent=2))
    archive.writestr("people.csv", await _people(customer))
    yield


def _readme(customer: _Customer, notes: _Notes) -> str:
    said = [
        f"The data of {customer.customer}, held by {customer.partner}.",
        "",
        "Every file opens without the platform. A .jsonl file holds one record per line, in JSON.",
        "",
        "work-items.jsonl     each piece of work: its fields, state, dates and decisions (who, when)",
        "messages.jsonl       the messages, calls and mails received, and the texts sent by a phone",
        "actions.jsonl        what was sent or done in your name, and who approved it",
        "conversations.jsonl  what was said to the assistant of the app and what it answered; a discussion",
        "                     that read restricted knowledge of the partner has its date only",
        "documents/           the documents produced and the files handed in, every version",
        "knowledge/           the documents and facts kept for you",
        "settings.json        your settings, without passwords and keys",
        "people.csv           who was given access to your app, and since when",
        "",
        "What is not here:",
        f"- how {customer.partner} does the work: instructions, agents, workflows, the trace of each run",
        "  and what it costs. They are the partner's;",
        "- passwords, keys, sign-in codes and the settings of the connections to other services;",
        "- the audit journal of the platform. Each entry is sealed to the one before it, so it is not",
        "  rewritten: it keeps who did what and when, addresses included, also after an erasure;",
        "- what the memory service and the services connected to the app keep on their own side.",
    ]
    for title, found in (
        (
            "These pieces of work used restricted knowledge of the partner: their content stays, their "
            "dates, decisions, the messages received and the files handed in are here",
            sorted(customer.marked.values()),
        ),
        ("These knowledge bases are restricted and are not copied", notes.restricted_bases),
        ("These files could not be read and are missing", notes.unreadable),
        ("These settings are left out, as they hold or may hold a secret", notes.settings_left_out),
    ):
        if found:
            said += ["", f"{title}:", *(f"- {entry}" for entry in found)]
    return "\n".join(said) + "\n"
