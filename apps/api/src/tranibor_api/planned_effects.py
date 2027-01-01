# SPDX-License-Identifier: Apache-2.0
"""Planned effects (ADR 0302): an effect that is worked out when its action is PROPOSED, not when it plays.

A workflow says what it wants ("deploy the project's applications"); what that means is only known by
reading a system: which revision, which resources. An extension declares such an effect with
`declare_planned_effect(name, plan)`. When an action that carries one is proposed, its `plan` reads what it
needs and returns the concrete effects (`connector.call`, with every argument written) and a summary. The
action stores THOSE effects, so:

- the approver reads what will run, not what asked for it, and what runs is what they read: a revision
  committed between the approval and the run is not in it;
- the policy, the journal, the retries and the idempotency are the concrete effects' own: a planned effect
  adds no way to write.

A plan reads through `call_unattended`: an operation the project's policy lets the platform call without a
person, and no other. A plan that cannot be made raises `EffectRefused`: nothing is proposed."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, NoReturn

from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import Action, Project
from .effects import (
    AS_WRITTEN,
    EffectContext,
    EffectInDoubt,
    EffectRefused,
    call_of_operation,
    chosen_of,
    declare_effect,
    refuse_beyond_a_personal_app,
    render,
)

#: The most effects an action holds (the contract's `maxItems`), and the longest justification.
MAX_EFFECTS = 50
MAX_JUSTIFICATION = 4000


@dataclass(frozen=True)
class Plan:
    """What a planned effect comes down to: the effects that will run, and what an approver reads."""

    effects: list[dict[str, Any]]
    #: Markdown, added to the action's justification.
    summary: str = ""


#: `plan(context, params)`: the context's action is the one being proposed, not stored yet; `params` is the
#: effect's `with`, rendered.
Planner = Callable[[EffectContext, dict[str, Any]], Awaitable[Plan]]

_PLANNERS: dict[str, Planner] = {}


async def _never_played(_ctx: EffectContext, _params: dict[str, Any]) -> NoReturn:
    raise EffectRefused("a planned effect is replaced by what it plans when its action is proposed")


def declare_planned_effect(name: str, plan: Planner) -> None:
    """Called by an extension when it loads. The same plan declared again passes; another one does not."""
    if name in _PLANNERS and _PLANNERS[name] is not plan:
        raise ValueError(f"planned effect already declared: {name}")
    declare_effect(name, _never_played)
    _PLANNERS[name] = plan


def is_planned(name: str) -> bool:
    return name in _PLANNERS


async def call_unattended(
    ctx: EffectContext, connector: str, operation: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    """An operation called by the platform with nobody's approval, to make a plan or judge a guarantee: only
    one the project's policy allows, as an agent's call of it would be. Everything else that bounds an
    effect's call holds (the argument schema, the egress allowlist, the network bounds)."""
    import httpx
    from tranibor_adapters.errors import AdapterError
    from tranibor_adapters.mcp import McpError

    from .services.connectors import policy_for_call

    policy, _why = await policy_for_call(
        ctx.session, ctx.project, connector, operation, arguments, chosen=chosen_of(ctx)
    )
    if policy == "forbidden":
        raise EffectRefused(f"{connector}/{operation} is forbidden to this project, or unknown")
    if policy != "allowed":
        raise EffectRefused(
            f"{connector}/{operation} needs an approval in this project: the platform calls it on its own "
            "only where the policy allows it"
        )
    try:
        return await call_of_operation(ctx, connector, operation, arguments)
    except EffectInDoubt as doubt:
        raise EffectRefused(str(doubt)) from doubt
    except (AdapterError, McpError, httpx.HTTPError) as failure:
        # What an effect would retry: here nothing was written, and whoever asked says why and asks again.
        raise EffectRefused(f"{connector}/{operation}: {failure or type(failure).__name__}") from failure


async def expand(
    session: AsyncSession, project: Project, action: Action, effects: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], str]:
    """The action's effects, each planned one replaced by what it plans, and the plans' summaries."""
    concrete: list[dict[str, Any]] = []
    summaries: list[str] = []
    for spec in effects:
        name = str(spec.get("effect"))
        undone_by = str((spec.get("compensate") or {}).get("effect") or "")
        if is_planned(undone_by):
            raise EffectRefused(f"{undone_by} cannot compensate an effect: it is planned, not played")
        if not is_planned(name):
            concrete.append(spec)
            continue
        if undone_by:
            raise EffectRefused(f"{name} takes no `compensate`: its plan says what undoes each call")
        # Rendered with the action's parameters only: the plan is made before any effect has a result.
        params = dict(render(dict(spec.get("with") or {}), {"params": action.params or {}}))
        refuse_beyond_a_personal_app(project, name)
        plan = await _PLANNERS[name](EffectContext(session=session, action=action, project=project), params)
        # A call's arguments are written, some of them read from a system: none is filled in as a template.
        concrete.extend(
            {**call, AS_WRITTEN: True} if call.get("effect") == "connector.call" else call
            for call in plan.effects
        )
        if plan.summary:
            summaries.append(plan.summary)
    if not concrete:
        raise EffectRefused("the plan holds no effect: there is nothing to do")
    if len(concrete) > MAX_EFFECTS:
        raise EffectRefused(
            f"the plan holds {len(concrete)} effects, more than the {MAX_EFFECTS} of an action"
        )
    return concrete, "\n\n".join(summaries)


def justified(justification: str | None, summary: str) -> str | None:
    """The action's justification with the plan after it, within the longest an action holds. The plan is
    what is cut, and it says so: what the workflow's author wrote stays whole."""
    if not summary:
        return justification
    text = f"{justification}\n\n{summary}" if justification else summary
    if len(text) <= MAX_JUSTIFICATION:
        return text
    cut = "\n\n… (the plan is longer: read the effects)"
    return text[: MAX_JUSTIFICATION - len(cut)] + cut
