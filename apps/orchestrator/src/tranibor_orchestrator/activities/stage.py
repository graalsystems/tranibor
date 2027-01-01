# SPDX-License-Identifier: Apache-2.0
"""The preparation of an agent step: model, key, context, `StageInput`.

Each function is a Temporal activity; all are idempotent by `run_id`. The launch and the wait
live in `execution`, the outcome in `outcome`, the guard against injection in `injection_guard`;
this module re-exports them, and the interpreter and the tests keep reading them here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import partial
from hashlib import sha256
from typing import Any

import structlog
from temporalio import activity
from temporalio.exceptions import ApplicationError
from tranibor_api.db.models import MemoryIngestionRecord, Run
from tranibor_api.services import (
    persist_event,
    proposed_actions,
    step_settings,
    task_instruction_values,
    unclaimed_owners,
    work_item_messages,
)
from tranibor_api.services.artifacts import producing_runs
from tranibor_api.services.hosted_builds import builds_for
from tranibor_api.services.model_catalogue import load_policy
from tranibor_api.services.receipts import READ, read_by_the_prompt, record
from tranibor_contracts import (
    AgentRef,
    ApiFormat,
    Budget,
    Callbacks,
    ContextPack,
    EventType,
    FindingTypeOffer,
    HostedCall,
    LaunchSpec,
    PlaybookRef,
    ProjectRef,
    StageInput,
    StageRole,
    ToolsRef,
    TransitionRef,
    WorkItemLinks,
    WorkItemRef,
)
from tranibor_core import (
    ModelResolutionError,
    ModelResolver,
    outside,
    telemetry,
)
from tranibor_core.placement import Placement, provider_hosts
from tranibor_core.redaction import REDACTED
from tranibor_core.workspace import write_paths_for

from ..config import get_settings
from ..context_reduction import (
    forced_context,
    forced_tool_scripts,
    resolve_context,
    resolve_tool_scripts,
    stage_input_payload,
    tool_scripts_on_for,
)
from ..org_egress import org_runner_hosts
from .agent_places import (
    NoPlaceYet,
    answered_before,
    forget_the_refused,
    named,
    place_or_wait,
    queued_since,
    shown_of,
    wait_in_line,
)
from .answer_recap import recap_of_the_run_that_asked, with_the_answer
from .base import (
    db,
    declared_artifact_displays,
    load_work_item,
    org_memory,
    project_bundle,
    without_secrets,
)
from .execution import (
    QUEUE_MAX_MINUTES,
    await_run,
    cancel_run,
    runner_environment,
    runtime_class,
    start_run,
)
from .images import named_image
from .injection_guard import guard_against_injection
from .interpretation import settle_finished_runs
from .job import NO_MODEL, prepare_job
from .neighbours import with_neighbours
from .outcome import collect_spend, record_run_outcome
from .placement import StepAsks, hold_the_holder, record_placement, subscription_resolver
from .plan import StagePlan
from .previous_run import DIGESTS_KEY, input_digests, with_previous_run
from .remote import A2A_BACKEND, a2a_runtime, check_remote_agent, remote_budget, remote_call
from .repositories import refuse_unclaimed_owners, scope_urls
from .run_key import reserve_key
from .run_network import admit_network, network_permissions, rule_levels_of, run_network
from .stage_backend import (
    CODE_BACKEND,
    HOSTED_BACKEND,
    PROMPT_BACKEND,
    STEPLESS_RUNTIMES,
    _agent_plan,
    _backend_row,
    _code_runtime,
    _fixed_backend,
    _handed,
    _hosted_call,
    _hosted_image,
    _prompt_call,
    _require_backend_allowed,
    _require_backend_enabled,
    _reviewer_backend,
    model_ref,
)
from .stage_context import MemoryReads, _context_pack, held_inputs
from .stage_findings import offered_finding_types
from .stage_gates import checks_unread, gate_rules
from .stage_placement import _callback_url, place_stage
from .stage_playbook import _body_with_its_reporter, _render_playbook_text  # noqa: F401 - re-exported
from .stage_refusals import (
    _admettre,
    _daily_budget,
    _key_budget,
    _refuse_on_budget,  # noqa: F401 - the tests import it from here
    _require_llm_guard,
    _reservation_floor,  # noqa: F401 - the tests import it from here
    _reserved_budget,
    _run_id,
    _stage_budget,
    _stage_cap,
)
from .stage_scope import _clones, _scope_section, _workspace_and_scope, with_diff_bound
from .stage_tools import (
    MEMORY_DISABLED,
    ResolvedMemories,
    _agent_skills,
    _gateway_catalogue,
    _journal_run_notes,
    _journal_skipped_memories,  # noqa: F401 - the tests import it from here
    _knowledge_of_agent,
    _mcp_servers,
    _memory_bindings,
    _skill_exists,
    production_indicator_sources,
)
from .stage_triage import with_open_items

__all__ = [
    "CODE_BACKEND",
    "HOSTED_BACKEND",
    "MEMORY_DISABLED",
    "PROMPT_BACKEND",
    "QUEUE_MAX_MINUTES",
    "STEPLESS_RUNTIMES",
    "ResolvedMemories",
    "StagePlan",
    "_backend_row",
    "_hosted_call",
    "_hosted_image",
    "_skill_exists",
    "await_run",
    "cancel_run",
    "collect_spend",
    "prepare_stage",
    "production_indicator_sources",
    "record_run_outcome",
    "runner_environment",
    "runtime_class",
    "start_run",
]


logger = structlog.get_logger("choregos.stage")


@activity.defn(name="prepare_stage")
async def prepare_stage(plan_data: dict[str, Any]) -> dict[str, Any]:
    """Resolves the model, reserves the key's cap, builds the context pack and the `StageInput`.

    One activity for all the preparation: the `run_id` makes it replayable. The gateway key is
    minted by `start_run`, for the run's Secret only (#523). A run placed on its work owner's own
    subscription reserves nothing and gets no key (ADR 0264 §3).

    A run beyond its organisation's limit of agents at work is not prepared: nothing of it stays, its
    row says it waits, and the answer is `waiting` (ADR 0379; the workflow asks again, `ask_for_a_place`).
    """
    plan = StagePlan(**plan_data)
    try:
        prepared = await _prepared(plan)
    except NoPlaceYet as full:
        return await wait_in_line(plan, _run_id(plan), full)
    except ApplicationError as refusal:
        if refusal.non_retryable:
            await forget_the_refused(_run_id(plan))
        raise
    if prepared.get("refused"):
        await forget_the_refused(_run_id(plan))
    return prepared


async def _prepared(plan: StagePlan) -> dict[str, Any]:
    """`prepare_stage`, in one transaction: whatever stops it leaves nothing prepared."""
    settings = get_settings()
    async with db() as session:
        bundle = await project_bundle(session, plan.project_id)
        item = await load_work_item(session, plan.work_item_id)
        structlog.contextvars.bind_contextvars(
            project=bundle.slug, work_item=item.tracker_key, stage=plan.role
        )
        run_id = _run_id(plan)

        existing = await session.get(Run, run_id)
        if (settled := answered_before(existing, run_id)) is not None:
            return settled

        if plan.job is not None:  # a deterministic step (ADR 0056): no model, no key, no prompt
            return await prepare_job(session, bundle, item, plan, run_id, existing, settings, _admettre)

        engine = bundle.engine
        if (refused := await _stage_cap(session, bundle, item, run_id, plan)) is not None:
            return refused
        # An agent of the registry (ADR 0033): its effective version (the project's pin, overrides
        # applied) sets model, backend, limits and budget, and its instructions replace the
        # playbook. A revoked, suspended or expired agent does not start.
        # A trial (S32-03) runs a draft version, unpublished, in the agent's place: no daily budget
        # of a registry agent applies to it, its own cap does (below). The agent's daily budget is asked
        # once the run is placed (below).
        agent = _trial_agent(plan) or await _plan_agent(session, bundle, plan)
        # ADR 0070: an agent that needs a host its project or the organisation does not allow does
        # not start — before any key is reserved or minted. What the organisation opened for its
        # runners (S39-22d) joins the run as implied hosts; every deny list still wins.
        # The workspace the agent declares (ADR 0119): `none` clones nothing and opens no repository
        # host, `read` clones what it cannot change, `write` (the default) is today's run.
        # The work item's scope (ADR 0275 §1), its lead first, the target of ADR 0124: refused here,
        # before any budget, when it names one the project does not serve — unless the stage clones
        # nothing, and so needs none. Every member's host is the run's (ADR 0275 §8).
        workspace, members = _workspace_and_scope(bundle, item, agent)
        admit_network(
            bundle,
            agent,
            settings,
            org_hosts := await org_runner_hosts(session, bundle.project.org_id),
            with_repo=workspace != "none",
            repo_url=members[0].repo.url if members else None,
            repo_urls=scope_urls(members),
        )
        if agent is not None:
            plan = _agent_plan(plan, agent.spec)
        # The runtime that carries the step, if not an ACP agent; refused here, before any budget is
        # reserved, a hosted image without a digest or a build not ready (ADR 0080), and a scope of an
        # owner the organisation did not claim (ADR 0275 §8).
        code_runtime, remote_runtime, hosted = await _runtimes(session, bundle, agent, workspace, members)
        # Placement first, before the model and the money (ADR 0262 §7): on which backend (ADR 0305), where
        # the run executes, on which credential, for whom; refused, never downgraded, when its work owner's
        # runner cannot take it, a deny list that covers its provider's host included (ADR 0264 §9).
        backend, placement = await place_stage(
            session,
            bundle,
            item,
            plan,
            agent,
            StepAsks(remote=remote_runtime is not None, hosted=hosted is not None),
            settings=settings,
            catalogue=await load_policy(session, bundle.project.org_id, project=bundle.project.slug),
        )
        # An agent's daily and monthly budgets are what its runs spend on the organisation's gateway: a run
        # on its work owner's own subscription spends none of it, and no USD cap bounds it (ADR 0264 §7).
        if agent is not None and plan.trial_spec is None and not placement.subscription:
            await _daily_budget(session, bundle, agent)
        # Before any budget is reserved: a remote agent the project cannot reach, or whose
        # credential is gone, never gets a reservation or a pod (ADR 0062).
        await check_remote_agent(
            session,
            bundle,
            remote_runtime,
            agent_net=agent.spec.network if agent is not None else None,
            deny=run_network(bundle, None, settings).deny,
            org_hosts=org_hosts,
        )
        # Before any budget is reserved: an image the operator did not name never reaches a pod.
        agent_image = named_image(settings, "agent", code_runtime.image) if code_runtime else None
        resolver = await _model_resolver(session, bundle, settings, placement)
        if remote_runtime is not None:
            # A remote agent brings its own model: nothing to resolve, no model catalogue to consult
            # (S39-07), no gateway key (ADR 0062).
            backend = A2A_BACKEND
            resolved = None
            budget, reserved_usd = remote_budget(remote_runtime, plan.max_minutes)
        else:
            # A runtime fixes its backend: the cross-backend review swaps only coding agents. A run on a
            # person's subscription is their vendor's CLI, which no review swaps.
            if (
                not _fixed_backend(agent)
                and not placement.subscription
                and plan.role == str(StageRole.REVIEW)
                and engine.cross_backend_review()
            ):
                backend = await _reviewer_backend(session, bundle, item, backend, resolver, plan)
            # S42-07c: the platform administrator's switch (`PUT /platform/backends`) is applied
            # here, at stage start, before any budget, key or pod. A stage already running is not
            # touched. A runtime fixes its own backend (`code`): the switch does not concern it.
            resolved = await _resolve_on_enabled_backend(
                session, agent, resolver, plan, bundle, item, backend
            )
            if code_runtime is not None:
                resolved.api_format = ApiFormat(code_runtime.api_format)
            budget = _stage_budget(engine, plan, item, resolved)
            reserved_usd = budget.usd
        if plan.trial_budget_usd is not None:
            # A trial's cap only tightens: the gateway key is minted at this amount (S32-03).
            budget = Budget(
                usd=min(budget.usd, plan.trial_budget_usd),
                max_turns=budget.max_turns,
                max_minutes=budget.max_minutes,
            )
            reserved_usd = min(reserved_usd, plan.trial_budget_usd)
        # What the extensions' admissions refuse (ADR 0027), asked before any key; a subscription's run spends
        # nothing of the organisation's (ADR 0264 §3).
        spends = 0.0 if placement.subscription else reserved_usd
        admit = partial(
            _admettre, bundle, item, run_id, plan, backend, spends, credential=placement.credential.value
        )
        # Beyond its organisation's limit of agents at work, the run waits (ADR 0379): here, where nothing is
        # reserved yet.
        shown = shown_of(plan, agent, backend, resolved)
        place = await place_or_wait(session, bundle, item, run_id, existing, placement, shown, admit)
        # A run on its work owner's own subscription (ADR 0264 §3, §7): the organisation pays nothing for
        # it, so nothing is reserved, no USD cap is asked (the work item's, the project's day, the
        # organisation's month) and `start_run` mints no key. Its budget keeps the stage's figure the
        # contract requires (`usd > 0`), from which nothing reserves or mints: its turns and minutes are what
        # bound it.
        if not placement.subscription:
            reserved = await _reserved_budget(
                session,
                bundle,
                item,
                plan,
                agent,
                budget,
                reserved_usd,
                remote=remote_runtime is not None,
                resolved=resolved,
            )
            if not isinstance(reserved, Budget):
                return reserved
            budget = reserved

        await admit()

        # The key itself is minted by `start_run`, which hands it to the run's Secret: no row and
        # no Temporal payload ever holds it (#523). Its cap is reserved here, where the budget
        # is decided, so that another run cannot take it in between; `start_run` turns this row
        # into the key's. Replayable: the row is found again by its run (ADR 0008).
        # A remote agent mints none, but the reservation row is what holds its declared cost against
        # the ticket and the day, and `release_run_key` closes it like any other.
        if not placement.subscription:
            await reserve_key(
                session, bundle, run_id, _key_budget(budget, reserved_usd, remote=remote_runtime is not None)
            )

        resolved_memories, context_pack = await _memories_and_pack(
            session, bundle, item, plan, agent, remote=remote_runtime is not None, workspace=workspace
        )
        said = await guard_against_injection(session, bundle, item, run_id, plan, context_pack, agent)
        # A task run of an assistant's installation (ADR 0137) renders its `config` and its subscriber's
        # `preferences`, never the publication samples (#1784).
        # The finding types its workflow declares, told to the agent with the others (ADR 0217, amended).
        finding_types = await offered_finding_types(session, item)
        playbook_prompt = _render_playbook(
            plan,
            bundle,
            item,
            context_pack,
            agent,
            await task_instruction_values(session, item) if agent else None,
            finding_types,
            await step_settings.settings_for_steps(session, bundle.project),
        )
        playbook_ref, shown_prompt = await _ref_and_shown_prompt(
            session, item, plan, agent, run_id, playbook_prompt
        )
        # A `read` agent writes no repository file: its scope matches only its deliverables (ADR 0119).
        allowed_paths = write_paths_for(workspace, list(item.allowed_paths or []))
        delivery, repo = _scope_section(
            bundle, item, plan, workspace, members, remote=remote_runtime is not None, hosted=hosted
        )
        earlier, delivery = await with_previous_run(  # diff bound for the size; the previous run (ADR 0329)
            session,
            Run,
            item,
            run_id,
            plan,
            await with_diff_bound(session, bundle, item, plan, delivery),
            digests := input_digests(
                held_inputs(plan.inputs or [], item.documents or {}), item.documents or {}
            ),
        )
        stage_input = StageInput(
            run_id=run_id,
            # The stage span's context, derived from the run id (ADR 0018): the runner's span hangs off it.
            trace_parent=telemetry.traceparent(run_id),
            attempt=plan.attempt,
            project=ProjectRef(
                slug=bundle.slug,
                org=bundle.org_slug,
                # The fact commands come from the ROOT of the configuration, not from `repo`: a
                # project without a repository must be able to prove something (ADR 0012).
                fact_commands=dict(bundle.config.dod.facts)
                if plan.eval_cell is None
                else dict(plan.eval_cell["facts"]),
            ),
            work_item=WorkItemRef(
                key=item.tracker_key,
                title=outside.title_for_a_model(item),
                # Fenced here when it came from outside (S112-06): a runner built before shows it as text.
                # What arrived since the request follows it, fenced as data (S112-64).
                body=work_item_messages.with_messages(outside.body_for_a_model(item) or "", said),
                url=item.url,
                size=item.size,
                risk=item.risk,
                links=WorkItemLinks(
                    spec_comment=(item.documents or {}).get("spec_comment"),
                    plan_comment=(item.documents or {}).get("plan_comment"),
                    change_request=item.pr_url,
                ),
            ),
            transition=TransitionRef(
                id=plan.transition_id,
                role=plan.role,
                **{"from": plan.from_state},
                to=plan.to_state,
                outputs=plan.outputs or [],
                optional_outputs=plan.optional_outputs or [],
                inputs=held_inputs(plan.inputs or [], item.documents or {}),
                output_types=plan.output_types or {},
                artifact_displays=await declared_artifact_displays(
                    session, item, [*(plan.outputs or []), *(plan.optional_outputs or [])]
                ),
                gates=await gate_rules(session, item, plan),
                checks_unread=await checks_unread(session, item, plan),
            ),
            # The repositories of the work item's scope and the DoD commands of its lead (ADR 0124, ADR
            # 0275): the software-delivery plugin's section (ADR 0181 C2).
            delivery=delivery,
            agent=AgentRef(
                backend=backend,
                launch=LaunchSpec(command=list(code_runtime.command)) if code_runtime else LaunchSpec(),
                image=agent_image,
            ),
            # What the model reads, for a work item with an image (S112-36); a remote agent brings its own.
            model=await model_ref(
                session, bundle.project.org_id, resolver, resolved, await _handed(session, item, plan)
            )
            if resolved is not None
            else NO_MODEL,
            remote=remote_call(remote_runtime, agent.agent.slug, budget)
            if remote_runtime is not None
            else None,
            prompt=_prompt_call(agent),
            hosted=hosted,
            previous_run=earlier,
            finding_types=finding_types,
            # In the run's Secret, never here (#523): see `start_run`.
            gateway_key=None,
            budget=budget,
            allowed_paths=allowed_paths,
            context_pack_url=f"{settings.object_store_url}/runs/{run_id}/context.json",
            playbook=PlaybookRef(ref=playbook_ref, prompt=shown_prompt),
            tools=ToolsRef(
                mcp={}
                if remote_runtime is not None
                else _mcp_servers(settings, resolved_memories.memories, bundle.adapters.memory),
                # The tool bridge (ADR 0122), strictest first: the organisation's switch (the
                # deployment's brake, then its setting, else the deployment's default; S57-05b), the
                # ceiling that forbids them, what the policy says for the role, then the agent's own
                # measured default (its catalogue entry's `spec.tools`, ADR 0122 §9, S57-15), else off.
                # An eval cell's door is the cell's (S57-09): on in a `scripts` cell, off in an `mcp`
                # cell, whatever the policy or the agent says, and never against the organisation's switch.
                scripts=resolve_tool_scripts(
                    bundle.policy.tools,
                    plan.role,
                    switched_on=tool_scripts_on_for(bundle.org_tool_scripts, settings),
                    ceiling=bundle.ceiling,
                    agent_default=agent.spec.tool_scripts_default() if agent is not None else None,
                )
                if plan.eval_cell is None
                else forced_tool_scripts(
                    plan.eval_cell.get("tools"),
                    switched_on=tool_scripts_on_for(bundle.org_tool_scripts, settings),
                ),
            ),
            memory_scope=resolved_memories.legacy_scope or "none",
            memories=resolved_memories.memories,
            # The container of a hosted agent reads no file of the runner's: skills would be lost on it.
            skills=[]
            if remote_runtime is not None or hosted is not None
            else await _agent_skills(session, bundle, agent),
            knowledge=[]
            if remote_runtime is not None
            else await _knowledge_of_agent(session, bundle, agent, item),
            permissions=network_permissions(
                run_network(
                    bundle,
                    agent.spec.network if agent is not None else None,
                    settings,
                    org_hosts,
                    # A run that clones nothing reaches no repository host (ADR 0119); one that clones
                    # reaches its scope's hosts, never another repository's (ADR 0124, ADR 0275 §8).
                    with_repo=repo is not None,
                    repo_url=repo.url if repo is not None else None,
                    repo_urls=[m.url for m in (delivery.repositories or [])] if delivery is not None else (),
                    # A run on its person's subscription reaches its provider itself (ADR 0264 §9).
                    provider_hosts=provider_hosts(placement.credential, placement.provider),
                ),
                write_paths=allowed_paths,
                rule_levels=rule_levels_of(bundle, agent),
                deny_paths=engine.deny_paths(),
                deny_commands=engine.deny_commands(),
                dod_iterations=engine.dod_iterations(),
                max_findings=engine.max_findings_per_run(),
                unknown_requests=bundle.policy.sandbox.unknown_requests,
            ),
            # An eval cell runs with the reduction it measures (S37-10), never past the kill switch.
            context=resolve_context(
                bundle.policy.context,
                plan.role,
                allowed_by_deployment=settings.context_reduction,
            )
            if plan.eval_cell is None
            else forced_context(plan.eval_cell["context"], allowed_by_deployment=settings.context_reduction),
            # The run token is minted by `start_run`, for the run's Secret only: neither this row
            # nor a Temporal payload holds it (#519).
            # A run placed on its work owner's runner calls back at a run door, from that person's network
            # (ADR 0262 §12); every other run at the cluster's own address.
            callbacks=Callbacks(
                api_url=f"{_callback_url(settings, placement)}/api/v1/internal", run_token=REDACTED
            ),
        )

        payload = stage_input_payload(stage_input)
        # Under the organisation's lock, held until this commits: of two runs that saw the last place, the
        # second waits, and nothing it reserved above stays (ADR 0379).
        await place.take()
        run = existing or Run(id=run_id, work_item_id=item.id, project_id=bundle.project.id)
        named(run, plan, shown)
        run.status = "queued"
        # Hashes of the inputs, for the step's next run to tell what changed (ADR 0402): in the stored dict
        # only, neither in the model nor in what the activity returns, so no runner and no history holds them.
        run.stage_input = without_secrets(
            {**payload, DIGESTS_KEY: digests}, keep_gateway_key=False
        )  # MCP sealed
        run.context_pack = context_pack.model_dump(mode="json", by_alias=True)
        run.context_pack_url = stage_input.context_pack_url
        run.playbook_checksum = stage_input.playbook.ref
        run.allowed_paths = allowed_paths
        # Queued now, or since it began to wait for its place (ADR 0326, ADR 0379): its admission, its
        # runner's first call and its settling are this run's own.
        run.started_at = queued_since(existing)
        run.admitted_at, run.ready_at, run.settled_at = None, None, None
        run.place_asked_at, run.queued_reason = None, None
        if existing is None:
            session.add(run)
        # This run takes the place of the work item's runs that are over: their outcome was applied.
        await settle_finished_runs(session, item.id, but=run_id)
        # The holder placement read is still the item's, and stays so until this commits.
        await hold_the_holder(session, bundle, item, placement)
        await session.flush()
        await _journal_run_notes(session, run_id, resolved_memories.skipped, bundle.project, agent)
        # What this run's prompt carries from the earlier steps, under the fingerprint of the
        # embedded revision (S25-04). Replayable: an existing receipt is not rewritten (ADR 0008).
        # From the same reads, `_record_chain` writes the run's chain on the row (ADR 0077 §2), and its
        # placement beside it (ADR 0262 §7).
        await record(
            session,
            org_id=bundle.project.org_id,
            work_item_id=item.id,
            run_id=run_id,
            stage=plan.role,
            outputs=await _record_chain(
                session, run, item, list(plan.inputs or []), playbook_prompt, placement
            ),
            genre=READ,
        )
        await persist_event(
            session,
            EventType.RUN_QUEUED,
            project_id=bundle.project.id,
            work_item_id=item.id,
            project_slug=bundle.slug,
            subject=run_id,
            run_id=run_id,
            stage=plan.role,
            backend=backend,
            model=resolved.litellm_model if resolved is not None else f"a2a:{agent.agent.slug}",
        )
        return {
            "run_id": run_id,
            "stage_input": without_secrets(payload, keep_gateway_key=False),
            "reused": False,
        }


async def _runtimes(
    session: Any, bundle: Any, agent: Any, workspace: str, members: list[Any]
) -> tuple[Any, Any, HostedCall | None]:
    """The runtimes of the step: its code runtime, its remote one and its hosted call, each `None` when it
    has none. `_hosted_call` refuses a hosted image without a digest or a build not ready (ADR 0080); a zip
    version's build is read from its row (S41-08): the version keeps the `pending` it was published with.

    A step that clones a scope of several repositories, one of them of a GitHub owner the organisation did
    not claim, is refused here too, before placement, budget or key: no token would be minted for that
    owner's repositories (ADR 0275 §8)."""
    builds = await builds_for(session, bundle.project.org_id, [agent.spec]) if agent is not None else {}
    code_runtime, remote_runtime, hosted = (
        _code_runtime(agent),
        a2a_runtime(agent),
        _hosted_call(agent, builds, project=bundle.project),
    )
    urls = scope_urls(members)
    if urls and _clones(workspace, remote=remote_runtime is not None, hosted=hosted):
        refuse_unclaimed_owners(await unclaimed_owners(session, bundle.project.org_id, urls))
    return code_runtime, remote_runtime, hosted


