# SPDX-License-Identifier: Apache-2.0
"""What an assistant's discussions are not offered though the assistant declares it (S63-89).

A discussion of an installation is offered its bound needs' tools, the web when its agent version names
`tools.web`, the knowledge and the platform's readers (ADR 0235, ADR 0238). Two things can take a declared
tool away without the installation being incomplete, and the model then tells the person "this tool is not
available in this conversation" with no one able to see why:

- **an operation the organisation's policy forbids, or puts under approval.** `conversation_needs` offers a
  discussion only the operations whose policy is `allowed`. A need whose EVERY operation is forbidden serves
  nothing: for a required need that is a readiness item (`need_not_served`, `operations_item`), as an
  unbound need is; anything less is a note;
- **the web.** `web_search` is offered when the governed search serves the person's personal space
  (`web_search.offered`): the organisation's ceiling, the space's policy and the backend's declared data
  handling. A personal space has no policy of its own (it gets the defaults: no query reuse, no retention
  cap), so a backend that does not declare it reuses no query is refused there, ceiling open or not. The
  note gives `web_search`'s own reasons, read for such a space.

- **the knowledge of the house assistant.** Ask reads the bases its person reads only when its manifest
  declares `knowledge: [{reach: person}]` (0.2.2 and later). The reconcile never upgrades an installed plugin,
  so an organisation that had an older Ask is told which version to take.

An operation restricted to `groups` is not offered either: a discussion's personal space carries no group.

A note never changes the status: the web is born closed (ADR 0083), and an assistant without it still
answers.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.policy import WebSearchPolicy

from ..db.models import Agent, AgentVersion, AssistantInstallation, ConnectorOperation, OrgConnector
from ..schemas import AgentSpec
from ..schemas.assistants import AssistantReadinessItem, AssistantReadinessNote
from .catalogue_rights import SELECTED_PROJECTS
from .connectors import human_floor

#: What a discussion is never offered, by the organisation's policy of the operation.
NOT_OFFERED = {"forbidden": "forbidden", "approval": "under approval"}


async def operation_rules(
    session: AsyncSession, connector: OrgConnector, operations: list[str]
) -> dict[str, tuple[str, list[str]]]:
    """operation -> (its policy in the organisation, raised to `approval` where the connector's type asks a
    human (`connectors.human_floor`); the groups it is restricted to, none when it is not); an operation
    the connector does not serve is left out (readiness says `need_not_served` for it already)."""
    rows = await session.execute(
        select(ConnectorOperation.name, ConnectorOperation.policy, ConnectorOperation.groups).where(
            ConnectorOperation.connector_id == connector.id, ConnectorOperation.name.in_(operations)
        )
    )
    return {
        name: (human_floor(connector, name, policy), sorted(str(g) for g in groups or []))
        for name, policy, groups in rows.all()
    }


def _why_not_offered(policy: str, groups: list[str]) -> str | None:
    """Why a discussion is not offered an operation, none when it is. The broker drops an operation
    restricted to groups the project does not carry (`broker._tools_of_connectors`); a discussion runs in
    its person's personal space, which carries none."""
    if policy in NOT_OFFERED:
        return NOT_OFFERED[policy]
    if groups:
        return (
            "restricted to the groups "
            + ", ".join(f"`{g}`" for g in groups)
            + ", which a discussion's personal space does not carry"
        )
    return None


async def operations_item(
    session: AsyncSession, connector: OrgConnector, tool: dict[str, Any]
) -> AssistantReadinessItem | None:
    """A required need bound to a connector where every operation the need lists is forbidden, or
    restricted to groups a discussion's personal space does not carry: it offers its discussions no tool,
    so the installation is not ready (#2671)."""
    if not tool.get("required", True):
        return None
    operations = [str(o) for o in tool.get("operations") or []]
    rules = await operation_rules(session, connector, operations)
    if not operations or len(rules) < len(operations):
        return None  # an operation not served at all is `need_not_served` already
    if any(policy != "forbidden" and not groups for policy, groups in rules.values()):
        return None
    need = str(tool["need"])
    said = ", ".join(
        f"`{op}` ({'forbidden' if policy == 'forbidden' else _why_not_offered(policy, groups)})"
        for op, (policy, groups) in sorted(rules.items())
    )
    return AssistantReadinessItem(
        kind="need_not_served",
        need=need,
        message=f"no operation of the need `{need}` on `{connector.name}` is offered to a discussion: "
        f"{said}; it offers no tool",
        fix_by="org_admin",
        groups=[],
    )


