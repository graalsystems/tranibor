# SPDX-License-Identifier: Apache-2.0
"""Who may see a named memory, which runs reach it, and which adapter serves it (S40-11, ADR 0075).

Row-level security keeps a memory inside its organisation; inside it:

- a **global** memory is curated by an organisation administrator (`agent:manage`). Its `reach` says
  who sees it and whose runs read it: `org` (every member, every project) or `projects` (members of a
  listed project, runs of a listed project). Administrators see all of them.
- a **project** memory belongs to one project: its members see it, its runs read it, its owners
  (`project:write`) create and archive it.

What a caller may not see does not exist for it (404 on a route, "unknown memory" at publication).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.memory import InvalidCursorError
from tranibor_core.domain import Memory
from tranibor_core.memory_bindings import RESERVED_SLUGS
from tranibor_core.memory_scope import memory_key
from tranibor_core.secrets import SecretNotFound

from ..db.models import Connector, MemoryStore, Organization, OrgConnector, Project
from ..db.org_aliases import organisation_by_slug_or_alias
from ..errors import unprocessable, upstream
from ..keyset import position_page
from ..logging import get_logger
from ..rbac import Permission, Principal
from ..schemas import PageMeta
from ..schemas.agents import AgentSpec
from ..secret_store import SecretStoreUnavailable, resolved_configuration
from .confidential import hidden_slugs

logger = get_logger("tranibor.memory")

if TYPE_CHECKING:  # `deps` imports the services
    from ..deps import Page


def can_manage(principal: Principal, org: str) -> bool:
    return principal.can(Permission.AGENT_MANAGE, org)


def visible_to(principal: Principal, org: str, store: Any) -> bool:
    """Whether a human (or a token acting for one) may see this memory."""
    if store.scope == "project" and set(store.projects or []) & hidden_slugs(principal, org):
        return False  # a confidential project's own: the administrator's shortcut does not open it (ADR 0372)
    if can_manage(principal, org):
        return True
    if store.scope == "project":
        return any(principal.can(Permission.PROJECT_READ, org, project) for project in store.projects or [])
    if store.reach == "org":
        # Every member of the organisation, including one who holds only a project role: their
        # project's runs read it.
        return org in principal.org_roles or any(key.startswith(f"{org}/") for key in principal.project_roles)
    return any(principal.can(Permission.PROJECT_READ, org, project) for project in store.projects or [])


def reaches_project(store: Any, project_slug: str) -> bool:
    """Whether a run of this project may read this memory (and the memory is usable at all)."""
    if store.status != "active":
        return False
    if store.scope == "project":
        return project_slug in (store.projects or [])
    if store.reach == "org":
        return True
    return project_slug in (store.projects or [])


def adapter_config(
    row: Any | None, *, org: str, tenant: str | None = None, project: Any | None = None
) -> tuple[str, dict[str, Any]]:
    """The adapter type and its config from a `memory` connector row; the deployment's memory by default
    (`default_memory_type`: Ecphoria at `TRANIBOR_MEMORY_URL`, the lexical memory without one).

    A `tenant` is read from the organisation's connector only. For a project, its own tenant and its id go
    in keys of their own, which no connector sets."""
    from tranibor_adapters.registry import default_memory_type

    type_name = row.type if row is not None else default_memory_type()
    config = dict(row.config or {}) if row is not None else {}
    if project is not None:
        config.pop("tenant", None)
    elif tenant and not config.get("tenant"):
        config["tenant"] = tenant
    return type_name, {**config, **project_keys(project), "org": org}


<<<<<<< HEAD
def _has_reference(row: Any | None) -> bool:
    return row is not None and bool(row.secret_refs or getattr(row, "secret_ref", None))


async def _build(
    session: AsyncSession, org_id: str | None, row: Any | None, type_name: str, config: dict[str, Any]
) -> Any:
    """The adapter, with the connector's own secret resolved as a run's `load_project` does.

    An unreadable secret is a 502 naming the reference, never an adapter holding the deployment's
    credential or none. A connector with no reference reads nothing from the secret store."""
=======
def project_keys(project: Any | None) -> dict[str, str | None]:
    """What a memory adapter is told of the project it serves; `None` for a memory of no project."""
    return {
        "project_tenant": project.own_memory_tenant if project is not None else None,
        "project_id": str(project.id) if project is not None else None,
    }


async def project_adapter(session: AsyncSession, project: Any, org: str) -> Any:
    """The memory adapter of a project: its `memory` connector, as the project configured it."""
>>>>>>> main
    from tranibor_adapters import build

    if org_id is not None and row is not None:
        try:
            resolved = await resolved_configuration(
                session,
                org_id,
                "memory",
                type_name,
                config,
                row.secret_refs,
                getattr(row, "secret_ref", None),
            )
        except (SecretNotFound, SecretStoreUnavailable) as error:
            raise upstream("memory", str(error)) from error
        # What the platform sets (tenant, org) wins over anything stored.
        config = {**resolved, "tenant": config["tenant"], "org": config["org"]}
    return build("memory", type_name, config)


async def project_adapter(session: AsyncSession, project_id: str, project_slug: str, org: str) -> Any:
    """The memory adapter of a project: its `memory` connector, as the project configured it."""
    row = (
        await session.execute(
            select(Connector).where(Connector.project_id == project.id, Connector.kind == "memory")
        )
    ).scalar_one_or_none()
<<<<<<< HEAD
    type_name, config = adapter_config(row, tenant=project_slug, org=org)
    org_id = None
    if _has_reference(row):  # the id comes from the project's own row, never from the request
        org_id = (await session.execute(select(Project.org_id).where(Project.id == project_id))).scalar_one()
    return await _build(session, org_id, row, type_name, config)
=======
    type_name, config = adapter_config(row, org=org, project=project)
    return build("memory", type_name, config)
>>>>>>> main


async def warn_of_shared_tenants(session: AsyncSession) -> None:
    """One `memory.tenant_shared` warning per tenant two projects have (S112-03): on an instance that had
    two projects of one slug before, they read and write one memory. Nothing separates them: nobody can
    tell whose memory is whose."""
    shared = select(Project.memory_tenant).group_by(Project.memory_tenant).having(func.count(Project.id) > 1)
    rows = await session.execute(
        select(Project.memory_tenant, Project.id)
        .where(Project.memory_tenant.in_(shared))
        .order_by(Project.memory_tenant, Project.id)
    )
    tenants: dict[str, list[str]] = {}
    for tenant, project_id in rows:
        if tenant is not None:
            tenants.setdefault(tenant, []).append(str(project_id))
    for projects in tenants.values():
        logger.warning("memory.tenant_shared", projects=projects)


async def global_adapter(session: AsyncSession, organisation: Organization) -> Any:
    """The adapter of the organisation's global memories: its `memory` connector when it declared one,
    else the deployment default (what a project without a memory connector gets)."""
    row = (
        (
            await session.execute(
                select(OrgConnector)
                .where(OrgConnector.org_id == organisation.id, OrgConnector.kind == "memory")
                .order_by(OrgConnector.name)
            )
        )
        .scalars()
        .first()
    )
    type_name, config = adapter_config(row, tenant=f"org:{memory_key(organisation)}", org=organisation.slug)
    return await _build(session, organisation.id, row, type_name, config)


async def stores_of(session: AsyncSession, organisation: Organization) -> list[MemoryStore]:
    return list(
        (
            await session.execute(
                select(MemoryStore).where(MemoryStore.org_id == organisation.id).order_by(MemoryStore.slug)
            )
        ).scalars()
    )


async def check_bindings_at_publish(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    spec: AgentSpec,
    *,
    project_slug: str | None = None,
) -> None:
    """Refuse (422) a version that binds a global memory the publisher does not see, or — for a project
    agent — a named project memory its project does not have. One message per problem; an invisible
    memory is "unknown", never "forbidden", so its existence is not revealed.

    The project references of any other agent are relative: checked when a run resolves them.
    """
    if not spec.memories:
        return
    stores = await stores_of(session, organisation)
    project = None
    if project_slug is not None:
        project = next(iter(await _projects(session, organisation, project_slug)), None)
    errors: list[dict[str, Any]] = []
    for index, binding in enumerate(spec.memories):
        loc = ["memories", index]
        if binding.scope == "global":
            found = next((s for s in stores if s.scope == "global" and s.slug == binding.slug), None)
            if found is None or not visible_to(principal, organisation.slug, found):
                errors.append({"loc": loc, "msg": f"unknown memory `{binding.slug}`"})
            elif found.status != "active":
                errors.append({"loc": loc, "msg": f"memory `{binding.slug}` is archived"})
        elif project_slug is not None and binding.slug not in RESERVED_SLUGS:
            found = next(
                (
                    s
                    for s in stores
                    if s.scope == "project"
                    and project is not None
                    and s.owner_key == project.id
                    and s.slug == binding.slug
                ),
                None,
            )
            if found is None or found.status != "active":
                errors.append(
                    {"loc": loc, "msg": f"unknown memory `{binding.slug}` in project {project_slug}"}
                )
    if errors:
        raise unprocessable("the version binds memories that do not exist", errors)


async def _projects(session: AsyncSession, organisation: Organization, slug: str) -> list[Any]:
    return list(
        (
            await session.execute(
                select(Project).where(Project.org_id == organisation.id, Project.slug == slug)
            )
        ).scalars()
    )


async def project_namespace(
    session: AsyncSession, project: Any, memory: str | None, agent: str | None
) -> str:
    """The namespace a review of a project's memory reads (`?memory=`, `?agent=`).

    Absent or `shared`: the project's shared memory (as before S40-11). `own`: the memory of the agent
    named by `agent`. Anything else: a named memory of this project (404 when it has none of that name).
    """
    from tranibor_core.memory_scope import project_store_namespace

    from ..errors import not_found

    if memory is None or memory == "shared":
        return str(project.slug)
    if memory == "own":
        if not agent:
            raise unprocessable("`memory=own` needs `agent=<slug>`: whose own memory?")
        return f"{project.slug}#agent:{agent}"
    store = (
        await session.execute(
            select(MemoryStore).where(
                MemoryStore.org_id == project.org_id,
                MemoryStore.owner_key == str(project.id),
                MemoryStore.slug == memory,
            )
        )
    ).scalar_one_or_none()
    if store is None:
        raise not_found("Memory", f"{project.slug}/{memory}")
    return project_store_namespace(str(project.slug), memory)


def run_memories(run: Any, project_slug: str) -> list[dict[str, str]]:
    """The memories a run reads, as its `StageInput` resolved them: `label`, `scope`, `namespace`.

    A run prepared before S40-11 has no `memories`: its legacy `memory_scope` says which one.
    """
    from tranibor_core import memory_namespace

    stage_input = run.stage_input or {}
    if stage_input.get("memories"):
        return [
            {"label": str(m["label"]), "scope": str(m["scope"]), "namespace": str(m["namespace"])}
            for m in stage_input["memories"]
        ]
    scope = str(stage_input.get("memory_scope") or "project")
    namespace = memory_namespace(project_slug, scope, run.agent_slug)
    if namespace is None:
        return []
    return [
        {
            "label": f"project:{'own' if scope == 'agent' else 'shared'}",
            "scope": "project",
            "namespace": namespace,
        }
    ]


async def search_run_memories(
    session: AsyncSession,
    run: Any,
    project: Any,
    org_slug: str,
    query: str,
    k: int,
    only: str | None,
    timeout_s: float,
) -> list[dict[str, Any]]:
    """Search the memories a run reads, and only those (S40-11): nothing outside `StageInput.memories`.

    Each memory is searched under the read timeout and a failing one contributes nothing; results are
    deduplicated by subject (the earlier memory wins) then interleaved by precedence, at most `k`.
    """
    from ..errors import not_found

    readable = run_memories(run, project.slug)
    if only is not None:
        readable = [m for m in readable if m["label"] == only]
        if not readable:
            raise not_found("Memory of the run", only)
    organisation = await organisation_by_slug_or_alias(session, org_slug)

    async def build_for(memory: dict[str, str]) -> Any | None:
        try:
            if memory["scope"] == "global":
                if organisation is None:
<<<<<<< HEAD
                    return None
                return await global_adapter(session, organisation)
            return await project_adapter(session, project.id, project.slug, org_slug)
        except Exception:  # a memory that cannot be built contributes nothing (ADR 0007)
            return None

    async def one(memory: dict[str, str], adapter: Any | None) -> list[Any]:
        if adapter is None:
            return []
        try:
=======
                    return []
                adapter = await global_adapter(session, organisation)
            else:
                adapter = await project_adapter(session, project, org_slug)
>>>>>>> main
            return list(await asyncio.wait_for(adapter.search(memory["namespace"], query, k), timeout_s))
        except Exception:  # a memory that fails or is slow contributes nothing (ADR 0007)
            return []

    # Built one after the other: a build queries, and a session is not shared between tasks.
    adapters = [await build_for(memory) for memory in readable]
    results = await asyncio.gather(
        *(one(memory, adapter) for memory, adapter in zip(readable, adapters, strict=True))
    )
    return _interleave(readable, list(results), k)


def _interleave(readable: list[dict[str, str]], results: list[list[Any]], k: int) -> list[dict[str, Any]]:
    """Deduplicate by subject (the earlier memory wins), then interleave by precedence, at most `k`."""
    seen: set[str] = set()
    queues: list[list[dict[str, Any]]] = []
    for memory, found in zip(readable, results, strict=True):
        queue: list[dict[str, Any]] = []
        for item in found:
            if item.subject in seen:
                continue
            seen.add(item.subject)
            queue.append(
                {
                    "memory": memory["label"],
                    "kind": str(item.kind),
                    "subject": item.subject,
                    "content": item.content,
                    "score": item.score,
                }
            )
        queues.append(queue)
    hits: list[dict[str, Any]] = []
    position = 0
    while len(hits) < k and any(position < len(queue) for queue in queues):
        for queue in queues:
            if position < len(queue) and len(hits) < k:
                hits.append(queue[position])
        position += 1
    return hits


#: What a 422 says of a cursor the backend did not write.
INVALID_CURSOR = "invalid cursor: pass back the meta.next_cursor of the previous page"


async def pending_page(adapter: Any, namespace: str, page: Page) -> tuple[list[Memory], PageMeta]:
    """One page of a memory's review queue, oldest first (ADR 0206).

    A backend that pages its queue (`pending_page`: the lexical memory in SQL, Ecphoria by its own
    cursor) is asked for one page, its cursor passed on as it wrote it; one that cannot (a fake, an
    adapter without a review queue) gives its whole list, cut by position."""
    reader = getattr(adapter, "pending_page", None)
    if reader is not None:
        try:
            got = await reader(namespace, limit=page.limit, cursor=page.cursor)
        except InvalidCursorError as error:
            raise unprocessable(
                "invalid cursor: pass back the meta.next_cursor of the previous page"
            ) from error
        return list(got.items), PageMeta(next_cursor=got.next_cursor, has_more=got.next_cursor is not None)
    if hasattr(adapter, "list_pending"):
        rows = list(await adapter.list_pending(namespace))
    else:
        rows = list(getattr(adapter, "pending", {}).get(namespace, []))
    return position_page(rows, page)