async def _model_resolver(session: Any, bundle: Any, settings: Any, placement: Placement) -> ModelResolver:
    """The organisation's model catalogue (ADR 0060): a model it disabled after the agent was published
    stops the stage, before any key is minted. A subscription run's model is the provider's own id, and no
    gateway is asked (ADR 0264 §3)."""
    catalogue = await load_policy(session, bundle.project.org_id, project=bundle.project.slug)
    if placement.subscription:
        return subscription_resolver(placement, catalogue)
    return ModelResolver(
        # The gateway the key is minted on (ADR 0109): a connector's, else the deployment's.
        gateway_url=getattr(bundle, "gateway_url", None) or settings.gateway_url,
        gateway_models=await _gateway_catalogue(bundle),
        catalogue=catalogue,
        # The routes of the providers served through the gateway live in the deployment's (ADR 0350): a
        # project on a gateway of its own (a connector's, ADR 0109) does not hold them.
        gateway_carries_routes=getattr(bundle, "gateway_url", None) is None,
    )


def _resolve_model(resolver: ModelResolver, plan: StagePlan, bundle: Any, item: Any, backend: str) -> Any:
    """The stage's model, or a refusal that is not retried: a model the resolver refuses — unknown
    profile, no tool calling, a backend that does not take it — stays refused until an operator
    changes the configuration. The interpreter escalates the work item on it (#543)."""
    from temporalio.exceptions import ApplicationError

    _require_llm_guard(bundle)
    try:
        return resolver.resolve(
            plan.model_request,
            project=bundle.config,
            size=item.size,
            backend=backend,
            role=plan.role,
            effort=plan.effort,
        )
    except ModelResolutionError as refusal:
        raise ApplicationError(str(refusal), type="ModelResolutionError", non_retryable=True) from refusal


