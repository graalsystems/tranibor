# SPDX-License-Identifier: Apache-2.0
"""Which model, which provider and which effort an agent step of a workflow will run with (S91-16, D8).

The process view names what the workflow WRITES (`model: "profile:by_size"`, an agent `slug@N`): a card
that says who acts and how needs what that resolves to, so the console draws the provider's mark and the
effort without a second round trip. A step whose agent cannot be resolved (retired, unknown) keeps what the
workflow wrote and says nothing more: no mark is better than a wrong one.
"""

from __future__ import annotations

from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Effort

from ..db.models import Agent, AgentVersion, ModelCatalogueRow, Run
from .agents import AgentUnavailable, resolve_agent


def _concrete(model: str | None) -> str | None:
    """A model the gateway serves by name: not empty, not a profile (`profile:by_size`)."""
    return model if model and not model.startswith("profile:") else None


async def provider_of(session: AsyncSession, org_id: str, model: str) -> str | None:
    """The provider of `model`: the organisation's catalogue row, else the `provider/` prefix of its name."""
    facts = (
        (
            await session.execute(
                select(ModelCatalogueRow.gateway_facts).where(
                    ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == model
                )
            )
        )
        .scalars()
        .first()
    )
    known = (facts or {}).get("provider")
    if isinstance(known, str) and known:
        return known
    return model.split("/", 1)[0] if "/" in model else None


async def resolve_agent_steps(
    session: AsyncSession, org_id: str, project_id: str, process: list[dict[str, Any]]
) -> None:
    """Adds `resolved_model`, `provider` and `resolved_effort` to each agent step of `process`, in place.

    The model is the one the actor names when it names one, else the agent version's own; the effort is
    the step's when it sets one, else the version's (ADR 0255: the step wins). Nothing is added for a
    step that is not an agent's, and a step whose agent does not resolve keeps what it wrote.
    """
    for step in process:
        if step.get("actor_type") != "agent":
            continue
        resolved = None
        if step.get("agent"):
            try:
                resolved = await resolve_agent(session, org_id, project_id, str(step["agent"]))
            except AgentUnavailable:
                resolved = None
        # ADR 0127 §4, as the orchestrator does it (`stage_backend._agent_plan`): the version's model wins
        # over the actor's, its `profile:by_size` yields (amendment of 2026-12-17); the step's effort still
        # wins over the version's (ADR 0255 §2).
        model = (_concrete(resolved.spec.model) if resolved else None) or _concrete(step.get("model"))
        step["resolved_model"] = model
        step["provider"] = await provider_of(session, org_id, model) if model else None
        step["resolved_effort"] = step.get("effort") or (resolved.spec.effort if resolved else None)


async def configured_effort_of(session: AsyncSession, run: Run, org_id: str) -> Effort | None:
    """The effort the run's agent version is configured with (S91-21), or None when it sets none.

    The step's own effort is not kept on the run row: this is the version's, so a step that overrides it
    ran at something else. The console says "configured", not "applied".
    """
    if not run.agent_slug or run.agent_version is None:
        return None
    spec = (
        await session.execute(
            select(AgentVersion.spec)
            .join(Agent, Agent.id == AgentVersion.agent_id)
            .where(
                Agent.org_id == org_id,
                Agent.slug == run.agent_slug,
                AgentVersion.version == run.agent_version,
            )
        )
    ).scalar_one_or_none()
    value = (spec or {}).get("effort")
    return cast("Effort", value) if value in {"auto", "low", "medium", "high", "max"} else None
