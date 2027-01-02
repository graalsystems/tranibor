# SPDX-License-Identifier: Apache-2.0
"""Network access (ADR 0070): the network of a run, the checks at publication, the decisions journal.

The effective network of a run is agent ∩ project ∩ organisation, plus the host of the project's
repository and the hosts the organisation opened for its runners (ADR 0066), minus the deny lists of
the instance, the organisation and the project. It is computed here, once, by `tranibor_core.network`,
for the egress proxy (`GET /internal/runs/{id}/network`), for the console
(`GET /projects/{id}/network`) and, in the orchestrator, for the run's `Permissions`.

A run on its person's own subscription (`runs.credential`, ADR 0264) also implies its provider's hosts
(`tranibor_core.placement.provider_hosts`, ADR 0264 §9): its vendor CLI reaches its provider itself, through
the CONNECT tunnel, which the egress proxy would otherwise refuse. No other run gets them, and every deny list
wins over them, as the orchestrator's `Permissions` say.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import EventType
from tranibor_contracts.permissions import RuleSyntaxError, read_rule
from tranibor_core import aware, placement, utcnow
from tranibor_core.make import JOB_IMAGE as MAKE_IMAGE
from tranibor_core.make import closed_job
from tranibor_core.network import EffectiveNetwork, effective_network, repo_host, unsatisfied
from tranibor_core.policy_ceiling import PolicyCeiling

from ..config import get_settings
from ..db.models import Agent, AgentVersion, NetworkDecision, Organization, Project, Run
from ..errors import unprocessable
from ..schemas.agents import AgentNetwork, AgentSpec
from ..schemas.network import NetworkDecisionBatch, RunNetwork
from .definitions import ceiling_of, effective_policy
from .egress import org_runner_hosts
from .events import persist_event


def instance_deny() -> list[str]:
    """The hosts this deployment refuses to every run (`TRANIBOR_NETWORK_INSTANCE_DENY`)."""
    return [p.strip() for p in get_settings().network_instance_deny.split(",") if p.strip()]


async def _gateway_deny(session: AsyncSession, org_id: str) -> list[str]:
    """The organisation's MCP gateway host, denied to its runs only (ADR 0105). Not an instance deny:
    that one also bounds the platform's own calls, which reach the gateway."""
    from .mcp_gateway import gateway_host

    organisation = await session.get(Organization, org_id)
    host = gateway_host(organisation) if organisation is not None else None
    return [host] if host else []


async def check_agent_network(session: AsyncSession, org_id: str, spec: AgentSpec) -> None:
    """Refuse (422) a version that asks for a host the organisation does not allow.

    At publication only the organisation is known: the project's own allowlist is checked when a
    run is admitted (the orchestrator refuses it, non-retryable) and shown by the console.
    """
    if not spec.network.domains:
        return
    ceiling = ceiling_of(await session.get(Organization, org_id))
    problems = unsatisfied(
        spec.network,
        None,
        ceiling.network if ceiling else None,
        instance_deny=[*instance_deny(), *await _gateway_deny(session, org_id)],
    )
    if problems:
        raise unprocessable(
            "the agent's network asks for hosts the organisation does not allow",
            [{"loc": ["spec", "network", "domains"], "msg": line} for line in problems],
        )


def project_repo_host(project: Project) -> str | None:
    repo = (((project.config or {}).get("delivery") or {}).get("repo") or {}).get("url")
    return repo_host(repo if isinstance(repo, str) else None)


def _repo_hosts(project: Project, repo_url: str | None, repo_urls: Iterable[str]) -> list[str]:
    """The hosts of the repositories a run clones: every member's for a scope of several (ADR 0275 §8),
    else its one repository's, the primary's when it names none."""
    urls = [url for url in repo_urls if url]
    hosts = (
        [repo_host(url) for url in urls]
        if urls
        else [repo_host(repo_url) if repo_url else project_repo_host(project)]
    )
    return list(dict.fromkeys(host for host in hosts if host))