async def _resolve_on_enabled_backend(
    session: Any, agent: Any, resolver: ModelResolver, plan: StagePlan, bundle: Any, item: Any, backend: str
) -> Any:
    """The model of the stage, once its backend is known to be allowed and enabled (S42-07c, S47-20)."""
    _require_backend_allowed(agent, bundle, backend)
    await _require_backend_enabled(session, agent, backend)
    return _resolve_model(resolver, plan, bundle, item, backend)


async def _ref_and_shown_prompt(
    session: Any, item: Any, plan: StagePlan, agent: Any, run_id: str, prompt: str
) -> tuple[str, str]:
    """The playbook's reference, and the prompt the run reads. A stage replayed after a person's answer
    starts a new conversation: it reads what the run that asked had done (ADR 0223), after the
    reference is taken, which the recap does not change."""
    ref = _playbook_ref(plan, agent, prompt)
    recap = await recap_of_the_run_that_asked(session, item, plan.transition_id, run_id)
    return ref, f"{recap}\n\n---\n\n{prompt}" if recap else prompt


def _playbook_ref(plan: StagePlan, agent: Any, prompt: str) -> str:
    """`agent:<slug>@<version>` (or the playbook, or the role) pinned by the prompt's digest."""
    digest = sha256(prompt.encode()).hexdigest()[:12]
    source = (
        f"agent:{agent.agent.slug}@{agent.version}" if agent is not None else (plan.playbook or plan.role)
    )
    return f"{source}@sha256:{digest}"


