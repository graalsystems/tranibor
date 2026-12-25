# SPDX-License-Identifier: Apache-2.0
"""What the data policy would refuse, before anything is refused (ADR 0351 §10, S106-15).

One row per (project, agent) of every live project, one per distinct model the agent's runs can be given; one
per project that has no agent; one per use that is not an agent's (`embed`, `decide`, `distill`, `route`,
`eval`). The verdicts are computed in EVERY mode, `off` included: the report is read before a mode is chosen.

- An agent's row is `refused` in `enforce` and `would_refuse` otherwise; the sentence is the one the check
  gives (`data_classes.refusal`).
- A use outside an agent is `would_refuse` in every mode, never `refused`: the platform's own functions are
  not enforced in this stream, and the row says so.

Reads only: no event, no write. The model of an agent is resolved by `agent_reach.model_with`, the function
`GET …/agents/{slug}/access` answers its `model` with (a gateway-less read of the same resolver a run uses),
once per size when the agent follows `profile:by_size`.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from sqlalchemy import not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import data_classes as rules_of
from tranibor_core.data_classes import DATA_CLASSES, ModelFacts
from tranibor_core.models import BY_SIZE, BY_SIZE_MAP, DECISION_ALIAS

from ..config import get_settings
from ..db.models import (
    Agent,
    AgentVersion,
    KnowledgeBase,
    ModelCatalogueRow,
    Organization,
    Project,
    ProjectAgent,
)
from ..knowledge.access import PERSONAL as PERSONAL_BASE
from ..logging import get_logger
from ..schemas.agents import AgentOverrides, AgentSpec
from . import data_classes as classes
from . import data_policy
from .agent_reach import access_resolver, model_with
from .agent_releases import served
from .agents import effective
from .data_reach import Reach, project_reach, reach_of
from .model_catalogue import model_facts
from .spaces import PERSONAL_PREFIX, listed

logger = get_logger(__name__)

#: The most rows a report carries. A cut report says so (`truncated`) and is logged.
MAX_ROWS = 2000
NOT_ENFORCED = "This usage is reported, not refused."
NO_AGENT = "This project has no agent: nothing in it calls a model."

#: The non-agent uses, in the order they are listed.
USAGES: tuple[str, ...] = ("embed", "rerank", "decide", "distill", "route", "eval")
#: The uses that read the organisation's knowledge: they see the highest class of its bases.
READS_KNOWLEDGE = frozenset({"embed", "rerank", "distill"})

#: The uses a base's class refuses in every mode, because the platform works without them (ADR 0381).
REFUSES = frozenset({"rerank"})
REFUSED_ALONE = "A search of that knowledge base is answered without this model."


def _row(
    *,
    subject: str,
    kind: str,
    project: str | None,
    reach: Reach,
    model: str | None,
    verdict: str,
    message: str,
) -> dict[str, Any]:
    return {
        "subject": subject,
        "subject_kind": kind,
        "project": project,
        "data_class": reach.data_class,
        "raised_by": reach.raised_by if reach.raised_by_kind != "default" else None,
        "model": model,
        "verdict": verdict,
        "message": message,
    }


class _Models:
    """The catalogue's rows and the policy, read once for the whole report."""

    def __init__(self, rows: dict[str, ModelCatalogueRow], policy: dict[str, Any]) -> None:
        self.rows = rows
        self.policy = policy

    def sentence(self, model: str, reach: Reach) -> str | None:
        """The refusal sentence for `model` on what `reach` brings in, or None when it may see it. A model
        with no row has no facts: an unknown fact satisfies no condition (ADR 0324)."""
        row = self.rows.get(model)
        facts = (
            replace(model_facts(row), model_name=model) if row is not None else ModelFacts(model_name=model)
        )
        return rules_of.refusal(facts, reach.data_class, reach.raised_by, self.policy["rules"])


def _admitted(model: str, reach: Reach) -> str:
    return f"the model `{model}` may see {reach.data_class} data: it is admitted by the rules of that class."


async def _models_of(session: AsyncSession, resolver: Any, spec: AgentSpec, project: Project) -> list[str]:
    """The distinct models a run of this version can be given in `project`: one, or one per size when it
    follows `profile:by_size`. A name the resolver refuses is reported as asked."""
    sizes = list(BY_SIZE_MAP) if (spec.model or BY_SIZE) == BY_SIZE else ["M"]
    found: list[str] = []
    for size in sizes:
        got = model_with(resolver, spec, project, size)
        name = got.resolved or got.requested
        if name not in found:
            found.append(name)
    return found


async def _served_spec(
    session: AsyncSession, agent: Agent, pin: ProjectAgent
) -> tuple[int, AgentSpec] | None:
    """The version a project's pin serves (what the project's agents list shows) and its effective spec."""
    version, _, _ = served(agent, pin=pin, project_channel="stable", work_item_id=None)
    query = select(AgentVersion).where(AgentVersion.agent_id == agent.id)
    query = (
        query.where(AgentVersion.version == version)
        if version is not None
        else query.order_by(AgentVersion.version.desc()).limit(1)
    )
    row = (await session.execute(query)).scalars().first()
    if row is None:
        return None
    spec = AgentSpec.model_validate(row.spec)
    return row.version, effective(spec, AgentOverrides.model_validate(pin.overrides or {}))


