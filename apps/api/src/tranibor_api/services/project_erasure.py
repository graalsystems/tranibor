# SPDX-License-Identifier: Apache-2.0
"""Erasing a project for good (ADR 0313): `POST /projects/{id}/erase`.

Archiving stops a project and keeps everything; erasing removes it. Only an archived team project is erased,
by the organisation's administrator, who repeats its slug. The order is the one ADR 0295 sets for anything
that holds bytes: what runs is stopped, the files go (the work items' outputs and every copy people made of
them), then the rows, in one transaction. The spend stays: the project's cost lines become the
organisation's own, so a month's total does not drop. What names the project by its slug without a foreign
key goes too (grants, sealed secrets, budget alerts, reach lists, event rules), as do the connector instances
reserved to it (ADR 0393: workload, sealed values, accounts, operations, policies), and the slug is kept in
`erased_projects` so that no new project inherits what outlives the erasure: the memory service's tenant,
Temporal's closed workflows and what provisioning created outside the database, which the answer lists for
whoever runs the platform.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..audit import record
from ..config import get_settings
from ..db.models import (
    AgentSessionRecord,
    BudgetAlert,
    ConnectedAccount,
    CostLedger,
    ErasedProject,
    EventRule,
    KnowledgeBase,
    KnowledgeGrant,
    LentAccount,
    MemoryStore,
    OrgConnector,
    OrgSecret,
    Project,
    Run,
    WorkItem,
)
from ..db.session import in_platform_scope
from ..errors import conflict, unprocessable
from ..rbac import Principal
from ..schemas import ProjectErasure
from ..secret_store import FakeSecretStore, get_secret_store
from ..temporal import (
    findings_id,
    former_findings_id,
    former_interpreter_id,
    former_provisioning_id,
    get_temporal,
    in_former_format,
    interpreter_id,
    may_use,
    names_under_former_slugs,
    organisation_slug_of,
    provisioning_id,
    session_pod_id,
    stop_memory_ingestion,
    stop_tracker_reconciliation,
)
from .artifact_grants import forget_project
from .connected_accounts import forget_account
from .plugin_servers import remove_connector
from .run_audit import summarise_before_erasure
from .spaces import capabilities
from .task_erasure import erase_work_item_artifacts
from .work_item_dependencies import detach_from_other_projects

log = structlog.get_logger(__name__)

#: What provisioning may have created outside the database, by the step that created it: nothing erases it,
#: the answer names it (ADR 0313 §5).
_LEFT_IN_PLACE = {
    "memory.create_tenant": "the memory service's tenant `{slug}` and its facts",
    "gateway.create_team_and_budget": "the model gateway's team for this project",
    "gitops.write_project_manifests": (
        "the GitOps directory `projects/{slug}/`, its namespaces and its Argo CD application"
    ),
    "github.ensure_labels": "the labels written on the repository",
    "github.ensure_project_board": "the repository's project board",
}


def _secret_prefix(slug: str) -> str:
    return f"project/{slug}/"


async def _count(session: AsyncSession, model: Any, *where: Any) -> int:
    return int((await session.execute(select(func.count()).select_from(model).where(*where))).scalar_one())


async def stop_what_runs(session: AsyncSession, project: Project) -> None:
    """Cancels every workflow of the project Temporal may still run. One that ended or that Temporal no longer
    knows is not an error: the erasure goes on, and nothing it would write has a row left to land on. A
    space's erasure calls it too (`space_erasure`, ADR 0348 §10)."""
    items = (
        await session.execute(
            select(WorkItem.tracker_key, WorkItem.temporal_wf_id).where(
                WorkItem.project_id == project.id, WorkItem.closed_at.is_(None)
            )
        )
    ).all()
    sessions = (
        await session.execute(
            select(AgentSessionRecord.id).where(
                AgentSessionRecord.project_id == project.id, AgentSessionRecord.status == "open"
            )
        )
    ).scalars()
    org = await organisation_slug_of(project)
    #: ours by construction: the names that carry the organisation, and a session's
    ids = [
        *(interpreter_id(org, project.slug, key) for key, _ in items),
        *(session_pod_id(sid) for sid in sessions),
        findings_id(org, project.slug),
        provisioning_id(org, project.slug),
    ]
    ids += [stored for _, stored in items if stored and not in_former_format(stored) and stored not in ids]
    #: names without the organisation, or under a former slug: cancelled only once known to be ours
    former = {former_interpreter_id(project.slug, key) for key, _ in items}
    former |= {stored for _, stored in items if stored and in_former_format(stored)}
    former |= {former_findings_id(project.slug), former_provisioning_id(project.slug)}
    for new in (findings_id(org, project.slug), provisioning_id(org, project.slug)):
        former |= set(await names_under_former_slugs(new, project))
    for workflow_id in sorted(former):
        try:
            if await may_use(workflow_id, project):
                ids.append(workflow_id)
        except Exception as exc:  # Temporal away: nobody can tell whose it is, so it is left alone
            log.warning("project.erase.not_cancelled", workflow=workflow_id, reason=str(exc)[:200])
    temporal = get_temporal()
    for workflow_id in ids:
        try:
            await temporal.cancel(workflow_id)
        except Exception as exc:  # ended, unknown, or Temporal away: nothing of it outlives the rows
            log.info("project.erase.not_cancelled", workflow=workflow_id, reason=str(exc)[:200])
    await stop_tracker_reconciliation(project.slug, project.org_id)
    await stop_memory_ingestion(project.slug, project.org_id)


