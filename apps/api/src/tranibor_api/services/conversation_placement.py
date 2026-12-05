# SPDX-License-Identifier: Apache-2.0
"""Where a conversation's turns run, decided once when it opens (S89-34, ADR 0262 §11, ADR 0264 §10).

A conversation is placed `platform` (its turns reach the organisation's gateway, as ever) or
`personal_runner` (each turn is offered to its opener's own runner and runs on their subscription). The
choice is recorded on the row and kept for its whole life; a conversation with no value, opened before it was
recorded, reads as `platform`.

It reads what a run's placement reads, the effective `sandbox.personal_runner` of the opener's personal space
(`tranibor_core.placement.effective_runner_policy`, whose posture defaults make a personal installation
`required` and `subscription`), and never downgrades:

- `never`: `platform`;
- `required`: `personal_runner`, or a refusal that names the field. A policy that does not list
  `subscription`, an agent a runner cannot serve (a hosted agent, a voice agent, a JSON one) or a model
  the provider does not serve is refused, never given to the platform;
- `preferred`: `personal_runner` when the opener's runner is online and `active` (as a run's placement
  requires) and the agent fits it, else `platform`.

A `required` conversation is not refused for want of a runner (none, revoked or offline): that is S89-37's
`runner_offline`, when its first turn is offered; a run's placement refuses it earlier.

Opening a runner-placed conversation asks no gateway and resolves its model to the provider's own id
(`SubscriptionResolver`, ADR 0264 §3). Its turns are S89-37's: until then `refuse_platform_turn` stops one
rather than send it to the gateway.
"""

from __future__ import annotations

from typing import Any, Final, Literal

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import ProjectConfig
from tranibor_contracts.enums import OutpostStatus, SubscriptionProvider
from tranibor_core import ModelResolutionError
from tranibor_core.models import ResolvedModel, SubscriptionResolver
from tranibor_core.placement import (
    NEVER,
    PREFERRED,
    REQUIRED,
    effective_runner_policy,
)

from ..db.models import AgentSessionRecord, Project
from ..errors import ApiError, unprocessable

PLATFORM: Final = "platform"
PERSONAL_RUNNER: Final = "personal_runner"
PLACEMENTS: Final = (PLATFORM, PERSONAL_RUNNER)

#: The only provider a conversation on a runner is served by in phase A (ADR 0264 §12).
PROVIDER: Final = SubscriptionProvider.ANTHROPIC


def placement_of(record: AgentSessionRecord) -> Literal["platform", "personal_runner"]:
    """Where the conversation's turns run; `platform` for a row with none recorded."""
    return PERSONAL_RUNNER if record.placement == PERSONAL_RUNNER else PLATFORM


def on_a_runner(record: AgentSessionRecord) -> bool:
    return placement_of(record) == PERSONAL_RUNNER


def not_for_a_runner(spec: Any) -> list[tuple[list[str], str]]:
    """What keeps an agent's conversation off a person's runner, each with the field that asks it: a hosted
    or a voice runtime (the vendor's CLI answers a prompt agent's text only) and a JSON answer (the CLI is
    not asked for a response format)."""
    runtime = getattr(spec, "runtime", None)
    kind = getattr(runtime, "kind", None)
    found: list[tuple[list[str], str]] = []
    if kind != "prompt":
        found.append(
            (
                ["agent", "runtime", "kind"],
                f"`runtime.kind` is `{kind or 'none'}`: on a person's runner only a prompt agent holds a "
                "conversation (a hosted agent runs in a pod of the platform's, a voice one on `/realtime`)",
            )
        )
    if runtime is not None and getattr(runtime, "response_format", "text") != "text":
        found.append(
            (
                ["agent", "runtime", "response_format"],
                f"`runtime.response_format` is `{runtime.response_format}`: the vendor's CLI on a person's "
                "runner is not asked for a JSON answer",
            )
        )
    return found


def _refused(why: list[tuple[list[str], str]]) -> ApiError:
    detail = "; ".join(message for _, message in why)
    return unprocessable(
        "this conversation would run on its owner's runner (`sandbox.personal_runner.placement`), "
        f"and cannot: {detail}",
        [{"loc": loc, "msg": message} for loc, message in why],
    )


async def decide(
    session: AsyncSession, project: Project, spec: Any, *, environment: str | None, owner_user_id: str
) -> str:
    """`platform` or `personal_runner` for a conversation of `owner_user_id` in `project` (their personal
    space), or a refusal naming the field that stands in the way; see the module."""
    from .definitions import effective_policy
    from .run_placement import runner_of

    policy = effective_runner_policy(
        (await effective_policy(session, project.id)).sandbox.personal_runner, environment
    )
    if policy.placement == NEVER:
        return PLATFORM
    why: list[tuple[list[str], str]] = []
    if "subscription" not in policy.credential:
        why.append(
            (
                ["sandbox", "personal_runner", "credential"],
                "`sandbox.personal_runner.credential` does not list `subscription`: a person's runner takes "
                "subscription turns only (ADR 0262 §9)",
            )
        )
    why += not_for_a_runner(spec)
    if policy.placement == PREFERRED:
        runner = await runner_of(session, project.org_id, owner_user_id)
        fits = runner is not None and runner.online and runner.status == OutpostStatus.ACTIVE.value
        return PERSONAL_RUNNER if not why and fits else PLATFORM
    assert policy.placement == REQUIRED, policy.placement
    if why:
        raise _refused(why)
    return PERSONAL_RUNNER


async def resolve_model(session: AsyncSession, project: Project, spec: Any) -> ResolvedModel:
    """The agent's model as the provider names it, for a conversation on a runner: the same profiles, no
    gateway asked or named (ADR 0264 §3)."""
    from .model_catalogue import load_policy

    resolver = SubscriptionResolver(PROVIDER, catalogue=await load_policy(session, project.org_id))
    config = ProjectConfig.model_validate(project.config or {})
    try:
        return resolver.resolve(spec.model or "profile:by_size", project=config, effort=spec.effort)
    except ModelResolutionError as refusal:
        raise unprocessable(str(refusal), [{"loc": ["agent", "model"], "msg": str(refusal)}]) from refusal


def refuse_platform_turn(record: AgentSessionRecord) -> None:
    """A turn of a runner-placed conversation is offered to its owner's runner (S89-37), never run on the
    platform's gateway: until that story, it is refused as what it is."""
    if on_a_runner(record):
        raise ApiError(
            409,
            "Not served yet",
            f"conversation {record.id} runs on its owner's runner, and a turn is not offered to a runner "
            "yet: it is never run on the platform's gateway instead",
            extra={"code": "runner_turn_not_served"},
        )
