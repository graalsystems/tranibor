# SPDX-License-Identifier: Apache-2.0
"""The network a run gets (ADR 0070): computed once, written into the run's `Permissions`.

The effective network is agent ∩ project ∩ organisation, plus the *implied* hosts, minus the deny
lists of the instance, the organisation and the project (`tranibor_core.network`). The API computes
the same thing for the egress proxy (`services/network.py`); both read the same module.

Implied hosts are the repository's host, for a run that clones it (an agent that declares
`workspace: none`, ADR 0119, gets no repository and no repository host) — every member's host for a
scope of several repositories (ADR 0275 §8) — and the hosts the
organisation OPENED for its runners in its egress allowlist (`org_egress_rules` with
`used_by: runners`, S39-22d, ADR 0066): an opening is the organisation's own grant to every run, so
it joins the run like the repository does, and every deny list (instance, organisation ceiling,
project) still wins over it (ADR 0070, amended). A run on its person's subscription also gets its
provider's hosts (`tranibor_core.placement.provider_hosts`, ADR 0264 §9), which its vendor CLI reaches
itself, and no other run does; the API implies the same ones for the egress proxy.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from temporalio.exceptions import ApplicationError
from tranibor_contracts import Permissions
from tranibor_contracts.stage import RuleLevel
from tranibor_core.network import EffectiveNetwork, effective_network, repo_host, unsatisfied

from .base import ProjectBundle


def instance_deny(settings: Any) -> list[str]:
    return [
        p.strip() for p in str(getattr(settings, "network_instance_deny", "") or "").split(",") if p.strip()
    ]


def _implied_hosts(
    bundle: ProjectBundle,
    org_hosts: Iterable[str] = (),
    *,
    with_repo: bool = True,
    repo_url: str | None = None,
    repo_urls: Iterable[str] = (),
    provider_hosts: Iterable[str] = (),
) -> list[str]:
    """The repositories' hosts — every member's for a scope of several (`repo_urls`, ADR 0275 §8), else the
    work item's target's when given (ADR 0124), else the primary's — what the organisation opened for its
    runners, and a subscription run's provider's hosts."""
    if getattr(getattr(bundle, "project", None), "app_person_id", None) is not None:
        return []  # a person's own app opens no host (ADR 0401)
    primary = bundle.config.delivery_section.repo.url if bundle.config.delivery_section.repo else None
    urls: list[str | None] = [url for url in repo_urls if url] or [repo_url or primary]
    hosts = [host for url in urls if (host := repo_host(url if with_repo else None))]
    return list(dict.fromkeys([*hosts, *org_hosts, *provider_hosts]))


def run_network(
    bundle: ProjectBundle,
    agent_net: Any,
    settings: Any,
    org_hosts: Iterable[str] = (),
    *,
    with_repo: bool = True,
    repo_url: str | None = None,
    repo_urls: Iterable[str] = (),
    provider_hosts: Iterable[str] = (),
) -> EffectiveNetwork:
    """The network of a run of this project, with the agent's narrowing when the stage has an agent.
    `org_hosts`: what the organisation opened for its runners (`org_egress.org_runner_hosts`).
    `with_repo`: whether the run clones the repository; a run that does not gets no repository host.
    `repo_url`: the repository it clones, the work item's target (ADR 0124); the primary when absent.
    `repo_urls`: every repository of a scope of several (ADR 0275 §8): their hosts all join, `repo_url`
    then plays no part.
    `provider_hosts`: a subscription run's provider's hosts (`tranibor_core.placement.provider_hosts`, ADR
    0264 §9); empty for any other run."""
    ceiling = bundle.ceiling.network if bundle.ceiling else None
    return effective_network(
        bundle.policy.sandbox.network,
        agent_net,
        ceiling,
        implied_hosts=_implied_hosts(
            bundle,
            org_hosts,
            with_repo=with_repo,
            repo_url=repo_url,
            repo_urls=repo_urls,
            provider_hosts=provider_hosts,
        ),
        instance_deny=instance_deny(settings),
    )


def admit_network(
    bundle: ProjectBundle,
    agent: Any,
    settings: Any,
    org_hosts: Iterable[str] = (),
    *,
    with_repo: bool = True,
    repo_url: str | None = None,
    repo_urls: Iterable[str] = (),
) -> None:
    """Refuse, before any key is minted and without a retry, an agent that needs a host its project
    or the organisation does not allow: retrying would not change the policy. A host the
    organisation opened for its runners counts as allowed; the repository's host only when the run
    clones it (`with_repo`, ADR 0119), every member's for a scope of several (`repo_urls`, ADR 0275 §8)."""
    if agent is None or not agent.spec.network.domains:
        return
    ceiling = bundle.ceiling.network if bundle.ceiling else None
    missing = unsatisfied(
        agent.spec.network,
        bundle.policy.sandbox.network,
        ceiling,
        implied_hosts=_implied_hosts(
            bundle, org_hosts, with_repo=with_repo, repo_url=repo_url, repo_urls=repo_urls
        ),
        instance_deny=instance_deny(settings),
    )
    if missing:
        raise ApplicationError(
            f"run refused before it started: the agent `{agent.agent.slug}` needs hosts the project "
            f"`{bundle.slug}` or the organisation does not allow (project policy "
            f"sandbox.network.allow_domains, organisation policy ceiling): " + "; ".join(missing),
            type="AgentUnavailable",
            non_retryable=True,
        )


def network_permissions(effective: EffectiveNetwork, **rest: Any) -> Permissions:
    """The run's `Permissions`: the list is complete (`listed`), so an empty one means no internet."""
    return Permissions(
        allow_domains=effective.reachable,
        deny_domains=effective.deny,
        egress="listed",
        builtin_web_tools=effective.builtin_web_tools,
        **rest,
    )


def rule_levels_of(bundle: Any, agent: Any | None = None) -> list[RuleLevel]:
    """The permission rules the runner decides shell, read and write calls with (ADR 0257): the
    organisation's ceiling, the project's policy and the agent version's, each only the levels that wrote
    some. The lists the policy compiles from (`deny_paths`, `deny_commands`) travel apart and enforce too."""
    spec = getattr(agent, "spec", None)
    named = (
        ("ceiling", bundle.ceiling.permissions if bundle.ceiling else None),
        ("project", bundle.policy.permissions),
        ("agent", getattr(spec, "permissions", None)),
    )
    return [RuleLevel(name=name, rules=rules) for name, rules in named if rules is not None]
