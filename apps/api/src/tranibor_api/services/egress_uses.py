# SPDX-License-Identifier: Apache-2.0
"""What names each opened host today: the organisation's connectors and knowledge sources.

A host is opened by an "add" and stays open afterwards: the connector may move to another address or be
deleted, and nothing in the list said so. The hosts are derived from the live configurations by the same
functions the gates use (`targets_of_connector`, `knowledge_source_targets`), never from the rule's origin,
which only says what asked for it the day it was opened."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.registry import spec_of

from ..db.models import (
    Connector,
    KnowledgeBase,
    KnowledgeSource,
    Organization,
    OrgConnector,
    OrgEgressRule,
    Project,
)
from ..knowledge.access import PERSONAL as PERSONAL_BASE
from ..schemas.egress import EgressUse
from .egress import Target, knowledge_source_targets, targets_of_connector, to_rule
from .personal_spaces import PERSONAL_PREFIX

#: The origins whose callers are read here. For any other, "no use found" proves nothing, and nothing is
#: said: a skill import, a model provider, a remote agent, a rule written by hand; and `mcp-server`, which
#: also opens the hosts of an authorization server's metadata, that no configuration keeps.
ACCOUNTED_ORIGINS = frozenset({"org-connector", "mcp-catalogue", "mcp-custom", "knowledge-source"})


class RuleUses(NamedTuple):
    """What names one allowed host."""

    uses: list[EgressUse]
    #: accounted for, and named by nothing
    unused: bool = False
    #: accounted for, and named by the single thing `uses` holds: without it, nothing would name the host
    sole_use: bool = False


def _is_private(base: KnowledgeBase) -> bool:
    """A person's base, or one made in a member's space (ADR 0237, ADR 0348 §3): never named to others."""
    return base.kind == PERSONAL_BASE or (base.owner_project or "").startswith(PERSONAL_PREFIX)


def _connector_targets(kind: str, type_name: str, config: dict[str, Any] | None) -> list[Target] | None:
    """The hosts a stored connector calls; None when they cannot be told: its type is not installed any
    more, or its stored configuration no longer reads. One of those must not take the page down."""
    if spec_of(kind, type_name) is None:
        return None
    try:
        return targets_of_connector(kind, type_name, dict(config or {}))
    except (ConfigurationError, KeyError, TypeError, ValueError):
        return None


async def uses_of_rules(
    session: AsyncSession, organisation: Organization, rows: Sequence[OrgEgressRule]
) -> dict[str, RuleUses]:
    """Per allowed rule: what names its host, and whether it is unused (accounted for, and named by
    nothing). A private base and a project's connector count as a use and are not named."""
    found: list[tuple[EgressUse | None, list[Target] | None]] = []
    connectors = (
        await session.execute(
            select(OrgConnector).where(OrgConnector.org_id == organisation.id).order_by(OrgConnector.name)
        )
    ).scalars()
    for connector in connectors:
        found.append(
            (
                EgressUse(kind="connector", name=connector.title or connector.name, ref=connector.name),
                _connector_targets(connector.kind, connector.type, connector.config),
            )
        )
    sources = (
        await session.execute(
            select(KnowledgeSource, KnowledgeBase)
            .join(KnowledgeBase, KnowledgeBase.id == KnowledgeSource.knowledge_base_id)
            .where(KnowledgeSource.org_id == organisation.id)
            .order_by(KnowledgeSource.name)
        )
    ).tuples()
    for source, base in sources:
        use = (
            None if _is_private(base) else EgressUse(kind="knowledge_source", name=source.name, ref=base.slug)
        )
        found.append((use, knowledge_source_targets(source.kind, dict(source.config or {}))))
    # A project's own connector may call a host the organisation opened for something else: a use, unnamed.
    projects = (
        await session.execute(
            select(Connector.kind, Connector.type, Connector.config)
            .join(Project, Project.id == Connector.project_id)
            .where(Project.org_id == organisation.id)
        )
    ).tuples()
    for kind, type_name, config in projects:
        found.append((None, _connector_targets(kind, type_name, config)))
    # One connector whose hosts cannot be told may call any of them: then no host is said unused.
    all_told = all(targets is not None for _, targets in found)
    out: dict[str, RuleUses] = {}
    for row in rows:
        if row.status != "allowed":
            continue
        naming = [use for use, targets in found if targets and _names(row, targets)]
        # A run calls what it wants among the hosts opened to the agents: no configuration names those.
        accounted = (
            all_told
            and (row.origin or "").partition(":")[0] in ACCOUNTED_ORIGINS
            and "runners" not in row.used_by
        )
        named = [use for use in naming if use is not None]
        out[row.id] = RuleUses(
            named, accounted and not naming, accounted and len(naming) == 1 and len(named) == 1
        )
    return out


def _names(row: OrgEgressRule, targets: Iterable[Target]) -> bool:
    rule = to_rule(row)
    return any(rule.covers(target.host, target.port, target.family) for target in targets)
