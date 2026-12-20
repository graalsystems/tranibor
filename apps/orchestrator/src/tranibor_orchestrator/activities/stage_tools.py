# SPDX-License-Identifier: Apache-2.0
"""What a stage announces to the agent: MCP servers, skills, knowledge bases and production sources.

Helpers of `stage`, which re-exports them; none of them is a Temporal activity.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import select
from tranibor_api.db.models import MemoryStore, RunEvent, Skill, SkillVersion
from tranibor_contracts import (
    KnowledgeRef,
    McpServerRef,
    SkillRef,
    StageMemory,
)
from tranibor_core.memory_bindings import SHARED, Binding, legacy_scope
from tranibor_core.run_journal import MEMORY_SKIPPED, PROFILE_CAPPED, PROFILE_UNBOUND

logger = structlog.get_logger("choregos.stage")


def _mcp_servers(
    settings: Any, memories: Sequence[StageMemory] = (), memory_adapter: Any = None
) -> dict[str, McpServerRef]:
    """The MCP servers announced to the agent: the ones that exist, and only those.

    Both were hard-coded, and both were wrong on the dev tenant of 2026-09-27: the tools sidecar
    only exists under the `tekton` executor, and the memory URL was built with
    `gateway_url.replace("4000", "8432")`, a port replacement that only holds if the gateway and
    the memory share a host. There, the gateway is `http://litellm:4000`: the memory became
    `http://litellm:8432`, measured without an answer in eight seconds, when
    `http://ecphoria:8432/mcp` answers in nine milliseconds.

    The memory server is the PROJECT's shared memory, and only when the run binds it (read or write): a run
    whose bindings are anything else (its own memory, none, several, a global one) does not get it, it would
    read and write past its bindings (S32-02, S40-11). It carries the credential, the tenant and the tool
    list of the binding (`EcphoriaMemory.mcp_server`): the runner serves it on its loopback and forces
    them, the agent never holds the key nor names the tenant (2026-11-18, ADR 0146 §7). Before, it was
    announced bare, and Ecphoria answered every call 401.
    """
    servers: dict[str, McpServerRef] = {}
    if url := settings.tools_sidecar_url:
        servers["choregos"] = McpServerRef(url=url)
    shared = next((m for m in memories if m.scope == "project" and m.slug == SHARED), None)
    served_by = getattr(memory_adapter, "mcp_server", None)
    if settings.memory_url and shared is not None and served_by is not None:
        servers["memory"] = served_by(shared.namespace, writes=shared.mode == "write")
    return servers


async def _gateway_catalogue(bundle: Any) -> list[Any]:
    """The models the project's gateway declares, so that the resolver sees behind an alias.

    Without them `provider_model` stayed empty, and the runner's `claude-code` refused every run on
    `platform/*`: it only takes a model it can see is a Claude (S28-02, 2026-10-12). A gateway that
    cannot list its models degrades to the old behaviour — no catalogue, no check — rather than
    stopping the stage.
    """
    try:
        return list(await bundle.adapters.gateway.list_models())
    except Exception as error:  # the catalogue sharpens the resolution, it is not a precondition
        logger.warning("gateway catalogue unavailable", error=str(error)[:300])
        return []


async def _agent_skills(session: Any, bundle: Any, agent: Any) -> list[SkillRef]:
    """The skills the agent's version carries: their version (given, else the latest) and their
    fingerprint, which the runner will verify. A skill absent from the library stops the run."""
    if agent is None or not agent.spec.skills:
        return []
    from temporalio.exceptions import ApplicationError

    refs: list[SkillRef] = []
    for requested in agent.spec.skills:
        query = (
            select(SkillVersion)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(Skill.org_id == bundle.project.org_id, Skill.slug == requested.slug)
        )
        if requested.version is not None:
            query = query.where(SkillVersion.version == requested.version)
        else:
            # Unpinned: the latest APPROVED version — never one waiting for its second reviewer
            # (S32-06, ADR 0050). An activity, not workflow code: no replay concern.
            query = query.where(SkillVersion.review_status == "approved")
        row = (
            await session.execute(query.order_by(SkillVersion.version.desc()).limit(1))
        ).scalar_one_or_none()
        if row is not None and row.review_status != "approved":
            raise ApplicationError(
                f"the agent `{agent.agent.slug}` pins the skill `{requested.slug}` v{row.version}, "
                "which is high risk and waits for a second reviewer",
                type="SkillPendingReview",
                non_retryable=True,
            )
        if row is None and requested.version is None and await _skill_exists(session, bundle, requested.slug):
            raise ApplicationError(
                f"the agent `{agent.agent.slug}` carries the skill `{requested.slug}`, "
                "which has no approved version yet",
                type="SkillPendingReview",
                non_retryable=True,
            )
        if row is None:
            raise ApplicationError(
                f"the agent `{agent.agent.slug}` carries the skill `{requested.slug}`, "
                "which is not in the library",
                type="SkillMissing",
                non_retryable=True,
            )
        refs.append(SkillRef(slug=requested.slug, version=row.version, digest=row.digest))
    return refs


async def _skill_exists(session: Any, bundle: Any, slug: str) -> bool:

    trouvee = await session.execute(
        select(Skill.id).where(Skill.org_id == bundle.project.org_id, Skill.slug == slug)
    )
    return trouvee.first() is not None


async def _knowledge_of_agent(session: Any, bundle: Any, agent: Any, item: Any) -> list[KnowledgeRef]:
    """The knowledge bases the agent version reads (ADR 0051), pinned for this run. A base that does
    not exist, is not served to this project, or is restricted and not readable by the person who
    started the work item (ADR 0097), stops the run: it would answer without its reference."""
    if agent is None or not agent.spec.knowledge:
        return []
    from temporalio.exceptions import ApplicationError
    from tranibor_api.knowledge.on_behalf import OnBehalf
    from tranibor_api.knowledge.serving import KnowledgeRefusedError, pin
    from tranibor_core.restricted import mark

    on_behalf = OnBehalf.for_item(session, bundle.project.org_id, item)
    try:
        refs = await pin(
            session,
            bundle.project.org_id,
            bundle.project.slug,
            [ref.slug for ref in agent.spec.knowledge],
            on_behalf,
        )
    except KnowledgeRefusedError as refusal:
        raise ApplicationError(
            f"the agent `{agent.agent.slug}` reads a knowledge base it cannot be served: {refusal}",
            type="KnowledgeRefused",
            non_retryable=True,
        ) from refusal
    # What this run writes lands under the work item: it is now read only by the bases' readers (ADR 0114).
    mark(item, on_behalf.restricted_served)
    return refs


#: What the name of an agent's MCP server must contain to count as a production indicator source (the
#: same cue as the `devops` agent: Loki, Prometheus, Grafana...).
_OBSERVABILITY_MCP_NAMES = ("grafana", "prometheus", "loki", "datadog", "sentry", "newrelic", "honeycomb")


def production_indicator_sources(config: Any, agent: Any = None) -> list[str]:
    """The production indicator sources THIS run can read, by name (S22-48).

    The production verifier demanded before/after figures for errors and latency, and a project with
    no source of them (the dev tenant: demo CD, no metrics) was refused every time, with smoke_ok
    measured true. Its instructions now say what to demand from what the project can measure; the
    platform tells it, the agent does not guess.

    Two sources, the ones a run actually reaches: the deployment catalogue's tools the project may
    call, that the version names when it closes its catalogue (ADR 0127), and that the deployment
    files under `observability`; the agent version's MCP servers named after an observability tool.
    Empty = none.
    """
    from tranibor_api.catalogue import expand_names, project_tools

    # A version that names its catalogue tools (`tools.catalogue`, ADR 0127) reads only those; one that
    # does not keeps what the project opens.
    named = getattr(getattr(getattr(agent, "spec", None), "tools", None), "catalogue", None)
    closed = expand_names(list(named))[0] if named is not None else None
    sources = {
        tool.name
        for tool in project_tools(list(config.tools or []), list(config.groups or []))
        if "observability" in tool.categories and (closed is None or tool.name in closed)
    }
    servers = getattr(getattr(agent, "spec", None), "mcp_servers", None) or []
    sources |= {
        s.connector
        for s in servers
        if s.connector and any(m in s.connector.lower() for m in _OBSERVABILITY_MCP_NAMES)
    }
    return sorted(sources)


#: Why every binding of a run is skipped when the project's policy turns memory off (S51-01).
MEMORY_DISABLED = "the project's policy disables memory (memory.enabled: false)"


@dataclass(slots=True)
class ResolvedMemories:
    """The memories a run reads and writes, resolved for its project (S40-11, ADR 0075)."""

    memories: list[StageMemory]
    #: Bindings that did not resolve: `{memory, reason}`; the run starts without them (ADR 0007).
    skipped: list[dict[str, str]]

    @property
    def legacy_scope(self) -> str | None:
        return legacy_scope([Binding(m.scope, m.slug, m.mode) for m in self.memories])


async def _memory_bindings(session: Any, bundle: Any, agent: Any) -> ResolvedMemories:
    """Turn the agent version's effective bindings into the memories THIS run reads and writes.

    A global memory must exist, be active and reach the run's project; a named project memory must
    exist and be active in the run's project; `shared` and `own` always resolve (`own` needs an agent).
    What does not resolve is skipped with its reason, never fatal: memory never blocks a stage
    (ADR 0007). A playbook run, with no agent, is `[project:shared write]`, as before.
    """
    from sqlalchemy import select
    from tranibor_api.services.memory_access import reaches_project
    from tranibor_core.memory_bindings import OWN, SHARED, effective_bindings, namespace_of_binding

    spec = getattr(agent, "spec", None)
    bindings = (
        effective_bindings(None, "project")
        if spec is None
        else [Binding(b.scope, b.slug, b.mode) for b in spec.effective_memories()]
    )
    if not bundle.engine.memory_enabled():
        # The project's policy is authoritative (S51-01): a run of a project whose policy says
        # `memory.enabled: false` binds nothing, whatever its agent asks for, so it gets neither a
        # memory to write nor the memory server. Each binding is journaled as skipped, never fatal.
        return ResolvedMemories([], [{"memory": b.label, "reason": MEMORY_DISABLED} for b in bindings])
    agent_slug = agent.agent.slug if agent is not None else None
    stores = {
        (store.scope, store.owner_key, store.slug): store
        for store in (
            await session.execute(select(MemoryStore).where(MemoryStore.org_id == bundle.project.org_id))
        ).scalars()
    }
    resolved: list[StageMemory] = []
    skipped: list[dict[str, str]] = []
    for binding in bindings:
        reason: str | None = None
        if binding.scope == "global":
            store = stores.get(("global", "org", binding.slug))
            if store is None:
                reason = "the memory does not exist"
            elif store.status != "active":
                reason = "the memory is archived"
            elif not reaches_project(store, bundle.slug):
                reason = f"the memory does not reach project {bundle.slug}"
        elif binding.slug == OWN and not agent_slug:
            reason = "a playbook run has no agent, so no memory of its own"
        elif binding.slug not in (SHARED, OWN):
            store = stores.get(("project", str(bundle.project.id), binding.slug))
            if store is None:
                reason = f"the project has no memory `{binding.slug}`"
            elif store.status != "active":
                reason = "the memory is archived"
        if reason is not None:
            skipped.append({"memory": binding.label, "reason": reason})
            continue
        namespace = namespace_of_binding(
            bundle.org_memory_key or bundle.org_slug, bundle.slug, agent_slug, binding
        )
        if namespace is None:  # unreachable: `own` without an agent is refused above
            continue
        resolved.append(
            StageMemory(
                label=binding.label,
                scope=binding.scope,
                slug=binding.slug,
                mode=binding.mode,
                namespace=namespace,
            )
        )
    return ResolvedMemories(resolved, skipped)


async def _journal_skipped_memories(session: Any, run_id: str, skipped: list[dict[str, str]]) -> None:
    """One `memory.skipped` event per unresolved binding, on the run page; once, even if replayed.

    Written before the run starts, under numbers a run cannot take (S65-28, finding #1608). A run's
    journal keeps one line per number and the first one it receives: the runner numbers its own lines
    from 1, and the run's door refuses a number below 0. Lines numbered from 1 here took the runner's
    first numbers, and its first lines were dropped. They take negative numbers instead, below any
    already there: a batch keeps the order it was skipped in, and the journal, read by number, shows
    them first, which is when they happened.
    """
    if not skipped:
        return
    from sqlalchemy import func
    from tranibor_core import utcnow

    rows = (
        await session.execute(
            select(RunEvent.payload).where(RunEvent.run_id == run_id, RunEvent.type == MEMORY_SKIPPED)
        )
    ).scalars()
    already = {str(payload.get("memory")) for payload in rows}
    fresh: list[dict[str, str]] = []
    for entry in skipped:
        if entry["memory"] not in already:
            already.add(entry["memory"])
            fresh.append(entry)
    if not fresh:
        return
    lowest = (
        await session.execute(
            select(func.min(RunEvent.seq)).where(RunEvent.run_id == run_id, RunEvent.seq < 0)
        )
    ).scalar()
    first = int(lowest or 0) - len(fresh)
    for offset, entry in enumerate(fresh):
        session.add(
            RunEvent(run_id=run_id, seq=first + offset, type=MEMORY_SKIPPED, payload=dict(entry), ts=utcnow())
        )


async def _journal_run_notes(
    session: Any, run_id: str, skipped_memories: Any, project: Any, agent: Any
) -> None:
    """What the platform tells a run's page at its start: the memories it left out, the profile entries
    that opened nothing or were capped."""
    await _journal_skipped_memories(session, run_id, skipped_memories)
    await _journal_profile_lines(session, run_id, project, agent)


async def _journal_profile_lines(session: Any, run_id: str, project: Any, agent: Any) -> None:
    """What the run's profile entries left out, on the run page (ADR 0224 §4): a `profile.unbound` line for
    each entry that opened no tool, a `profile.capped` line for each that the cap cut. Not a failure: the
    run starts. Numbered below 0 as the skipped memories are (see `_journal_skipped_memories`), once per
    profile even when the stage is replayed."""
    spec = getattr(getattr(agent, "spec", None), "model_dump", None)
    stored = spec(mode="json") if spec is not None else None
    from tranibor_api.services.broker import ProfileReport, profile_entries_of_spec, profiles_of_run

    entries = profile_entries_of_spec(stored)
    if not entries:
        return
    note = ProfileReport()
    await profiles_of_run(session, run_id, project, entries, note)
    unbound: list[dict[str, Any]] = [
        {"profile": profile, "reason": why} for profile, why in sorted(note.unbound.items())
    ]
    capped: list[dict[str, Any]] = [
        {"profile": profile, "left_out": left} for profile, left in sorted(note.left_out.items())
    ]
    if not unbound and not capped:
        return
    from sqlalchemy import func
    from tranibor_core import utcnow

    rows = (
        await session.execute(
            select(RunEvent.type, RunEvent.payload).where(
                RunEvent.run_id == run_id, RunEvent.type.in_([PROFILE_UNBOUND, PROFILE_CAPPED])
            )
        )
    ).all()
    already = {(kind, str(payload.get("profile"))) for kind, payload in rows}
    unbound = [p for p in unbound if (PROFILE_UNBOUND, p["profile"]) not in already]
    capped = [p for p in capped if (PROFILE_CAPPED, p["profile"]) not in already]
    if not unbound and not capped:
        return
    lowest = (
        await session.execute(
            select(func.min(RunEvent.seq)).where(RunEvent.run_id == run_id, RunEvent.seq < 0)
        )
    ).scalar()
    seq = int(lowest or 0) - len(unbound) - len(capped)
    for payload in unbound:
        session.add(RunEvent(run_id=run_id, seq=seq, type=PROFILE_UNBOUND, payload=payload, ts=utcnow()))
        seq += 1
    for payload in capped:
        session.add(RunEvent(run_id=run_id, seq=seq, type=PROFILE_CAPPED, payload=payload, ts=utcnow()))
        seq += 1


def agent_of_run(
    agent: Any, trial_spec: dict[str, Any] | None
) -> tuple[str | None, int | None, dict[str, Any] | None]:
    """What a run records of its agent: `(slug, version, draft)`. A trial is no agent's run, so it counts
    in no registry agent's metrics (S32-03), and it keeps its draft instead: the broker serves it the
    draft's own tools, else it reaches none (S91-28)."""
    if trial_spec is not None:
        return None, None, trial_spec
    if agent is None:
        return None, None, None
    return agent.agent.slug, agent.version, None