async def _agent_rows(
    session: AsyncSession,
    organisation: Organization,
    project: Project,
    pins: list[tuple[ProjectAgent, Agent]],
    models: _Models,
    resolver: Any,
    enforced: bool,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for pin, agent in pins:
        found = await _served_spec(session, agent, pin)
        if found is None:
            continue
        version, spec = found
        reach = await reach_of(session, organisation, project, agent, version=version, spec=spec)
        for model in await _models_of(session, resolver, spec, project):
            sentence = models.sentence(model, reach)
            rows.append(
                _row(
                    subject=agent.display_name or agent.slug,
                    kind="agent",
                    project=project.slug,
                    reach=reach,
                    model=model,
                    verdict="allowed" if sentence is None else ("refused" if enforced else "would_refuse"),
                    message=_admitted(model, reach) if sentence is None else sentence,
                )
            )
    return rows


def _usage_models(settings: Any) -> dict[str, str]:
    from ..knowledge.distill import distiller_model
    from ..knowledge.embeddings import embedding_model
    from .conversation_player import judge_model_of

    return {
        "embed": embedding_model(settings),
        "distill": distiller_model(settings),
        "eval": judge_model_of(settings),
        "decide": DECISION_ALIAS,
    }


async def _usage_rows(
    session: AsyncSession, organisation: Organization, models: _Models, default: str
) -> list[dict[str, Any]]:
    from .llm_routing import _model_for

    settings = get_settings()
    named = _usage_models(settings)
    named["route"] = (await _model_for(session, organisation.id, settings)).name
    if settings.knowledge_rerank_model:
        named["rerank"] = settings.knowledge_rerank_model
    bases = (
        (
            await session.execute(
                # A person's base, and a base made in a member's space, are that person's (ADRs 0237 and
                # 0348 §3): the report neither names them nor counts them.
                select(KnowledgeBase).where(
                    KnowledgeBase.org_id == organisation.id,
                    KnowledgeBase.kind != PERSONAL_BASE,
                    or_(
                        KnowledgeBase.owner_project.is_(None),
                        not_(KnowledgeBase.owner_project.startswith(PERSONAL_PREFIX, autoescape=True)),
                    ),
                )
            )
        )
        .scalars()
        .all()
    )
    top = Reach(default, None, "default")
    for base in sorted(bases, key=lambda b: b.slug):
        klass, where = classes.knowledge_base_class(base, default)
        if DATA_CLASSES.index(klass) > DATA_CLASSES.index(top.data_class):
            what = "the restricted knowledge base" if where == classes.RESTRICTED else "the knowledge base"
            top = Reach(klass, f"{what} `{base.slug}`", "knowledge_base")
    rows: list[dict[str, Any]] = []
    for usage in (usage for usage in USAGES if usage in named):
        refuses = usage in REFUSES
        reach = top if usage in READS_KNOWLEDGE else Reach(default, None, "default")
        sentence = models.sentence(named[usage], reach)
        rows.append(
            _row(
                subject=usage,
                kind="usage",
                project=None,
                reach=reach,
                model=named[usage],
                verdict="allowed" if sentence is None else ("refused" if refuses else "would_refuse"),
                message=_admitted(named[usage], reach)
                if sentence is None
                else f"{sentence} {REFUSED_ALONE if refuses else NOT_ENFORCED}",
            )
        )
    return rows


def _order(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row["verdict"] == "allowed",
        row["project"] is None,
        row["project"] or "",
        row["subject"],
        row["model"] or "",
    )


async def report(session: AsyncSession, organisation: Organization) -> dict[str, Any]:
    """`{"mode", "rows", "truncated"}` for the organisation: see the module's text. Reads only."""
    policy = data_policy.load_policy(organisation)
    catalogue = {
        row.model_name: row
        for row in (
            await session.execute(
                select(ModelCatalogueRow).where(ModelCatalogueRow.org_id == organisation.id)
            )
        ).scalars()
    }
    models = _Models(catalogue, policy)
    default = classes.default_class(organisation.settings)
    enforced = policy["mode"] == "enforce"
    rows = await _usage_rows(session, organisation, models, default)

    projects = (
        (
            await session.execute(
                select(Project)
                # A member's space is theirs (ADR 0348 §3): its agents and pins are not the report's.
                .where(Project.org_id == organisation.id, Project.status != "archived", listed())
                .order_by(Project.slug)
            )
        )
        .scalars()
        .all()
    )
    pins: dict[str, list[tuple[ProjectAgent, Agent]]] = {}
    for pin, agent in (
        await session.execute(
            select(ProjectAgent, Agent)
            .join(Agent, Agent.id == ProjectAgent.agent_id)
            .where(ProjectAgent.org_id == organisation.id)
            .order_by(Agent.slug)
        )
    ).all():
        pins.setdefault(pin.project_id, []).append((pin, agent))
    resolver = await access_resolver(session, organisation.id)
    cut = False
    for project in projects:
        if len(rows) >= MAX_ROWS:
            cut = True
            break
        if project.id in pins:
            rows.extend(
                await _agent_rows(
                    session, organisation, project, pins[project.id], models, resolver, enforced
                )
            )
        else:
            floor = project_reach(organisation, project)
            rows.append(
                _row(
                    subject=project.slug,
                    kind="project",
                    project=project.slug,
                    reach=floor,
                    model=None,
                    verdict="allowed",
                    message=NO_AGENT,
                )
            )
    truncated = cut or len(rows) > MAX_ROWS
    if truncated:
        logger.warning("data_policy_report_cut", organisation=organisation.slug, limit=MAX_ROWS)
        rows = sorted(rows, key=_order)[:MAX_ROWS]
    return {"mode": policy["mode"], "rows": sorted(rows, key=_order), "truncated": truncated}
