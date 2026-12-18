# SPDX-License-Identifier: Apache-2.0
"""A task's output keeps one address (S103-01, ADR 0335): each run that ends in success writes its version
to its subscription's head.

A run of a task is a work item of its own in the subscriber's personal space (ADR 0137), whose outputs are
its artifacts. A run its subscription started, or that its subscriber started from the task's page, names
that subscription (`documents.task.subscription_id`, `assistant_tasks.start_run`); for such a run, once its
work item ended in a terminal state whose outcome is `success`, `write_pending` copies the latest version of
each output the task delivers to the head the subscription has for it
(`person_artifacts.write_task_revision`): the outputs `deliver_outputs` names, else the task's report. The
head is the subscriber's, kept, and nothing publishes it (ADR 0295 §9): its readers keep the version its
owner published.

**Once per run** (ADR 0008): what was done for each output is kept in the work item, `documents.task_head`
(`<name>` -> `{artifact, version, made}`, or `{skipped: <why>}`), in the transaction that writes the
revision. A second pass, a second replica or a replay writes nothing twice. The runs found in one pass are
written in the order they ended, so that the head's latest revision is the latest run's.

**What writes nothing**, said in that ledger: a run that did not end in success (`skipped: <outcome>`); a
subscription that is gone (`subscription_removed`); a task that runs under a delegation which does not hold
now (`delegation_not_holding`, ADR 0137 points 3-4); an output a person's artifact does not take (the codes
of `ArtifactRefusedError`); a source altered behind the platform (`altered`). A run that names no
subscription (a discussion's, a make's, one started before this) is not looked at. An object store that does
not answer leaves the output for the next pass.

**Its owner is told** (S103-02, point 4): a new version of a head others read queues one personal notice of
kind `artifact_version_ready` for its owner, once per version; nothing publishes it.

Runs at the platform scope, from `task_delivery.deliver_pending`, the delivery pass of the task loop.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Final

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStore, ObjectStoreError

from ..db.models import (
    ArtifactRecord,
    AssistantInstallation,
    Delegation,
    Project,
    TaskSubscription,
    WorkItem,
)
from ..errors import ApiError
from . import assistant_delegations, assistants, make_jobs, person_artifacts, personal_notices
from .personal_spaces import PERSONAL

log = structlog.get_logger("tranibor.task_outputs")

#: Where a run's work item keeps what it wrote to its subscription's head.
LEDGER: Final = "task_head"
#: How many of the newest artifacts of personal spaces a pass looks at, as the delivery's.
BATCH: Final = 500
REPORT_NAMES: Final = ("report", "report.md")
SUCCESS: Final = "success"
SUBSCRIPTION_REMOVED: Final = "subscription_removed"
DELEGATION_NOT_HOLDING: Final = "delegation_not_holding"
ALTERED: Final = "altered"


def _task_of(item: WorkItem) -> dict[str, Any] | None:
    task = (item.documents or {}).get("task")
    return task if isinstance(task, dict) and task.get("subscription_id") else None


def kept_on_the_head(task: dict[str, Any], name: str) -> bool:
    """Whether the task writes this output to its subscription's head (ADR 0335 point 1): one its
    `deliver_outputs` names, else its report. A make's outputs are its discussion's (ADR 0309)."""
    if task.get("task") == make_jobs.TASK:
        return False
    named = task.get("deliver_outputs")
    if isinstance(named, list) and named:
        return name in named
    return name in REPORT_NAMES


def _latest(rows: Iterable[ArtifactRecord]) -> list[ArtifactRecord]:
    """The latest version of each output, by name."""
    found: dict[str, ArtifactRecord] = {}
    for row in rows:
        if row.name not in found or row.version > found[row.name].version:
            found[row.name] = row
    return [found[name] for name in sorted(found)]


async def _does_not_hold(session: AsyncSession, task: dict[str, Any], item: WorkItem) -> str | None:
    """Why the run's subscription writes no more (ADR 0335 point 5), or `None`: it is gone, or no longer the
    space's owner's, or its task runs under a delegation that does not hold now."""
    sub = await session.get(TaskSubscription, str(task["subscription_id"]))
    project = await session.get(Project, item.project_id)
    if sub is None or project is None or project.owner_user_id != sub.user_id:
        return SUBSCRIPTION_REMOVED
    row = await session.get(AssistantInstallation, sub.installation_id)
    document = await assistants.manifest(session, row) if row is not None else None
    from .assistant_tasks import task_declaration  # which imports the delivery's loop

    declared = task_declaration(document, sub.task) if document is not None else None
    if declared is not None and declared.get("delegation") == "read_only":
        delegation = await session.get(Delegation, sub.delegation_id) if sub.delegation_id else None
        if delegation is None or await assistant_delegations.check(session, delegation) is not None:
            return DELEGATION_NOT_HOLDING
    return None


def _title(task: dict[str, Any], name: str) -> str:
    """What the head is called when it is created: the task's name, and the output's when it is not the
    report. Identifiers of the plugin's manifest, never a content."""
    named = str(task.get("task") or name)
    return named if name in REPORT_NAMES else f"{named}: {name}"