async def _memories_and_pack(
    session: Any, bundle: Any, item: Any, plan: StagePlan, agent: Any, *, remote: bool, workspace: str
) -> tuple[ResolvedMemories, ContextPack]:
    """The memories this run binds and the context pack read from them, with what earlier stages proposed and
    did not see settle (ADR 0251 §4), which the injection guard then reads. A remote agent is sent what the
    step is about, never a memory nor a person's reason (ADR 0062 §4)."""
    if remote:
        resolved = ResolvedMemories([], [])
        return resolved, await _context_pack(bundle, item, plan, resolved, None)
    resolved = await _memory_bindings(session, bundle, agent)
    reads = MemoryReads()
    pack = await _context_pack(bundle, item, plan, resolved, await org_memory(session, bundle), reads)
    await _record_memory_read(bundle.project.id, reads)
    pack = await with_open_items(session, item, pack, plan.role)  # a triage names a duplicate (#3251)
    pack = await with_neighbours(session, bundle, item, pack, role=plan.role, workspace=workspace)  # ADR 0390
    pack.proposed_actions = await proposed_actions(session, item.id, _run_id(plan))
    return resolved, pack


async def _record_memory_read(project_id: str, reads: MemoryReads) -> None:
    """Keep how this run read the project's memory, for its health (#3544). In a session of its own, short:
    the stage's own transaction would hold the project's row for as long as it lasts, and every other stage
    starting meanwhile would wait on it. Never fails the stage."""
    if not reads.attempted:
        return
    try:
        async with db() as session:
            error = "; ".join(reads.failures) if reads.failures else None
            await MemoryIngestionRecord.record_read(session, project_id, error=error)
    except Exception as failure:
        logger.warning("memory.read_not_recorded", project=project_id, error=str(failure))


