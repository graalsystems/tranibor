# SPDX-License-Identifier: Apache-2.0
"""What an assistant's discussions are not offered though its agent declares it, beside its needs (S63-89).

A discussion of an installation is offered its bound needs' tools (their closed operations are
`assistant_reach`'s), the web when its agent version names `tools.web`, the knowledge and the platform's
readers (ADR 0235, ADR 0238). Two things can take a declared tool away without the installation being
incomplete, and the model then tells the person "this tool is not available in this conversation" with no
one able to see why. Each is a readiness warning (`AssistantReadiness.warnings`):

- **the web** (`web_not_offered`). `web_search` is offered when the governed search serves the person's
  personal space (`web_search.offered`): the organisation's ceiling, the space's policy and the backend's
  declared data handling. A personal space has no policy anyone edits (it gets the defaults: no retention
  cap, and query reuse only when the organisation's space policy accepts it), so a backend that does not
  declare it reuses no query is refused there unless both the ceiling and the space policy accept reuse.
  The warning gives `web_search`'s own reasons, read for such a space.
- **a search engine a discussion never asks** (`web_engine_not_used`, #4028). The web is offered, through
  another engine: each declared engine that reaches a personal space and is out of its bounds is named with
  its reasons, so that an administrator who ranked it first learns it is never asked. When the
  organisation's ceiling accepts query reuse and its space policy alone keeps an engine out, either
  warning says which setting decides it.
- **the knowledge of the house assistant** (`knowledge_not_offered`). Ask reads the bases its person reads
  only when its manifest declares `knowledge: [{reach: person}]` (0.3.3 and later). The reconcile never
  upgrades an installed plugin, so an organisation that had an older Ask is told which version to take.

A warning never changes the status: the web is born closed (ADR 0083), and an assistant without it still
answers.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.policy import WebSearchPolicy

from ..db.models import Agent, AgentVersion, AssistantInstallation, OrgConnector
from ..schemas import AgentSpec
from ..schemas.assistants import AssistantReadinessItem
from .catalogue_rights import SELECTED_PROJECTS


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


async def _web_warnings(
    session: AsyncSession, row: AssistantInstallation, document: dict[str, Any]
) -> list[AssistantReadinessItem]:
    from . import web_search
    from .conversation_web import names_web_search

    spec = await _agent_spec(session, row.org_id, str(document.get("agent") or ""))
    if spec is None or not names_web_search(spec):
        return []

    async def reaches_a_personal_space(connector: OrgConnector) -> bool:
        return connector.availability != SELECTED_PROJECTS or bool(connector.available_in_spaces)

    # Judged as a search made in a person's space is (`web_search.judged_under`, `in_a_space`): the default
    # policy read through the organisation's space policy.
    backends, reasons = await web_search.judged_under(
        session, row.org_id, web_search.default_space_policy, reaches_a_personal_space, in_a_space=True
    )
    if not reasons and backends:
        return []

    async def accepting_reuse() -> WebSearchPolicy:
        return (await web_search.default_space_policy()).model_copy(update={"allow_query_reuse": True})

    # What the same space would be served if its policy accepted query reuse: an engine found there and not
    # above is kept out by the organisation's space policy alone, the ceiling accepting it.
    wider, _ = await web_search.judged_under(
        session, row.org_id, accepting_reuse, reaches_a_personal_space, in_a_space=False
    )
    served = {backend.connector.id for backend in backends}
    held = [backend.connector.name for backend in wider if backend.connector.id not in served]
    setting = (
        ". The organisation's ceiling accepts an engine that may reuse queries and its space policy does "
        "not: an administrator decides it for "
        + ", ".join(f"`{name}`" for name in held)
        + " under Administration, Spaces"
        if held
        else ""
    )
    if not backends:
        reasons = reasons or ["the organisation has no web_search connector for this project"]
        return [
            AssistantReadinessItem(
                kind="web_not_offered",
                message="the assistant searches the web, but the organisation's governed web search is not "
                "available in a person's own space, where a discussion runs, so its discussions do not "
                "search the web: " + "; ".join(reasons) + setting,
                fix_by="org_admin",
                groups=[],
            )
        ]
    return [
        AssistantReadinessItem(
            kind="web_engine_not_used",
            message="the assistant searches the web, and its discussions search through "
            + ", ".join(f"`{backend.connector.name}`" for backend in backends)
            + ", but some search engines the organisation declared are never asked in a person's own "
            "space, where a discussion runs: " + "; ".join(reasons) + setting,
            fix_by="org_admin",
            groups=[],
        )
    ]


async def _knowledge_warnings(
    row: AssistantInstallation, document: dict[str, Any]
) -> list[AssistantReadinessItem]:
    """The house assistant whose manifest does not declare `reach: person` (Ask 0.3.1 and before) reads no
    base of the organisation: no discussion is offered `knowledge_search`. The reconcile never upgrades an
    installed plugin (`ask_install`), so an organisation that had Ask before 0.3.3 keeps it until an
    administrator upgrades the plugin; the warning says so, and which version to take when the deployment
    carries one."""
    from .ask_install import ASSISTANT, PLUGIN, supplied_version_reaching_person
    from .conversation_knowledge import declares_person_reach

    if (row.plugin, row.assistant_name) != (PLUGIN, ASSISTANT) or declares_person_reach(document):
        return []
    upgrade = await supplied_version_reaching_person()
    fix = (
        f"upgrade the plugin `{PLUGIN}` to {upgrade}, which reads them"
        if upgrade is not None
        else "no version of the plugin this platform carries reads them yet"
    )
    return [
        AssistantReadinessItem(
            kind="knowledge_not_offered",
            message=f"this version of the plugin `{PLUGIN}` ({row.plugin_version or 'unknown'}) does not "
            f"read the organisation's knowledge bases on behalf of the person in a discussion, so its "
            f"discussions search none of them: {fix}",
            fix_by="org_admin",
            groups=[],
        )
    ]


async def discussion_warnings(
    session: AsyncSession, row: AssistantInstallation, document: dict[str, Any]
) -> list[AssistantReadinessItem]:
    """The web the agent of `row` names but its discussions are not offered, the search engines they never
    ask, and the knowledge the house assistant does not reach."""
    return await _web_warnings(session, row, document) + await _knowledge_warnings(row, document)