async def _operation_notes(
    session: AsyncSession, row: AssistantInstallation, document: dict[str, Any]
) -> list[AssistantReadinessNote]:
    from .assistants import _tools, bindings_of

    bound = {b.need: (b, c) for b, c in await bindings_of(session, row)}
    notes: list[AssistantReadinessNote] = []
    for tool in _tools(document):
        need = str(tool["need"])
        if need not in bound or not bound[need][0].enabled:
            continue
        connector = bound[need][1]
        rules = await operation_rules(session, connector, [str(o) for o in tool.get("operations") or []])
        held = {
            op: why
            for op, (policy, groups) in sorted(rules.items())
            if (why := _why_not_offered(policy, groups)) is not None
        }
        if not held:
            continue
        said = ", ".join(f"`{op}` ({why})" for op, why in held.items())
        notes.append(
            AssistantReadinessNote(
                kind="operation_not_offered",
                need=need,
                message=f"on `{connector.name}`, the need `{need}` is not offered {said}: a discussion is "
                "offered only the operations the organisation's policy allows to its personal space",
                fix_by="org_admin",
                groups=[],
            )
        )
    return notes


async def _agent_spec(session: AsyncSession, org_id: str, slug: str) -> AgentSpec | None:
    """The revision a discussion of the installation is served: the agent's production pointer, else its
    latest (`agents.resolve_agent` without a project pin)."""
    from .agent_releases import served

    agent = (
        await session.execute(select(Agent).where(Agent.org_id == org_id, Agent.slug == slug))
    ).scalar_one_or_none()
    if agent is None:
        return None
    version, _, _ = served(agent, pin=None, project_channel="stable", work_item_id=None)
    query = select(AgentVersion).where(AgentVersion.agent_id == agent.id)
    query = (
        query.where(AgentVersion.version == version)
        if version is not None
        else query.order_by(AgentVersion.version.desc()).limit(1)
    )
    found = (await session.execute(query)).scalar_one_or_none()
    return AgentSpec.model_validate(found.spec) if found is not None else None


async def _web_notes(
    session: AsyncSession, row: AssistantInstallation, document: dict[str, Any]
) -> list[AssistantReadinessNote]:
    from . import web_search
    from .conversation_web import names_web_search

    spec = await _agent_spec(session, row.org_id, str(document.get("agent") or ""))
    if spec is None or not names_web_search(spec):
        return []

    async def default_policy() -> WebSearchPolicy:
        return WebSearchPolicy()

    async def reaches_a_personal_space(connector: OrgConnector) -> bool:
        return connector.availability != SELECTED_PROJECTS

    backend, reasons = await web_search.backend_under(
        session, row.org_id, default_policy, reaches_a_personal_space
    )
    if backend is not None:
        return []
    return [
        AssistantReadinessNote(
            kind="web_not_offered",
            message="the agent names `web_search`, but the organisation's governed search does not serve a "
            "personal space with no policy of its own, where a discussion runs: " + "; ".join(reasons),
            fix_by="org_admin",
            groups=[],
        )
    ]


async def _knowledge_notes(
    row: AssistantInstallation, document: dict[str, Any]
) -> list[AssistantReadinessNote]:
    """The house assistant whose manifest does not declare `reach: person` (Ask 0.2.1 and before) reads no
    base of the organisation: no discussion is offered `knowledge_search`. The reconcile never upgrades an
    installed plugin (`ask_install`), so an organisation that had Ask before 0.2.2 keeps it until an
    administrator upgrades the plugin; the note says so, and which version to take when the deployment
    carries one."""
    from .ask_install import ASSISTANT, PLUGIN, supplied_version_reaching_person
    from .conversation_knowledge import declares_person_reach

    if (row.plugin, row.assistant_name) != (PLUGIN, ASSISTANT) or declares_person_reach(document):
        return []
    upgrade = await supplied_version_reaching_person()
    fix = (
        f"upgrade the plugin `{PLUGIN}` to {upgrade}, which declares it"
        if upgrade is not None
        else "no version of the plugin this deployment carries declares it"
    )
    return [
        AssistantReadinessNote(
            kind="knowledge_not_offered",
            message=f"this version of `{PLUGIN}` ({row.plugin_version or 'unknown'}) does not declare "
            f"`knowledge: [{{reach: person}}]`, so its discussions search no knowledge base of the "
            f"organisation: {fix}",
            fix_by="org_admin",
            groups=[],
        )
    ]


async def readiness_notes(session: AsyncSession, row: AssistantInstallation) -> list[AssistantReadinessNote]:
    """The notes of `row`: the operations its bound needs are not offered, the web its agent names but its
    discussions are not offered, and the knowledge the house assistant does not reach."""
    from .assistants import manifest

    document = await manifest(session, row)
    if document is None:
        return []
    return (
        await _operation_notes(session, row, document)
        + await _web_notes(session, row, document)
        + await _knowledge_notes(row, document)
    )
