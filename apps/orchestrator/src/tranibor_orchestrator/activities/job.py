# SPDX-License-Identifier: Apache-2.0
"""The preparation of a job step (ADR 0056): a command, run by the runner, with no model.

What an agent step needs and a job does not is left out on purpose: no model is resolved, no gateway
key is minted (a job that cannot reach a model cannot spend on one), no playbook is rendered, no
memory is read. What it shares with an agent step is kept: the run row and its token, the declared
inputs and outputs, the repository, the permissions, the admission check and the `run.queued` event.

The job image `make` (Ask's make task, ADR 0309 §5) runs a script on a person's files: its network is empty,
whatever the project or the organisation opened (`tranibor_core.make.closed_job`); the API closes the egress
proxy's view of it the same way (`services.network.run_network`). A make whose recipe names tools (ADR 0334
§2) is offered tool scripts (`tools.scripts`): its runner serves the tool bridge on a Unix socket for the
script, and the API offers the run only the named operations its person may call in Ask.
"""

from __future__ import annotations

from hashlib import sha256
from typing import Any

from temporalio.exceptions import ApplicationError
from tranibor_api.db.models import Run
from tranibor_api.services import persist_event, unclaimed_owners
from tranibor_api.services.artifacts import producing_runs
from tranibor_contracts import (
    AgentRef,
    Budget,
    Callbacks,
    EventType,
    JobSpec,
    ModelRef,
    PlaybookRef,
    ProjectRef,
    StageInput,
    ToolScripts,
    ToolsRef,
    TransitionRef,
    WorkItemLinks,
    WorkItemRef,
)
from tranibor_core import telemetry, utcnow
from tranibor_core.make import JOB_IMAGE as MAKE_IMAGE
from tranibor_core.make import closed_job, recipe_tools
from tranibor_core.network import EffectiveNetwork
from tranibor_core.redaction import REDACTED

from ..org_egress import org_runner_hosts
from .base import declared_artifact_displays, without_secrets
from .images import named_image
from .interpretation import settle_finished_runs
from .placement import JOB_BACKEND, place_run, record_placement
from .plan import StagePlan
from .repositories import fix, refuse_unclaimed_owners, scope_of, scope_urls, stage_delivery
from .run_network import network_permissions, run_network

#: The model placeholder of a job's StageInput: nothing is called, the runner never reads it.
NO_MODEL = ModelRef(litellm_model="none", base_url="")


def job_image(settings: Any, name: str | None) -> str | None:
    """The image reference a job's image name maps to; `None` runs it in the runner image."""
    return named_image(settings, "job", name)


def recipe_bridge(closed: bool, fields: dict[str, Any] | None) -> ToolsRef:
    """The tools of a job's StageInput: the tool bridge for a `make` job whose recipe names tools (ADR 0334
    §2), nothing for any other job. A `tools` field that is not a recipe's opens nothing: the API refused it
    at the start, and it offers the run nothing it does not name."""
    if not closed:
        return ToolsRef()
    try:
        named = recipe_tools((fields or {}).get("tools"))
    except ValueError:
        return ToolsRef()
    return ToolsRef(scripts=ToolScripts()) if named else ToolsRef()


def job_ref(command: list[str], image: str | None) -> str:
    """What the run's `playbook_checksum` records for a job: its image and the digest of its argv."""
    digest = sha256("\0".join(command).encode()).hexdigest()[:12]
    return f"job:{image or 'runner'}@sha256:{digest}"[:80]


