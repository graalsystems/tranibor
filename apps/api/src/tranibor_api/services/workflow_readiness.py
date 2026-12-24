# SPDX-License-Identifier: Apache-2.0
"""What a workflow's project says of it before it is saved (S100-06).

Two answers, for the validation of a project's workflow (the editor's, `validate_workflow` of the MCP door):

- `refusals`: every reason saving it would be refused, all at once. They are the very checks the publication
  runs (`definitions.PROJECT_CHECKS`), so a workflow said valid is one that can be saved;
- `warnings`: what saving accepts and a run would trip on: an agent nobody has, a connector the project
  cannot call. Not refused, because it may be put right after the workflow is written, and because a workflow
  is also written before its connectors are installed.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import AgentActor, Workflow
from tranibor_core.dsl.yamlsource import json_pointer, load_yaml, locate
from tranibor_core.errors import Issue

from ..db.models import Project
from ..errors import ApiError

AGENT_UNAVAILABLE = "actor.agent_unavailable"
CONNECTOR_UNAVAILABLE = "action.connector_unavailable"


def _path_of(loc: list[Any] | tuple[Any, ...]) -> list[str | int]:
    """The path a refusal names, whether it wrote it in parts (`["actors", "writer"]`) or as one pointer
    (`["/actors/writer"]`)."""
    parts: list[str | int] = []
    for part in loc:
        if isinstance(part, str) and part.startswith("/"):
            parts += [int(p) if p.isdigit() else p for p in part.strip("/").split("/") if p]
        elif part != "":
            parts.append(part)
    return parts


def _issue(code: str, message: str, path: list[str | int], document: Any) -> Issue:
    return Issue(code, message, json_pointer(path), *locate(document, path))


async def refusals(session: AsyncSession, project: Project, workflow: Workflow, source: str) -> list[Issue]:
    """Why publishing `workflow` in this project would be refused, each where its YAML, `source`, says it."""
    from .definitions import PROJECT_CHECKS

    document = load_yaml(source)
    found: list[Issue] = []
    for check in PROJECT_CHECKS:
        try:
            await check(session, project, workflow)
        except ApiError as refused:
            for error in refused.errors or [{"msg": refused.detail or refused.title}]:
                code = str(error.get("code") or "workflow.refused")
                found.append(_issue(code, str(error["msg"]), _path_of(error.get("loc") or []), document))
    return found


async def warnings(session: AsyncSession, project: Project, workflow: Workflow, source: str) -> list[Issue]:
    """What a run of `workflow` would trip on in this project as it stands today."""
    document = load_yaml(source)
    return [
        *await _agents(session, project, workflow, document),
        *await _connectors(session, project, workflow, document),
    ]


async def _agents(session: AsyncSession, project: Project, workflow: Workflow, document: Any) -> list[Issue]:
    """The agents an actor names that no run could load. One the catalogue ships is not among them: saving
    the workflow installs it (`install_named_agents`). One this project may not use at all is a refusal."""
    from .agent_catalogue import catalogue_of
    from .agent_governance import refusals_for_named_agents
    from .agents import AgentUnavailable, resolve_agent

    named = {
        name: str(actor.agent)
        for name, actor in workflow.actors.items()
        if isinstance(actor, AgentActor) and actor.agent
    }
    if not named:
        return []
    shipped = await catalogue_of(session, project.org_id)
    found = []
    for actor_id, reference in named.items():
        slug = reference.partition("@")[0]
        try:
            await resolve_agent(session, project.org_id, project.id, reference)
        except AgentUnavailable as why:
            entry = shipped.entry(slug)
            if entry is not None and entry.kind == "internal" and "does not exist" in str(why):
                continue
            if await refusals_for_named_agents(session, project.org_id, project.id, {slug}):
                continue
            found.append(
                _issue(
                    AGENT_UNAVAILABLE,
                    f"{why}. The workflow can be saved, but the first run of this step fails",
                    ["actors", actor_id, "agent"],
                    document,
                )
            )
    return found


async def _connectors(
    session: AsyncSession, project: Project, workflow: Workflow, document: Any
) -> list[Issue]:
    """The connector operations a platform step calls that this project may not call today, with who changes
    it. A name only a run would know (a template over a field) is left to the run."""
    from .connectors import why_forbidden

    found = []
    for index, transition in enumerate(workflow.transitions):
        for position, effect in enumerate(transition.action.effects if transition.action else []):
            at: list[str | int] = ["transitions", index, "action", "effects", position]
            declared = effect.model_dump(by_alias=True, exclude_none=True)
            for spec in (declared, declared.get("compensate") or {}):
                call = spec.get("with") or {}
                if spec.get("effect") != "connector.call" or not isinstance(call, dict):
                    continue
                connector, operation = str(call.get("connector") or ""), str(call.get("operation") or "")
                if not connector or not operation or "{" in connector + operation:
                    continue
                why = await why_forbidden(session, project, connector, operation)
                if why is not None:
                    said = f"{why}. The workflow can be saved, but this step fails until then"
                    found.append(_issue(CONNECTOR_UNAVAILABLE, said, at, document))
    return found
