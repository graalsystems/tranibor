# SPDX-License-Identifier: Apache-2.0
"""The guardrails one version of an agent runs under in one project, each with where it comes from (S91-25,
ADR 0257 §9): the rules of the three levels, the content checks, the limits. The card of the agent's page
reads this; nothing here decides, `tranibor_core.permissions.decide` does."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts.permissions import ContentPolicy
from tranibor_core import PolicyEngine
from tranibor_core.permissions import Level

from ..db.models import Organization, Project
from ..schemas.agents import AgentGuardrailRule, AgentGuardrails, AgentGuardrailSetting
from .definitions import ceiling_of, effective_policy
from .permission_rules import levels_for


def agent_content(spec: dict[str, Any] | None) -> ContentPolicy | None:
    """The content floors a version writes (`spec.content`), or None when it writes none."""
    stored = (spec or {}).get("content")
    return ContentPolicy.model_validate(stored) if stored else None


_LEVEL_OF = {"ceiling": "ceiling", "project": "project", "agent": "agent"}


def _rules(levels: list[Level]) -> list[AgentGuardrailRule]:
    from tranibor_contracts.permissions import rule_text

    found: list[AgentGuardrailRule] = []
    for level in levels:
        if level.permissions is None:
            continue
        for effect, rule in level.permissions.rules():
            found.append(
                AgentGuardrailRule(
                    effect=effect,
                    rule=rule_text(rule),
                    level=_LEVEL_OF[level.name],
                    source=level.source,
                    locked=level.name == "ceiling",
                )
            )
    return found


def _defaults(levels: list[Level]) -> list[AgentGuardrailSetting]:
    return [
        AgentGuardrailSetting(
            name="default",
            value=level.permissions.default,
            level=_LEVEL_OF[level.name],
            locked=level.name == "ceiling",
        )
        for level in levels
        if level.permissions is not None and level.permissions.default != "allow"
    ]


def _guard(name: str, guard: Any) -> str | None:
    """A content guard in one short phrase, or None while it is off."""
    mode = getattr(guard, "mode", None)
    if mode in (None, "off"):
        return None
    detail = (
        getattr(guard, "types", None)
        or getattr(guard, "categories", None)
        or getattr(guard, "topics", None)
        or []
    )
    suffix = f" ({', '.join(detail)})" if detail else ""
    return f"{mode}{suffix}"


def _content(project_policy: Any, ceiling: Any, agent: Any = None) -> list[AgentGuardrailSetting]:
    """The content checks, each with the level that wrote it. The version's own floors (`spec.content`, ADR
    0257 §7) are listed with the level `agent`: the orchestrator applies them (`merge_content`), and the card
    left them out until 2026-12-05."""
    settings: list[AgentGuardrailSetting] = []
    sandbox = project_policy.sandbox
    settings.append(
        AgentGuardrailSetting(
            name="injection",
            value=str(sandbox.prompt_injection),
            level="ceiling"
            if ceiling is not None and ceiling.guardrails.prompt_injection is not None
            else "project",
            locked=ceiling is not None and ceiling.guardrails.prompt_injection is not None,
        )
    )
    masking_locked = ceiling is not None and ceiling.guardrails.secret_masking is not None
    settings.append(
        AgentGuardrailSetting(
            name="secrets",
            value="mask" if sandbox.llm_security_analyzer else "off",
            level="ceiling" if masking_locked else "project",
            locked=masking_locked,
        )
    )
    if agent is not None and agent.injection is not None:
        settings.append(AgentGuardrailSetting(name="injection", value=agent.injection, level="agent"))
    if agent is not None and agent.secrets is not None:
        settings.append(AgentGuardrailSetting(name="secrets", value=agent.secrets, level="agent"))
    for name in ("pii", "moderation", "denied_topics", "grounding"):
        # The ceiling and the project hold a `content` block; the version's floors are that block itself.
        for level, block_of in (
            ("ceiling", getattr(ceiling, "content", None)),
            ("project", getattr(project_policy, "content", None)),
            ("agent", agent),
        ):
            block = getattr(block_of, name, None)
            said = _guard(name, block)
            if said is not None:
                settings.append(
                    AgentGuardrailSetting(name=name, value=said, level=level, locked=level == "ceiling")
                )
    return settings


async def guardrails_of(
    session: AsyncSession, project: Project, spec: dict[str, Any] | None
) -> AgentGuardrails:
    levels = await levels_for(session, project, spec)
    policy = await effective_policy(session, project.id)
    ceiling = ceiling_of(await session.get(Organization, project.org_id))
    engine = PolicyEngine(policy)
    calls = engine.max_tool_calls_per_run()
    limits = [
        AgentGuardrailSetting(
            name="tool calls per run",
            value=str(calls) if calls else "no limit",
            level="project",
        ),
        AgentGuardrailSetting(
            name="budget per ticket (size M)",
            value=f"${engine.budget_ticket('M'):g}",
            level="ceiling" if ceiling is not None and ceiling.budgets.ticket_usd else "project",
            locked=ceiling is not None and bool(ceiling.budgets.ticket_usd),
        ),
    ]
    return AgentGuardrails(
        rules=_rules(levels),
        defaults=_defaults(levels),
        content=_content(policy, ceiling, agent_content(spec)),
        limits=limits,
    )
