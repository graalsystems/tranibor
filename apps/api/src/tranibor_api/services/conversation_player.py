# SPDX-License-Identifier: Apache-2.0
"""The default `SuitePlayer`: a conversation suite played on the platform's model gateway (S63-17, ADR 0140).

An installed assistant's suites must not be a hole in production: without a registered player the gate used
to add no check. This player is what runs when none is registered. It plays each case of a suite through
the real conversation machinery (the prompt loop, `tranibor_core.conversation_evals.play_case`) on the
version's own instructions and model, the tools answering from the sources' fakes the suite declares
(`tool_results`), then scores the rubric of every case that passed its assertions with the judge model
(`tranibor_core.conversation_judge`). Both go through the gateway, the same path the platform's other
side calls take (`/chat/completions` with the deployment's key): no provider SDK.

When it cannot play (no gateway key, or an organisation that brings its own gateway, on which the
deployment's key is no good) it raises `CannotPlayError` and the promotion is refused with the
reason, unless the
deployment opted out with `conversation_suites_require_model = false`.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.conversation_evals import SuiteResult, loop_tools, play_suite, tools_named
from tranibor_core.conversation_judge import judge_with
from tranibor_core.prompt_loop import Complete, LoopTool

from ..config import Settings, get_settings
from ..db.models import Agent, AgentVersion, AssistantInstallation
from ..db.session import outside_the_transaction
from ..schemas import AgentSpec
from . import conversation_documents
from .gateway import org_brings_its_gateway
from .usable_skills import Usable

TIMEOUT_SECONDS = 120.0


class CannotPlayError(Exception):
    """The suite cannot be played on this deployment; the message is the reason the promotion shows."""


class ModelRefusedError(Exception):
    """The gateway refused or failed a model call."""


def judge_model_of(settings: Settings) -> str:
    """The judge's model: the setting, else the deployment's `strong` or `standard` profile."""
    profiles = settings.default_model_profiles
    return (
        settings.conversation_judge_model
        or profiles.get("strong")
        or profiles.get("standard")
        or "platform/standard"
    )


def player_model_of(spec: AgentSpec, settings: Settings) -> str:
    """The model the version answers on: its own, unless it names a profile; then the deployment's."""
    if spec.model and not spec.model.startswith("profile:"):
        return spec.model
    return settings.default_model_profiles.get("standard") or "platform/standard"


def gateway_complete(
    base_url: str, key: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> Complete:
    """One chat completion on the gateway, not streamed; a refusal raises `ModelRefusedError`."""

    async def complete(body: dict[str, Any]) -> dict[str, Any]:
        async with httpx.AsyncClient(transport=transport, timeout=TIMEOUT_SECONDS) as http:
            reply = await http.post(
                f"{base_url.rstrip('/')}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {key}"},
            )
        if reply.status_code != 200:
            raise ModelRefusedError(f"the gateway answered {reply.status_code}: {reply.text[:200]}")
        parsed = reply.json()
        if not isinstance(parsed, dict):
            raise ModelRefusedError("the gateway answered something that is not a completion")
        return parsed

    return complete


#: Where a played case may deliver an application: the chat lists the person's projects, a case has none.
EVAL_CATALOGUE = "- project `apps`, workflow `dev-feature` (a feature, delivered as a pull request)"
#: The skills a played case may use (S109-12): the chat lists the person's, a case has none.
EVAL_SKILLS = (
    Usable(
        id="skl_eval_notes",
        name="release-notes-style",
        description="Use it whenever you write or review release notes.",
        scope="org",
        project=None,
        version=3,
        digest="",
    ),
    Usable(
        id="skl_eval_expenses",
        name="expense-check",
        description="Use it to check an expense claim against the rules.",
        scope="personal",
        project=None,
        version=1,
        digest="",
    ),
)


def suite_tools(suite: dict[str, Any], tasks: Sequence[dict[str, Any]] = ()) -> list[LoopTool]:
    """The tools a suite's cases name, offered to the model: `write_artifact`, `edit_artifact` and
    `write_records` with the definition the chat gives them (S97-02), so that a case measures the artifact Ask
    would write, `propose_application` with its own (S97-10) over one project of the case's, and `run_task`
    with the one a discussion gives it over the assistant's on-demand `tasks` (S63-163: offered as a tool that
    takes any arguments, the model sent a make's inputs at the top level, which no discussion would let it),
    and `use_skill` with the one a discussion gives it, over `EVAL_SKILLS` (S109-12); every other tool answers
    from the case's `tool_results`.

    A case states no organisation, so it is played as one that turned `artifacts.records` on (S97-09j): the
    chat's definitions there (`conversation_documents.TOOLS`), where `write_artifact` teaches the records
    manifest and the page library, which the records cases of the corpus (C05, C06, C15) measure."""
    from .conversation_applications import PROPOSE_APPLICATION, application_tool

    names = sorted({tool for case in suite.get("cases") or [] for _, tool in tools_named(case)})
    from .conversation_skills import USE_SKILL, skill_tool
    from .conversation_tasks import TOOL, task_tool

    definitions = {**conversation_documents.TOOLS, PROPOSE_APPLICATION: application_tool(EVAL_CATALOGUE)}
    definitions[USE_SKILL] = skill_tool(EVAL_SKILLS)
    if tasks:
        definitions[TOOL] = task_tool(tasks)
    return loop_tools(names, definitions)


async def _spec_of(session: AsyncSession, agent: Agent, version: int) -> AgentSpec:
    row = (
        await session.execute(
            select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == version)
        )
    ).scalar_one_or_none()
    if row is None:
        raise CannotPlayError(f"agent `{agent.slug}` has no version {version}")
    return AgentSpec.model_validate(row.spec)


async def default_player(
    session: AsyncSession,
    row: AssistantInstallation,
    name: str,
    suite: dict[str, Any],
    agent: Agent,
    version: int,
) -> SuiteResult | None:
    """Plays `suite` on the gateway for `version` of `agent`, or raises `CannotPlayError`."""
    from .agent_sessions import _OVERRIDES

    settings = get_settings()
    if not settings.gateway_master_key:
        raise CannotPlayError("no model is configured: the gateway has no key, so the suite cannot be played")
    if await org_brings_its_gateway(session, agent.org_id):
        raise CannotPlayError("the organisation brings its own gateway, which the platform has no key for")
    from .conversation_tasks import on_demand_tasks

    spec = await _spec_of(session, agent, version)
    tasks = await on_demand_tasks(session, row)
    transport = _OVERRIDES.get("transport")
    complete = gateway_complete(settings.gateway_url, settings.gateway_master_key, transport=transport)
    model = player_model_of(spec, settings)
    # The reads are done: a session its owner lets go (a check deferred past a plugin upgrade, ADR 0355)
    # holds no transaction while the model plays the suite.
    async with outside_the_transaction(session):
        return await play_suite(
            suite,
            instructions=spec.instructions,
            tools=suite_tools(suite, tasks),
            complete_for=lambda case: complete,
            judge=judge_with(complete, judge_model_of(settings)),
            model=model,
        )