async def prepare_job(
    session: Any,
    bundle: Any,
    item: Any,
    plan: StagePlan,
    run_id: str,
    existing: Run | None,
    settings: Any,
    admit: Any,
) -> dict[str, Any]:
    """Builds and records the StageInput of a job step; replayable by `run_id` like any stage."""
    job = dict(plan.job or {})
    command = [str(part) for part in job.get("command") or []]
    if not command:
        raise ApplicationError("a job step without a command", type="job_invalid", non_retryable=True)
    image = job_image(settings, job.get("image"))
    engine = bundle.engine
    # The work item's scope (ADR 0275), its lead first: a job clones it, as an agent step does. Refused,
    # before anything is placed or admitted, for a repository the project does not serve or a GitHub owner
    # the organisation did not claim (ADR 0275 §8).
    members = scope_of(bundle, item)
    if urls := scope_urls(members):
        refuse_unclaimed_owners(await unclaimed_owners(session, bundle.project.org_id, urls))
    budget = engine.budget_for(plan.role, item.size)
    closed = closed_job(image, dict(getattr(settings, "job_images", {}) or {}).get(MAKE_IMAGE))
    open_network = run_network(
        bundle,
        None,
        settings,
        () if closed else await org_runner_hosts(session, bundle.project.org_id),
        with_repo=not closed,
        repo_url=members[0].repo.url if members else None,
        repo_urls=() if closed else scope_urls(members),
    )
    if plan.max_minutes:
        budget = Budget(usd=budget.usd, max_turns=budget.max_turns, max_minutes=plan.max_minutes)
    # Placement as for an agent step (ADR 0262 §7), recorded below: a job has no model and no credential, so
    # it uses no subscription and runs on the platform under every policy, `required` included.
    placement = await place_run(
        session,
        bundle,
        item,
        backend=JOB_BACKEND,
        environment=settings.env,
        deny=run_network(bundle, None, settings).deny,
    )
    # Admission runs as for an agent (a plugin may refuse a job too); the budget is the role's,
    # recorded but never spent: a job holds no gateway key.
    await admit(bundle, item, run_id, plan, JOB_BACKEND, budget.usd)
    allowed_paths = list(item.allowed_paths or []) or ["**"]
    documents = item.documents or {}
    found = members[0] if members else None
    delivery = stage_delivery(bundle.config, item.tracker_key, members, clones=found is not None)
    stage_input = StageInput(
        run_id=run_id,
        # The stage span's context, derived from the run id (ADR 0018): the runner's span hangs off it.
        trace_parent=telemetry.traceparent(run_id),
        attempt=plan.attempt,
        project=ProjectRef(
            slug=bundle.slug,
            org=bundle.org_slug,
            fact_commands=dict(bundle.config.dod.facts),
        ),
        work_item=WorkItemRef(
            key=item.tracker_key,
            title=item.title,
            # Raw, even from outside (S112-06): a script reads it, not a model, and parses what was sent.
            body=item.body_snapshot or "",
            url=item.url,
            size=item.size,
            risk=item.risk,
            links=WorkItemLinks(
                spec_comment=documents.get("spec_comment"),
                plan_comment=documents.get("plan_comment"),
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
            inputs=plan.inputs or [],
            output_types=plan.output_types or {},
            artifact_displays=await declared_artifact_displays(
                session, item, [*(plan.outputs or []), *(plan.optional_outputs or [])]
            ),
        ),
        # The scope's repositories and its lead's commands: the software-delivery plugin's section (ADR
        # 0181 C2); its lead alone, as before, for a scope of one (ADR 0275).
        delivery=delivery,
        agent=AgentRef(backend=JOB_BACKEND),
        model=NO_MODEL,
        gateway_key=None,
        budget=budget,
        allowed_paths=allowed_paths,
        playbook=PlaybookRef(ref=job_ref(command, image)),
        permissions=network_permissions(
            # A make's script reads the person's files (ADR 0309 §5): its pod reaches no host at all, not the
            # repository's, not one the organisation opened for its runners. Every deny list still holds.
            EffectiveNetwork(deny=open_network.deny, builtin_web_tools=False) if closed else open_network,
            write_paths=allowed_paths,
            deny_paths=engine.deny_paths(),
            deny_commands=engine.deny_commands(),
            dod_iterations=0,
            max_findings=engine.max_findings_per_run(),
            unknown_requests=bundle.policy.sandbox.unknown_requests,
        ),
        # The run token lives in the run's Secret only (#519): `start_run` mints it.
        callbacks=Callbacks(api_url=f"{settings.callback_url}/api/v1/internal", run_token=REDACTED),
        tools=recipe_bridge(closed, item.fields),
        job=JobSpec(
            command=command,
            image=image,
            tools={str(c): [str(o) for o in ops] for c, ops in dict(job.get("tools") or {}).items()},
        ),
    )
    if found is not None:
        fix(bundle, item, found, [*(plan.outputs or []), *(plan.optional_outputs or [])])
    payload = stage_input.model_dump(mode="json", by_alias=True)
    run = existing or Run(id=run_id, work_item_id=item.id, project_id=bundle.project.id)
    run.transition_id = plan.transition_id
    run.stage_role = plan.role
    run.attempt = plan.attempt
    run.actor = plan.actor
    run.backend = JOB_BACKEND
    run.model = None
    run.status = "queued"
    run.stage_input = without_secrets(payload, keep_gateway_key=False)  # its MCP credentials sealed
    run.gateway_key_id = None
    run.playbook_checksum = stage_input.playbook.ref
    run.allowed_paths = allowed_paths
    # Queued now (ADR 0326): its admission, its runner's first call and its settling are this run's own.
    run.started_at = utcnow()
    run.admitted_at = run.ready_at = run.settled_at = None
    # This run takes the place of the work item's runs that are over: their outcome was applied.
    await settle_finished_runs(session, item.id, but=run_id)
    # The run's chain (ADR 0077 §2): a job has no prompt, it reads only its declared inputs.
    run.initiated_by = item.initiated_by
    run.inputs_from = await producing_runs(session, item.id, list(plan.inputs or []), {}, reader=run_id)
    if existing is None:
        session.add(run)
    await record_placement(session, run, placement)
    await persist_event(
        session,
        EventType.RUN_QUEUED,
        project_id=bundle.project.id,
        work_item_id=item.id,
        project_slug=bundle.slug,
        subject=run_id,
        run_id=run_id,
        stage=plan.role,
        backend=JOB_BACKEND,
        model=None,
    )
    return {
        "run_id": run_id,
        "stage_input": without_secrets(payload, keep_gateway_key=False),
        "reused": False,
    }