async def _drop_sealed(session: AsyncSession, org_id: str, prefix: str, within: str = "") -> int:
    """The organisation's sealed values whose name starts with `prefix` and holds `within`."""
    names = set(
        (
            await session.execute(
                select(OrgSecret.name).where(
                    OrgSecret.org_id == org_id, func.substr(OrgSecret.name, 1, len(prefix)) == prefix
                )
            )
        ).scalars()
    )
    store = get_secret_store()
    if isinstance(store, FakeSecretStore):
        names |= {name for org, name in store.values if org == org_id and name.startswith(prefix)}
    dropped = 0
    for name in sorted(names):
        if within in name:
            dropped += int(await store.delete(session, org_id, name))
    return dropped


async def _drop_secrets(session: AsyncSession, project: Project) -> int:
    """The sealed values named `project/<slug>/…` (ADR 0058 left them behind a deleted project)."""
    return await _drop_sealed(session, project.org_id, _secret_prefix(project.slug))


async def _remove_reserved(
    session: AsyncSession, principal: Principal, project: Project
) -> tuple[list[str], list[str]]:
    """The connector instances reserved to the project: each removed whole, or left as it was, still
    reserved to the erased project and so closed. The names removed, and what to say of those left."""
    org_id = project.org_id
    found = await session.execute(
        select(OrgConnector)
        .where(OrgConnector.org_id == org_id, OrgConnector.exclusive_project_id == project.id)
        .order_by(OrgConnector.name)
    )
    removed: list[str] = []
    left: list[str] = []
    for instance in list(found.scalars()):
        name = instance.name
        try:
            async with session.begin_nested():
                accounts = await session.execute(
                    select(ConnectedAccount).where(
                        ConnectedAccount.org_id == org_id, ConnectedAccount.connector == name
                    )
                )
                for account in list(accounts.scalars()):
                    await forget_account(session, org_id, account.user_id, account)
                await _drop_sealed(session, org_id, f"connector/{name}/")
                await _drop_sealed(session, org_id, "user/", f"/member/{name}/")
                await remove_connector(session, instance, principal, get_settings())
        except Exception as exc:  # the store or the runtime away: the erasure goes on and says it
            log.warning("project.erase.connector_left", connector=name, reason=str(exc)[:200])
            left.append(
                f"the connector `{name}` reserved to this project, which could not be removed: it serves no "
                "project; an organisation administrator deletes it"
            )
            continue
        removed.append(name)
    return removed, left