async def project_effective_network(
    session: AsyncSession,
    project: Project,
    agent_net: AgentNetwork | None = None,
    *,
    with_repo: bool = True,
    repo_url: str | None = None,
    repo_urls: Iterable[str] = (),
    provider_hosts: Iterable[str] = (),
) -> tuple[EffectiveNetwork, PolicyCeiling | None]:
    """The network a run of this project gets (with the agent's narrowing, when it has one).
    `with_repo`: whether the run clones the repository; one that does not gets no repository host.
    `repo_url`: the repository it clones, the work item's target (ADR 0124); the primary when absent.
    `repo_urls`: every repository of a scope of several (ADR 0275 §8), whose hosts all join; `repo_url`
    then plays no part.
    `provider_hosts`: a subscription run's provider's hosts (ADR 0264 §9); empty for any other run."""
    policy = await effective_policy(session, project.id)
    ceiling = ceiling_of(await session.get(Organization, project.org_id))
    # The repositories' hosts, and what the organisation opened for its runners (S39-22d): the same
    # implied hosts the orchestrator writes into the run's permissions (ADR 0070, amended). A run
    # that clones nothing (`workspace: none`, ADR 0119) gets no repository host.
    repos = _repo_hosts(project, repo_url, repo_urls) if with_repo else []
    implied = [*repos, *await org_runner_hosts(session, project.org_id), *provider_hosts]
    if project.app_person_id is not None:
        implied = []  # a person's own app opens no host (ADR 0401)
    effective = effective_network(
        policy.sandbox.network,
        agent_net,
        ceiling.network if ceiling else None,
        implied_hosts=implied,
        instance_deny=[*instance_deny(), *await _gateway_deny(session, project.org_id)],
    )
    return effective, ceiling


async def discussion_network(
    session: AsyncSession, project: Project, agent_net: AgentNetwork | None = None
) -> EffectiveNetwork:
    """The network a discussion's page reader reads the web through (ADR 0238 §4, amended 2026-12-11).

    The hosts the ORGANISATION's ceiling allows (`PolicyCeiling.network.allow_domains`), not the person's
    personal space's own allowlist, which by default opens only package registries: Ask could then never
    open the page a search returned. Never broader than the ceiling: its list is the allowlist, narrowed by
    the agent's declared network when it declares one. Every deny list still wins: the instance's, the MCP
    gateway's, the ceiling's and the personal space's. An empty ceiling list is closed: nothing is read. A
    ceiling that sets no list at all (`None`, "no cap") is no decision to open the web to discussions: the
    personal space's own network applies, as before. The rates are the lowest of the space's and the
    ceiling's. No repository host: a discussion clones nothing."""
    policy = await effective_policy(session, project.id)
    ceiling = ceiling_of(await session.get(Organization, project.org_id))
    space = policy.sandbox.network
    cap = ceiling.network.allow_domains if ceiling is not None else None
    if cap is not None and project.app_person_id is None:
        space = space.model_copy(update={"allow_domains": list(cap)})
    return effective_network(
        space,
        agent_net,
        ceiling.network if ceiling else None,
        implied_hosts=(
            [] if project.app_person_id is not None else await org_runner_hosts(session, project.org_id)
        ),
        instance_deny=[*instance_deny(), *await _gateway_deny(session, project.org_id)],
    )


async def agent_version_network(
    session: AsyncSession, org_id: str, slug: str | None, version: int | str | None
) -> AgentNetwork | None:
    """The network an agent version declares (`None`: no such version in the registry). The one reader
    of it, for a run and for a discussion's turn (S63-73). A slug is unique per organisation only, so the
    lookup is scoped to the caller's: two organisations each holding an `architect` made it raise."""
    if not (slug and version):
        return None
    spec = (
        await session.execute(
            select(AgentVersion.spec)
            .join(Agent, Agent.id == AgentVersion.agent_id)
            .where(Agent.org_id == org_id, Agent.slug == slug, AgentVersion.version == version)
        )
    ).scalar_one_or_none()
    return AgentNetwork.model_validate(spec.get("network") or {}) if spec is not None else None


async def _agent_network_of(session: AsyncSession, run: Run, org_id: str) -> AgentNetwork | None:
    """The network the run's agent version declares. A trial (a draft that is no registry version)
    and a job step have no version: the orchestrator wrote what applies into the run's permissions."""
    declared = await agent_version_network(session, org_id, run.agent_slug, run.agent_version)
    if declared is not None:
        return declared
    permissions = (run.stage_input or {}).get("permissions") or {}
    if permissions.get("egress") == "listed":
        return AgentNetwork(
            domains=[str(d) for d in permissions.get("allow_domains") or []],
            builtin_web_tools=False if permissions.get("builtin_web_tools") is False else None,
        )
    return None


def run_clones_the_repository(run: Run) -> bool:
    """Whether the run's `StageInput` carries a repository (`delivery.repo`, ADR 0119, ADR 0181 C2). A
    run not prepared yet is assumed to: only a recorded input without one takes the repository host away."""
    stage_input = run.stage_input or {}
    return not stage_input or (stage_input.get("delivery") or {}).get("repo") is not None