async def _record_chain(
    session: Any, run: Run, item: Any, inputs: list[str], prompt: str, placement: Placement
) -> dict[str, Any]:
    """The run's chain (ADR 0077 §2), from what the platform holds, never from the agent: who started
    the work item, and the runs that produced what this step reads; beside it, where the run was placed and
    for whom (ADR 0262 §7). Returns what the prompt embeds."""
    await record_placement(session, run, placement)
    embedded = read_by_the_prompt(item.documents or {}, inputs, prompt)
    run.initiated_by = item.initiated_by
    run.inputs_from = await producing_runs(session, item.id, [*inputs, *embedded], embedded, reader=run.id)
    return embedded


def _render_playbook(
    plan: StagePlan,
    bundle: Any,
    item: Any,
    context: ContextPack,
    agent: Any = None,
    assistant: Any = None,
    finding_types: Sequence[FindingTypeOffer] = (),
    settings: Mapping[str, Any] | None = None,
) -> str:
    text = _render_playbook_text(plan, bundle, item, context, agent, assistant, finding_types, settings)
    # A person's answer to the question that had stopped the item (#313) is read first, declared input or not.
    return with_the_answer(item.documents or {}, text)


def _trial_agent(plan: StagePlan) -> Any:
    """The draft version a trial runs (S32-03): it stands in for a registry agent — its
    instructions, model, backend, limits and skills — without being published."""
    if plan.trial_spec is None:
        return None
    from types import SimpleNamespace

    from tranibor_api.schemas import AgentSpec

    return SimpleNamespace(
        agent=SimpleNamespace(slug="trial"), version=0, spec=AgentSpec.model_validate(plan.trial_spec)
    )


async def _plan_agent(session: Any, bundle: Any, plan: StagePlan) -> Any:
    """The agent the actor names, resolved for this project; `None` if the actor names none."""
    if not plan.agent:
        return None
    from temporalio.exceptions import ApplicationError
    from tranibor_api.services.agents import AgentUnavailable, resolve_agent

    try:
        # The work item decides a canary share, so every stage and retry of it gets one revision.
        resolved = await resolve_agent(
            session, bundle.project.org_id, bundle.project.id, plan.agent, work_item_id=plan.work_item_id
        )
    except AgentUnavailable as refusal:
        raise ApplicationError(
            str(refusal),
            type="AgentUnavailable",
            non_retryable=True,
        ) from refusal
    logger.info(
        "agent resolved",
        project=bundle.project.slug,
        work_item=plan.work_item_id,
        stage=plan.role,
        agent=resolved.agent.slug,
        agent_version=resolved.version,
        agent_source=resolved.source,
    )
    return resolved