async def _forget_the_slug(session: AsyncSession, principal: Principal, project: Project) -> dict[str, int]:
    """What names the project without a foreign key: the grants it held, its budget alerts, the reach lists
    of the bases and memories it was in, the AI accounts lent to it, the event rules that started its work."""
    org, slug = project.org_id, project.slug
    grants = (
        KnowledgeGrant.org_id == org,
        KnowledgeGrant.subject_type == "project",
        KnowledgeGrant.subject == slug,
    )
    alerts = (BudgetAlert.org_id == org, BudgetAlert.scope == "project", BudgetAlert.subject == slug)
    counts = {
        "knowledge_grants": await _count(session, KnowledgeGrant, *grants),
        "artifact_shares": await forget_project(session, principal, org, slug),
    }
    await session.execute(delete(KnowledgeGrant).where(*grants))
    await session.execute(delete(BudgetAlert).where(*alerts))
    for base in (await session.execute(select(KnowledgeBase).where(KnowledgeBase.org_id == org))).scalars():
        if slug in (base.projects or []):
            base.projects = [p for p in base.projects if p != slug]
        if base.owner_project == slug:
            base.owner_project = None
    for store in (await session.execute(select(MemoryStore).where(MemoryStore.org_id == org))).scalars():
        if slug in (store.projects or []):
            store.projects = [p for p in store.projects if p != slug]
    for account in (await session.execute(select(LentAccount).where(LentAccount.org_id == org))).scalars():
        if project.id in (account.project_ids or []):
            account.project_ids = [p for p in account.project_ids if p != project.id]
    disabled = 0
    for rule in (await session.execute(select(EventRule).where(EventRule.org_id == org))).scalars():
        if (rule.target or {}).get("project") == slug and rule.enabled:
            rule.enabled = False
            disabled += 1
    counts["event_rules_disabled"] = disabled
    return counts


async def erase_project(
    session: AsyncSession, principal: Principal, project: Project, *, confirm: str
) -> ProjectErasure:
    """Erases `project` for good; the caller checked the right and the freshness of the authentication."""
    if not capabilities(project).project_erasure:
        raise unprocessable("a personal space is not erased here: it goes with its person's account")
    if confirm != project.slug:
        raise unprocessable(f"`confirm` must repeat the project's slug, `{project.slug}`")
    if project.status != "archived":
        raise conflict(f"`{project.slug}` is {project.status}: archive it first, then erase it")

    await detach_from_other_projects(session, project)  # what waits for it elsewhere (ADR 0390 §2)
    await stop_what_runs(session, project)
    items = list(
        (await session.execute(select(WorkItem.id).where(WorkItem.project_id == project.id))).scalars()
    )
    runs = await _count(session, Run, Run.project_id == project.id)
    async with in_platform_scope(session):
        # The bytes first, all or nothing (ADR 0295): a file the store keeps fails the call before a row goes.
        files = await erase_work_item_artifacts(session, items, principal, why="project_erased")
        await summarise_before_erasure(session, project.id)
        cost_lines = await _count(session, CostLedger, CostLedger.project_id == project.id)
        await session.execute(
            update(CostLedger)
            .where(CostLedger.project_id == project.id)
            .values(org_id=project.org_id, project_id=None, work_item_id=None, run_id=None)
        )
        slug_refs = await _forget_the_slug(session, principal, project)
        secrets = await _drop_secrets(session, project)
        connectors, connectors_left = await _remove_reserved(session, principal, project)
        steps = {
            str(step.get("name") or step.get("step") or "")
            for step in (project.provision_state or {}).get("steps", [])
            if isinstance(step, dict)
        }
        left = [text.format(slug=project.slug) for step, text in _LEFT_IN_PLACE.items() if step in steps]
        left += connectors_left
        session.add(
            ErasedProject(
                org_id=project.org_id,
                slug=project.slug,
                name=project.name,
                project_id=project.id,
                erased_by=principal.email or principal.user_id,
                erased_at=datetime.now(UTC),
            )
        )
        # Every table that holds a project's rows cascades from it (ADR 0313 §3).
        await session.execute(delete(Project).where(Project.id == project.id))
    erasure = ProjectErasure(
        slug=project.slug,
        work_items=len(items),
        runs=runs,
        artifacts=files,
        cost_lines_kept=cost_lines,
        secrets=secrets,
        knowledge_grants=slug_refs["knowledge_grants"],
        artifact_shares=slug_refs["artifact_shares"],
        event_rules_disabled=slug_refs["event_rules_disabled"],
        connectors=connectors,
        left_in_place=left,
    )
    await record(
        session,
        principal,
        "project.erase",
        org_id=project.org_id,
        target_type="project",
        target_id=project.id,
        **erasure.model_dump(exclude={"left_in_place"}),
    )
    return erasure