def scope_urls(delivery: dict[str, Any]) -> list[str]:
    """The URLs of a scope of several repositories, from a recorded `delivery` section (ADR 0275); empty
    for a scope of one, which `delivery.repo` says alone."""
    members = delivery.get("repositories") or []
    return [str(m["url"]) for m in members if isinstance(m, dict) and isinstance(m.get("url"), str)]


def run_provider_hosts(run: Run) -> tuple[str, ...]:
    """The provider's hosts the run's egress implies (ADR 0264 §9): its backend's provider's, when placement
    recorded it on its person's subscription; nothing for a gateway run or a run placed before S89-18."""
    return placement.provider_hosts(run.credential, placement.provider_of(run.backend))


async def _rules_of_the_run(session: AsyncSession, run: Run, project: Project) -> tuple[list[str], list[str]]:
    """The hosts the run's grants open (ADR 0256) and the hosts an `egress(...)` rule closes (ADR 0257): the
    proxy reads both, `deny` still winning."""
    from sqlalchemy import select as _select

    from ..db.models import RunCapabilityGrant
    from .agent_reach import spec_of_run
    from .permission_rules import levels_for

    rows = await session.execute(
        _select(RunCapabilityGrant.name).where(
            RunCapabilityGrant.run_id == run.id, RunCapabilityGrant.kind == "host"
        )
    )
    closed: list[str] = []
    for level in await levels_for(session, project, await spec_of_run(session, run, project)):
        for rule in level.permissions.deny if level.permissions else []:
            try:
                parsed = read_rule(rule)
            except RuleSyntaxError:
                continue
            if parsed.kind == "egress" and not parsed.conditions:
                closed.append(parsed.target)
    return [name for (name,) in rows.all()], closed


def made_by_a_script(run: Run) -> bool:
    """Whether the run is a job step in the `make` image (S97-08): its network is then empty."""
    job = (run.stage_input or {}).get("job") or {}
    image = job.get("image") if isinstance(job, dict) else None
    return closed_job(image if isinstance(image, str) else None, get_settings().job_images.get(MAKE_IMAGE))


async def run_network(session: AsyncSession, run: Run) -> RunNetwork:
    project = await session.get(Project, run.project_id)
    assert project is not None
    organisation = await session.get(Organization, project.org_id)
    # The hosts of the repositories the run clones, as its `StageInput` recorded them: the work item's
    # target (ADR 0124), or every member of its scope (ADR 0275 §8), never another repository's.
    delivery = (run.stage_input or {}).get("delivery") or {}
    cloned = (delivery.get("repo") or {}).get("url")
    effective, _ = await project_effective_network(
        session,
        project,
        await _agent_network_of(session, run, project.org_id),
        with_repo=run_clones_the_repository(run),
        repo_url=cloned if isinstance(cloned, str) else None,
        repo_urls=scope_urls(delivery),
        # Its vendor CLI's own way to its provider, for a run on its person's subscription only.
        provider_hosts=run_provider_hosts(run),
    )
    granted, forbidden = await _rules_of_the_run(session, run, project)
    # A make's script reads a person's files (ADR 0309 §5): its pod reaches no host, whatever was opened or
    # granted; the orchestrator wrote the same empty list into its `Permissions` (`activities/job.py`).
    closed = made_by_a_script(run)
    return RunNetwork(
        run_id=run.id,
        allow=[] if closed else list(dict.fromkeys([*effective.allow, *granted])),
        deny=list(dict.fromkeys([*effective.deny, *forbidden])),
        implied=[] if closed else effective.implied,
        per_host_per_minute=effective.per_host_per_minute,
        per_run_per_minute=effective.per_run_per_minute,
        org_per_host_per_minute=effective.org_per_host_per_minute,
        builtin_web_tools=False if closed else effective.builtin_web_tools,
        listed=True,
        org=organisation.slug if organisation else "",
        project=project.slug,
        agent=run.agent_slug,
    )