async def write_pending(session: AsyncSession, store: ObjectStore | None = None) -> int:
    """Writes the outputs of the task runs that ended since the last pass to their subscriptions' heads; how
    many revisions it made. At the platform scope; the caller commits."""
    from .task_delivery import ended_as  # which calls this pass

    rows = (
        await session.execute(
            select(ArtifactRecord, WorkItem)
            .join(WorkItem, WorkItem.id == ArtifactRecord.work_item_id)
            .join(Project, Project.id == WorkItem.project_id)
            .where(Project.kind == PERSONAL, WorkItem.closed_at.is_not(None))
            .order_by(ArtifactRecord.created_at.desc())
            .limit(BATCH)
        )
    ).all()
    pending: dict[str, tuple[WorkItem, list[ArtifactRecord]]] = {}
    for artifact, item in rows:
        task = _task_of(item)
        if task is None or not kept_on_the_head(task, artifact.name):
            continue
        if artifact.name in ((item.documents or {}).get(LEDGER) or {}):
            continue
        pending.setdefault(item.id, (item, []))[1].append(artifact)
    if not pending:
        return 0
    if store is None:
        from ..object_store import object_store

        store = object_store()
    made = 0
    for item, artifacts in sorted(pending.values(), key=lambda each: (each[0].closed_at, each[0].id)):
        made += await _write_run(session, store, item, _latest(artifacts), await ended_as(session, item))
    await session.flush()
    return made


async def _write_run(
    session: AsyncSession,
    store: ObjectStore,
    item: WorkItem,
    artifacts: list[ArtifactRecord],
    ended: str | None,
) -> int:
    """Writes one run's outputs, or says in its ledger why it writes none; how many revisions it made."""
    task = _task_of(item)
    project = await session.get(Project, item.project_id)
    if task is None or ended is None or project is None or project.owner_user_id is None:
        return 0
    ledger: dict[str, Any] = dict((item.documents or {}).get(LEDGER) or {})
    why = ended if ended != SUCCESS else await _does_not_hold(session, task, item)
    source = person_artifacts.TaskSource(str(task["subscription_id"]), str(task.get("installation_id")))
    made = 0
    for artifact in artifacts:
        if why is not None:
            ledger[artifact.name] = {"skipped": why}
            continue
        try:
            written = await person_artifacts.write_task_revision(
                session,
                store,
                artifact,
                owner_user_id=project.owner_user_id,
                task=source,
                title=_title(task, artifact.name),
                restricted=bool(item.restricted_knowledge),
            )
        except person_artifacts.ArtifactRefusedError as refused:
            ledger[artifact.name] = {"skipped": refused.code}
            continue
        except (ApiError, ObjectStoreError) as error:
            if isinstance(error, ApiError) and error.status_code < 500:  # no longer hashes to its digest
                ledger[artifact.name] = {"skipped": ALTERED}
                continue
            # The object store did not answer: the output is tried again at the next pass.
            log.warning("task_outputs.store_failed", work_item=item.id, error=str(error)[:200])
            continue
        ledger[artifact.name] = {
            "artifact": written.head.id,
            "version": written.revision.version,
            "made": written.made,
        }
        made += int(written.made)
        await _tell_the_owner(session, written, project.owner_user_id)
    item.documents = {**(item.documents or {}), LEDGER: ledger}
    return made


async def _tell_the_owner(
    session: AsyncSession, written: person_artifacts.TaskWritten, owner_user_id: str
) -> None:
    """A new version of a head others read: its owner is told once that it waits for them (S103-02, ADR 0335
    point 4), in the transaction that wrote it. Nothing for a head nobody reads, for a content that did not
    change, nor for the version already published."""
    head, version = written.head, written.revision.version
    published = head.published_version
    if not written.made or not written.shared or published is None or published >= version:
        return
    from ..tenant_host import org_base_url_of_id

    base = (await org_base_url_of_id(session, head.org_id)).rstrip("/")
    await personal_notices.queue(
        session,
        org_id=head.org_id,
        user_id=owner_user_id,
        kind=personal_notices.ARTIFACT_VERSION_READY,
        reference=f"{head.id}@{version}",
        payload=personal_notices.version_ready_of(
            artifact_id=head.id,
            url=f"{base}/artifacts/{head.id}",
            name=head.title or head.name,
            version=version,
            published=published,
        ),
    )