async def record_decisions(
    session: AsyncSession, run: Run, project: Project, batch: NetworkDecisionBatch
) -> int:
    """Store what the proxy or the runner reports, as CUMULATIVE totals per (layer, host, port,
    decision, reason): a replayed batch rewrites the same totals and never doubles them. The first
    refusal of a host for a run is also journaled on the work item's timeline."""
    now = utcnow()
    for item in batch.decisions:
        host = item.host.strip().lower().rstrip(".")
        row = (
            await session.execute(
                select(NetworkDecision).where(
                    NetworkDecision.run_id == run.id,
                    NetworkDecision.layer == item.layer,
                    NetworkDecision.host == host,
                    NetworkDecision.port == item.port,
                    NetworkDecision.decision == item.decision,
                    NetworkDecision.reason == item.reason,
                )
            )
        ).scalar_one_or_none()
        first: datetime = item.first_at or now
        last: datetime = item.last_at or now
        if row is None:
            if item.decision == "denied":
                await _journal_first_denial(session, run, project, host, item.reason, item.layer)
            session.add(
                NetworkDecision(
                    id=str(uuid.uuid4()),
                    org_id=project.org_id,
                    project_id=project.id,
                    run_id=run.id,
                    agent_slug=run.agent_slug,
                    layer=item.layer,
                    host=host,
                    port=item.port,
                    decision=item.decision,
                    reason=item.reason,
                    count=item.count,
                    bytes_up=item.bytes_up,
                    bytes_down=item.bytes_down,
                    first_at=first,
                    last_at=last,
                )
            )
            await session.flush()
        else:
            row.count = item.count
            row.bytes_up = item.bytes_up
            row.bytes_down = item.bytes_down
            row.last_at = max(aware(last) or now, aware(row.last_at) or now)
    return len(batch.decisions)


async def _journal_first_denial(
    session: AsyncSession, run: Run, project: Project, host: str, reason: str, layer: str
) -> None:
    already = (
        await session.execute(
            select(NetworkDecision.id)
            .where(
                NetworkDecision.run_id == run.id,
                NetworkDecision.host == host,
                NetworkDecision.decision == "denied",
            )
            .limit(1)
        )
    ).first()
    if already is not None:
        return
    await persist_event(
        session,
        EventType.NETWORK_DENIED,
        project_id=project.id,
        work_item_id=run.work_item_id,
        project_slug=project.slug,
        subject=run.id,
        run_id=run.id,
        host=host,
        reason=reason,
        layer=layer,
    )


async def layer_refusing_host(
    session: AsyncSession, project: Project, host: str, agent_net: AgentNetwork | None
) -> str | None:
    """Which layer would still keep `host` from a run of `project` once the project's policy allows it, in
    the words a person reads; None when none does (TRANIBOR-48). The policy is read as it stands: the caller
    has added the host to it. Every deny and ceiling is judged again here, at the moment of an approval."""
    from fnmatch import fnmatchcase

    from tranibor_contracts.permissions import CapabilityRequest
    from tranibor_core.network import covered, outside

    from ..db.models import OrgEgressRule
    from .capabilities import forbidden_by_deny
    from .egress import LIVE, mode_of

    policy = await effective_policy(session, project.id)
    organisation = await session.get(Organization, project.org_id)
    ceiling = ceiling_of(organisation)
    asked = CapabilityRequest(kind="host", name=host, reason="approval")
    if found := forbidden_by_deny(
        asked, [("ceiling", ceiling.permissions if ceiling else None), ("policy", policy.permissions)]
    ):
        level, rule = found
        return f"the {level} forbids it (`deny: {rule}`)"
    deny = [*instance_deny(), *await _gateway_deny(session, project.org_id)]
    if ceiling is not None and ceiling.network is not None:
        deny += ceiling.network.deny_domains
    if (hit := covered(host, deny)) is not None:
        return f"the organisation or the instance denies it (`network.deny_domains`: `{hit}`)"
    cap = ceiling.network.allow_domains if ceiling is not None and ceiling.network is not None else None
    if cap is not None and outside([host], cap):
        return "the organisation's ceiling does not allow it (`network.allow_domains`)"
    if (hit := covered(host, policy.sandbox.network.deny_domains)) is not None:
        return f"the project's `sandbox.network.deny_domains` denies it (`{hit}`)"
    if agent_net is not None and agent_net.domains is not None and covered(host, agent_net.domains) is None:
        return "the agent version's own `network.domains` does not list it"
    if mode_of(get_settings()) == "enforce":
        rules = (
            (
                await session.execute(
                    select(OrgEgressRule).where(
                        OrgEgressRule.org_id == project.org_id, OrgEgressRule.status.in_(LIVE)
                    )
                )
            )
            .scalars()
            .all()
        )
        if not any(r.status == "allowed" and (fnmatchcase(host, r.host) or r.host == host) for r in rules):
            return "the organisation's egress allowlist does not allow it (Administration > Egress)"
    return None
