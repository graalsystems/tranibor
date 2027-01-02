# SPDX-License-Identifier: Apache-2.0
"""Internal API: a runner's only write channel (run JWT, scope = one run).

None of these routes accepts a human session; no broad GitHub token goes down into the
workspace: everything passes through here (§1.10, §2.2).
"""

from __future__ import annotations

import functools
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request, Response, status
from sqlalchemy import select, update
from tranibor_adapters.storage import ObjectStoreError
from tranibor_contracts import (
    ARTIFACT_TYPES,
    ATTACHMENTS_INPUT,
    CHANGE_REQUEST,
    Artifact,
    ContextPack,
    EventType,
    Finding,
    RenderCheck,
    StageInput,
    StageResult,
    artifact_digest,
)
from tranibor_contracts.enums import RunCredential
from tranibor_contracts.permissions import CapabilityDecision, CapabilityRequest
from tranibor_contracts.wire import ACCESS_KEY, header, read_header
from tranibor_core import PolicyEngine, matches_any, telemetry, utcnow
from tranibor_core.account_check import parse_check_run_id
from tranibor_core.hosted import parse_turn_run_id
from tranibor_core.outside import body_for_a_model, title_for_a_model
from tranibor_core.permissions import Decision
from tranibor_core.render_check import parse_render_run_id
from tranibor_core.run_closure import run_is_closed
from tranibor_core.run_journal import platform_written
from tranibor_core.subscription_stop import disowned
from tranibor_core.subscription_usage import PLAN_USAGE_EVENT
from tranibor_core.temporal_connection import organisation_scope
from tranibor_core.workspace import is_read_only_scope

from ..catalogue import call as call_catalogue_tool
from ..config import get_settings
from ..db.models import (
    AgentSessionRecord,
    ArtifactRecord,
    CostLedger,
    Event,
    Organization,
    Project,
    Run,
    RunEvent,
    WorkItem,
)
from ..db.models import Finding as FindingRow
from ..db.session import allow_release_during_calls, outside_the_transaction
from ..deps import Db, GatewayAuth, OpenNetworkAuth, OpenRunAuth, Pagination, ReportAuth, RunAuth
from ..errors import ApiError, conflict, not_found, unprocessable
from ..keyset import position_page
from ..logging import get_logger
from ..object_store import object_store
from ..schemas import (
    CiLogs,
    FindingAck,
    GitToken,
    QuestionIn,
    RunAction,
    RunEventsBatch,
    RunInputFile,
    RunInputFilePage,
    RunKnowledgePage,
    RunSkillPage,
    RunTicket,
    RunTicketComment,
    ScopeChangeDecision,
    ScopeChangeRequestIn,
)
from ..schemas.knowledge import (
    KnowledgeReading,
    KnowledgeReadRequest,
    KnowledgeSearchRequest,
    KnowledgeSearchResult,
)
from ..schemas.lent_subscriptions import AccountCheckResult
from ..schemas.memory import RunMemoryHit, RunMemorySearch
from ..schemas.network import EgressToken, NetworkDecisionBatch, RunNetwork
from ..services import (
    declared_by_the_run,
    effective_policy,
    lent_checks,
    lent_subscriptions,
    lent_turns,
    new_human_request,
    persist_event,
    recipe_replays,
    recipe_tools,
    recipe_traces,
    render_checks,
    store_outputs,
    task_reads,
    verification_fetch,
    web_fetch,
    web_search,
    work_item_messages,
)
from ..services.agent_hosted_sessions import session_network
from ..services.agent_reach import spec_of_run, tool_reach
from ..services.artifacts import (
    ArtifactCorruptedError,
    filename_of,
    handed_artifacts,
    read_content,
    record_inline_outputs,
    store_file,
    to_contract,
    value_for_receipt,
)
from ..services.artifacts import latest as latest_artifact
from ..services.budget_alerts import check_after_spend
from ..services.capabilities import judge as judge_capability
from ..services.context_breakdown import (
    MEASURED_BACKENDS,
    gateway_written,
    record_gateway_breakdown,
    registered_parts,
)
from ..services.costs import dimensions_of
from ..services.extension_tools import (
    extension_access,
    extension_result_cap,
    extension_tools,
)
from ..services.finding_types import refuse_undeclared, workflow_of
from ..services.network import record_decisions, run_network
from ..services.permission_rules import capability_of, grants_of, judged, levels_for, tool_call
from ..services.receipts import PRODUCED, PROMPT_DOCUMENTS, READ, record, record_digests
from ..services.run_cancel import without_a_result
from ..services.run_phases import note_ready
from ..services.scope_grants import SCOPE_CHANGE_KIND, merge_scope_change, open_scope_change, widen_run
from ..services.step_settings import settings_for_steps
from ..services.tickets import outputs_to_store
from ..services.tool_call_cap import take_tool_call_slot
from ..services.web_caller import WebCaller
from ..temporal import (
    findings_id,
    former_findings_id,
    get_temporal,
    interpreter_of,
    organisation_slug_of,
    workflow_of_project,
)

router = APIRouter(tags=["internal"], prefix="/internal")
logger = get_logger("choregos.internal")

#: The `run_id` a hosted session's pod speaks as (`session_run_id`).
SESSION_RUN_PREFIX = "session-"


async def _session_of(session: Any, run_id: str) -> AgentSessionRecord:
    record: AgentSessionRecord | None = await session.get(
        AgentSessionRecord, run_id.removeprefix(SESSION_RUN_PREFIX)
    )
    if record is None:
        raise not_found("Agent session", run_id)
    return record


async def _run_and_item(session: Any, run_id: str) -> tuple[Run, WorkItem, Project]:
    run = await session.get(Run, run_id)
    if run is None:
        raise not_found("Run", run_id)
    item = await session.get(WorkItem, run.work_item_id)
    project = await session.get(Project, run.project_id)
    if item is None or project is None:
        raise not_found("Work item of the run", run_id)
    return run, item, project


@router.get("/runs/{id}/input", response_model=StageInput, operation_id="getRunInput")
async def get_input(id: str, session: Db, claims: OpenRunAuth) -> StageInput:
    """The run's `StageInput`. Once the run is closed, 409 (`OpenRunAuth`): the runner exits with 0.

    The runner asks for it first thing, after its egress token if it asks for one: the run is ready
    (ADR 0326). Its MCP credentials are kept sealed on the row and opened here only, for the run's own
    token (`run_input_secrets`)."""
    from ..services.run_input_secrets import open_mcp_env

    run, _, _ = await _run_and_item(session, id)
    if not run.stage_input:
        raise not_found("StageInput", id)
    await note_ready(session, run.id)
    from fastapi.responses import JSONResponse
    from tranibor_core.wire_compat import without_unused_optionals

    # Without the optional fields it leaves at None: a runner one minor behind, which forbids a key it
    # does not know, reads what does not use a newer feature (#1431).
    opened = StageInput.model_validate(open_mcp_env(dict(run.stage_input)))
    return JSONResponse(without_unused_optionals(opened))  # type: ignore[return-value]


@router.post("/runs/{id}/events", status_code=status.HTTP_202_ACCEPTED, operation_id="postRunEvents")
async def post_events(id: str, body: RunEventsBatch, session: Db, claims: RunAuth) -> dict[str, int]:
    """ACP log in a batch, idempotent by `seq` (a replay does not write twice).

    Accepted for a closed run too (ADR 0143): the journal is append-only, and what a process did
    after its run ended is exactly what an operator wants to read.

    A run writes its own lines, never the platform's (ADR 0173): a batch that carries a type the
    platform writes in this journal (`gate.outcome`, `memory.skipped`, their namespaces) is refused
    whole, and nothing of it is written. No runner sends one; the refusal is logged. The same holds for
    the gateway's lines (S65-08b): a breakdown that says `source: gateway`."""
    run, _, project = await _run_and_item(session, id)
    reserved = sorted({event.type for event in body.events if platform_written(event.type)})
    if reserved:
        logger.warning(
            "run_journal.platform_event_refused", run_id=run.id, project=project.slug, types=reserved[:8]
        )
        raise unprocessable(
            "a run does not write the platform's lines of its journal: "
            + ", ".join(f"`{name}`" for name in reserved[:8])
        )
    claimed = sorted({event.seq for event in body.events if gateway_written(event.type, event.payload)})
    if claimed:
        logger.warning(
            "run_journal.gateway_line_refused", run_id=run.id, project=project.slug, seqs=claimed[:8]
        )
        raise unprocessable(
            "a run does not write the gateway's lines of its journal: "
            + ", ".join(str(seq) for seq in claimed[:8])
        )
    if run.compacted_at is not None or run.detail_pruned_at is not None:
        # The journal was compacted or removed, at least a day after the run ended (ADR 0358): a batch sent
        # this late would bring back what was taken out, the numbers no longer being known.
        return {"accepted": 0}
    known = set(
        (await session.execute(select(RunEvent.seq).where(RunEvent.run_id == run.id))).scalars().all()
    )
    written = 0
    plan_told: list[Any] = []
    for event in body.events:
        if event.seq in known:
            continue
        payload = event.payload
        if event.type == PLAN_USAGE_EVENT:
            # How full a person's plan is, their own use included, is theirs: the journal, which the project's
            # members read, keeps that it was said and not what (ADR 0304 §2).
            plan_told.append(payload)
            payload = {}
        session.add(
            RunEvent(
                run_id=run.id,
                seq=event.seq,
                type=event.type,
                payload=payload,
                ts=event.ts or utcnow(),
            )
        )
        known.add(event.seq)
        written += 1
    if plan_told:  # at once: the person's next run is placed on what is left of their plan (ADR 0304 §2)
        await lent_subscriptions.note_usage(session, project.org_id, run, plan_told)
    if written:
        await persist_event(
            session,
            EventType.RUN_PROGRESS,
            project_id=project.id,
            work_item_id=run.work_item_id,
            project_slug=project.slug,
            subject=run.id,
            run_id=run.id,
            events=written,
            last_seq=max(e.seq for e in body.events),
        )
    return {"accepted": written}


@router.get("/runs/{id}/context-parts", include_in_schema=False)
async def get_context_parts(id: str, session: Db, run_id: GatewayAuth) -> dict[str, Any]:
    """What the run's runner registered of the text it wrote (S64-08b), for the gateway's callback:
    digests and sizes by section, and the run's MCP servers. Outside the contract: only the gateway's
    callback calls it, signed for this run."""
    run = await session.get(Run, run_id)
    if run is None:
        raise not_found("Run", run_id)
    return await registered_parts(session, run.id)


@router.post("/runs/{id}/context-breakdown", status_code=status.HTTP_202_ACCEPTED, include_in_schema=False)
async def post_context_breakdown(
    id: str, body: dict[str, Any], session: Db, run_id: GatewayAuth
) -> dict[str, int]:
    """A breakdown of an ACP CLI's call the gateway's callback kept (ADR 0141 §4): written as the run's
    `context.breakdown` event, numbers only. A run the platform measures itself (`prompt`, `hosted`)
    takes none from the gateway: 409. Outside the contract, like `context-parts`."""
    run = await session.get(Run, run_id)
    if run is None:
        raise not_found("Run", run_id)
    if run.backend in MEASURED_BACKENDS:
        raise conflict(f"the {run.backend} backend measures its own calls")
    kept = await record_gateway_breakdown(session, run, body)
    if kept is None:
        raise unprocessable("not a context breakdown")
    return {"accepted": 1}


@router.get("/runs/{id}/network", response_model=RunNetwork, operation_id="getRunNetwork")
async def get_run_network(id: str, session: Db, claims: OpenNetworkAuth) -> RunNetwork:
    """The network THIS run may use (ADR 0070): the egress proxy reads it with the run's own token.
    A hosted session's pod (S41-11) speaks as `session-{id}` and gets its agent version's network.
    The check of a person's AI account speaks as `check-{id}` and gets its vendor's hosts (ADR 0306); so does
    a discussion's turn on that account, as `turn-{conversation}-{n}` (ADR 0307).
    A closed run has none (ADR 0143): the proxy is refused, and refuses."""
    if parse_check_run_id(id) is not None:
        return await lent_checks.network(session, id)
    if parse_render_run_id(id) is not None:
        return await render_checks.network(session, id)
    if (turn := parse_turn_run_id(id)) is not None:
        return await lent_turns.network(session, *turn)
    if id.startswith(SESSION_RUN_PREFIX):
        return await session_network(session, await _session_of(session, id))
    run, _, _ = await _run_and_item(session, id)
    return await run_network(session, run)


@router.post(
    "/runs/{id}/network/decisions",
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="postRunNetworkDecisions",
)
async def post_network_decisions(
    id: str, body: NetworkDecisionBatch, session: Db, claims: ReportAuth
) -> dict[str, int]:
    """What the proxy or the runner let through or refused: cumulative totals, replay-safe. It is
    a journal: a closed run's decisions are accepted too (ADR 0143). A session's decisions are not
    stored yet (a `network_decisions` row belongs to a run): the batch is acknowledged, so its proxy
    does not retry it. So is an account check's and a discussion's turn's, which are no run (ADR 0306,
    ADR 0307)."""
    if any(parse(id) is not None for parse in (parse_check_run_id, parse_turn_run_id, parse_render_run_id)):
        return {"accepted": len(body.decisions)}
    if id.startswith(SESSION_RUN_PREFIX):
        await _session_of(session, id)
        return {"accepted": len(body.decisions)}
    run, _, project = await _run_and_item(session, id)
    return {"accepted": await record_decisions(session, run, project, body)}


@router.post("/account-checks/{id}", operation_id="postAccountCheck")
async def post_account_check(
    id: str, body: AccountCheckResult, session: Db, claims: RunAuth
) -> dict[str, str]:
    """How a person's AI account answered its check (ADR 0306), from the pod that made it, with its own
    token. Written once: a second answer, or one that comes after the check was over, changes nothing."""
    check_id = parse_check_run_id(id)
    if check_id is None:
        raise not_found("Account check", id)
    told = [{"windows": body.model_dump(mode="json")["windows"]}] if body.windows else []
    kept = await lent_checks.settle(session, check_id, body.verdict, told)
    return {"status": "recorded" if kept else "already_over"}


@router.get("/render-checks/{id}", operation_id="getRenderCheckInput")
async def get_render_check_input(id: str, session: Db, claims: RunAuth) -> dict[str, Any]:
    """What the pod of a render check opens (ADR 0309 §6), with its own token: the page as the content host
    would serve it in each mode, or the Office file a download gives. 409 once the check has ended."""
    return await render_checks.input_of(session, id)


@router.post("/render-checks/{id}", operation_id="postRenderCheck")
async def post_render_check(id: str, body: RenderCheck, session: Db, claims: RunAuth) -> dict[str, str]:
    """What a revision showed in its render check (ADR 0309 §6), from the pod that opened it. Written once;
    `already_over` when the check had ended."""
    check_id = parse_render_run_id(id)
    if check_id is None:
        raise not_found("Render check", id)
    kept = await render_checks.settle(session, check_id, body)
    return {"status": "recorded" if kept else "already_over"}


@router.post("/runs/{id}/egress-token", response_model=EgressToken, operation_id="postRunEgressToken")
async def post_egress_token(id: str, session: Db, claims: OpenRunAuth) -> EgressToken:
    """The run's egress token (ADR 0115), for its run token: the runner puts it in the proxy
    variables the agent inherits, so the agent can read its run's network and nothing else — not
    its input, not its result, not its git token, not its tools.

    The first call a runner makes when it asks for one: the run is ready (ADR 0326)."""
    from datetime import UTC, datetime

    from ..security import mint_egress_token

    await note_ready(session, claims.run_id)

    return EgressToken(
        token=mint_egress_token(claims), expires_at=datetime.fromtimestamp(claims.expires_at, UTC)
    )


@router.post("/runs/{id}/result", operation_id="postRunResult")
async def post_result(id: str, body: StageResult, session: Db, claims: RunAuth) -> dict[str, str]:
    """Post the `StageResult`. Idempotent: a second call answers 200 and changes nothing.

    So does a first call that comes after the run was closed (ADR 0143) — the orchestrator stopped
    waiting, and wrote the result it told the workflow: the late result is answered as a replay,
    and neither the run nor its work item moves. The row is read again under the lock an update
    takes, so that a close and a post made at the same moment cannot both win.
    """
    run, item, project = await _run_and_item(session, id)
    if body.findings:
        # A type the work item's workflow does not declare is refused before anything is written (ADR 0217).
        refuse_undeclared(await workflow_of(session, item), body.findings)
    if run.credential != RunCredential.SUBSCRIPTION:
        # Only a run on its person's subscription ends signed out or at its plan's limit (ADR 0264 §8): any
        # other run's result loses either reason, which would park its stage for a person, never retried.
        body = disowned(body)
    payload = body.model_dump(mode="json", by_alias=True)
    await session.refresh(run, with_for_update={"key_share": True})
    if run_is_closed(run):
        return {"status": "already_recorded", "run_id": run.id}
    # First writer wins (ADR 0142 §2): a person who stopped the run in the meantime keeps the stop,
    # and this result changes nothing; written first, it is the stop that changes nothing.
    claimed = await session.execute(
        update(Run)
        .where(Run.id == run.id, without_a_result())
        .values(result=payload)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:  # type: ignore[attr-defined]
        return {"status": "already_recorded", "run_id": run.id}
    run.result = payload
    run.status = "succeeded" if body.status == "done" else "failed"
    run.ended_at = utcnow()
    if body.artifacts.transcript_url:
        run.transcript_url = body.artifacts.transcript_url
    if change_request := body.artifacts.link(CHANGE_REQUEST):
        item.pr_url = change_request
    outputs = body.outputs
    if outputs.size:
        item.size = str(outputs.size)
    if outputs.risk:
        item.risk = str(outputs.risk)
    if outputs.allowed_paths:
        item.allowed_paths = list(outputs.allowed_paths)
    declared_outputs = declared_by_the_run(run.stage_input)
    store_outputs(item, outputs, declared_outputs)
    # Each stored output receives its "produced" receipt, under its fingerprint (S25-04).
    await record(
        session,
        org_id=project.org_id,
        work_item_id=item.id,
        run_id=run.id,
        stage=run.stage_role,
        outputs=outputs_to_store(outputs, declared_outputs),
        genre=PRODUCED,
    )
    # And each becomes a typed artifact revision, traced to this run (S31-01, ADR 0049).
    await record_inline_outputs(
        session,
        org_id=project.org_id,
        item=item,
        run=run,
        outputs=outputs_to_store(outputs, declared_outputs),
        types=dict(((run.stage_input or {}).get("transition") or {}).get("output_types") or {}),
    )

    await persist_event(
        session,
        EventType.RUN_FINISHED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=run.id,
        run_id=run.id,
        stage=run.stage_role,
        status=str(body.status),
    )
    return {"status": "recorded", "run_id": run.id}


@router.post(
    "/runs/{id}/findings",
    response_model=FindingAck,
    status_code=status.HTTP_201_CREATED,
    operation_id="postRunFinding",
)
async def post_finding(id: str, body: Finding, session: Db, claims: OpenRunAuth) -> FindingAck:
    """Post a finding, capped by `policy.findings.max_per_run`."""
    run, item, project = await _run_and_item(session, id)
    refuse_undeclared(await workflow_of(session, item), [body])
    engine = PolicyEngine(await effective_policy(session, project.id))
    cap = engine.max_findings_per_run()
    existing = (
        (await session.execute(select(FindingRow).where(FindingRow.origin_run_id == run.id))).scalars().all()
    )
    if len(existing) >= cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Findings cap reached",
            f"this run has already filed {len(existing)} findings (cap {cap})",
        )
    row = FindingRow(
        project_id=project.id,
        origin_work_item_id=item.id,
        origin_run_id=run.id,
        title=body.title,
        type=str(body.type),
        severity=str(body.severity),
        evidence=body.evidence,
        suggested_fix=body.suggested_fix,
        estimate=str(body.estimate) if body.estimate else None,
        status="pending",
    )
    session.add(row)
    await session.flush()
    await persist_event(
        session,
        EventType.FINDING_REPORTED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=row.id,
        finding_id=row.id,
        severity=row.severity,
        title=row.title,
    )
    triage = await workflow_of_project(
        findings_id(await organisation_slug_of(project), project.slug),
        former_findings_id(project.slug),
        project,
    )
    with organisation_scope(project.org_id):
        await get_temporal().signal_or_start(
            "FindingsTriage",
            triage,
            "finding",
            {
                "finding_id": row.id,
                "project_slug": project.slug,
                "origin_work_item_key": item.tracker_key,
                "origin_run_id": run.id,
                "title": body.title,
                "type": str(body.type),
                "severity": str(body.severity),
                "evidence": body.evidence,
                "suggested_fix": body.suggested_fix,
                "estimate": str(body.estimate) if body.estimate else None,
            },
            {"project_slug": project.slug},
        )
    return FindingAck(accepted=True, finding_id=row.id, remaining=max(0, cap - len(existing) - 1))


@router.post("/runs/{id}/capability", response_model=CapabilityDecision, operation_id="postRunCapability")
async def post_run_capability(
    id: str, body: CapabilityRequest, session: Db, claims: OpenRunAuth
) -> CapabilityDecision:
    """An agent asks for a capability it lacks (ADR 0256): granted, pending (a person decides) or refused."""
    run, item, project = await _run_and_item(session, id)
    if project.app_person_id is not None and body.kind != "scope":
        # A capability request carries the agent's words to an administrator (ADR 0401).
        return CapabilityDecision(decision="refused", reason="a person's own app is given no capability")
    if body.kind != "scope":
        return await judge_capability(session, run, item, project, body)
    # A path is the scope change's: same judgement, same human request, answered in this vocabulary.
    scope = await post_scope_change(
        id, ScopeChangeRequestIn(paths=[body.name], justification=body.reason), session, claims
    )
    if scope.decision == "granted":
        return CapabilityDecision(decision="granted", reason=scope.reason or "granted", expires="run")
    verdict = "pending" if scope.decision == "pending" else "refused"
    return CapabilityDecision(decision=verdict, reason=scope.reason or verdict)


@router.post("/runs/{id}/scope-change", response_model=ScopeChangeDecision, operation_id="postScopeChange")
async def post_scope_change(
    id: str, body: ScopeChangeRequestIn, session: Db, claims: OpenRunAuth
) -> ScopeChangeDecision:
    """Scope widening: granted automatically under a threshold, otherwise submitted to a human."""
    run, item, project = await _run_and_item(session, id)
    engine = PolicyEngine(await effective_policy(session, project.id))
    current = list(run.allowed_paths or item.allowed_paths or [])
    new_paths = [p for p in body.paths if not matches_any(p, current)]
    if not new_paths:
        return ScopeChangeDecision(
            decision="granted", allowed_paths=current, reason="already within the scope"
        )
    if is_read_only_scope(run.allowed_paths):
        # An agent that declares `workspace: read` (ADR 0119) never widens its scope: neither the
        # policy's automatic grant nor a human turns a read into a write.
        return ScopeChangeDecision(
            decision="denied",
            allowed_paths=current,
            reason="the agent declares a read-only workspace (`workspace: read`): it writes no file "
            "of the repository; publish a version with `workspace: write` to change code",
        )
    if any(engine.path_denied(p) for p in new_paths):
        return ScopeChangeDecision(
            decision="denied",
            allowed_paths=current,
            reason="paths forbidden by the policy (deny_paths)",
        )
    if engine.scope_auto_grant(new_paths):
        granted = [*current, *new_paths]
        item.allowed_paths = granted
        # The run's `StageInput` too: its runner reads it again before the scope check, so the change
        # it makes under the granted path is kept rather than reverted at the end of the run (#3262).
        widen_run(run, granted)
        return ScopeChangeDecision(decision="granted", allowed_paths=granted, reason="granted automatically")

    # The same step asking again, before a person answered, joins that request (#3262): two rows of the
    # same step and kind left the interpreter unable to tell which one it was waiting for.
    if (open_row := await open_scope_change(session, item.id, run.transition_id)) is not None:
        merge_scope_change(open_row, new_paths, body.justification, run.id)
        return ScopeChangeDecision(decision="pending", allowed_paths=current, reason="sent to a person")
    request_row = new_human_request(
        work_item_id=item.id,
        project_id=project.id,
        transition_id=run.transition_id,
        kind=SCOPE_CHANGE_KIND,
        payload={"paths": new_paths, "justification": body.justification, "run_id": run.id},
    )
    session.add(request_row)
    await session.flush()
    await persist_event(
        session,
        EventType.WORKITEM_HUMAN_REQUESTED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        kind="scope_change",
        paths=new_paths,
    )
    return ScopeChangeDecision(decision="pending", allowed_paths=current, reason="sent to a person")


@router.post("/runs/{id}/question", status_code=status.HTTP_202_ACCEPTED, operation_id="postRunQuestion")
async def post_question(id: str, body: QuestionIn, session: Db, claims: OpenRunAuth) -> dict[str, str]:
    """The agent asks for an arbitration: the run will have to end in `needs_human`."""
    run, item, project = await _run_and_item(session, id)
    request_row = new_human_request(
        work_item_id=item.id,
        project_id=project.id,
        transition_id=run.transition_id,
        kind="question",
        payload={
            "question": body.text,
            "options": body.options,
            **({"recommended": body.recommended, "reason": body.reason} if body.recommended else {}),
            "run_id": run.id,
        },
    )
    session.add(request_row)
    await session.flush()
    await persist_event(
        session,
        EventType.WORKITEM_HUMAN_REQUESTED,
        project_id=project.id,
        work_item_id=item.id,
        project_slug=project.slug,
        subject=item.tracker_key,
        kind="question",
        question=body.text,
    )
    await get_temporal().signal(
        await interpreter_of(item, project),
        "question_asked",
        {"run_id": run.id, "request_id": request_row.id, "text": body.text, "options": body.options},
    )
    return {"status": "accepted", "request_id": request_row.id}


@router.get("/runs/{id}/context", response_model=ContextPack, operation_id="getRunContext")
async def get_context(id: str, session: Db, claims: OpenRunAuth) -> ContextPack:
    run, _, _ = await _run_and_item(session, id)
    if run.context_pack:
        return ContextPack.model_validate(run.context_pack)
    return ContextPack.empty("")


@router.get("/runs/{id}/skills", response_model=RunSkillPage, operation_id="getRunSkills")
async def get_skills(id: str, session: Db, claims: OpenRunAuth, page: Pagination) -> RunSkillPage:
    """The files of the skills that the run's `StageInput` names (ADR 0033), one page at a time (ADR 0206).

    The list is the run's, fixed when it was prepared: the cursor is a position in it, and the runner
    follows `meta.next_cursor` to the end, because it needs them all.

    The runner reads them here, with its run token, then recomputes their fingerprint: the one in
    the `StageInput`, set when the run was prepared, is authoritative. A skill of the project's
    organisation, and of that one only.
    """
    from ..db.models import Skill, SkillVersion

    run, _, project = await _run_and_item(session, id)
    rendered: list[dict[str, Any]] = []
    refs, meta = position_page((run.stage_input or {}).get("skills", []), page)
    for ref in refs:
        version_row = (
            await session.execute(
                select(SkillVersion)
                .join(Skill, Skill.id == SkillVersion.skill_id)
                .where(
                    Skill.org_id == project.org_id,
                    Skill.slug == ref["slug"],
                    SkillVersion.version == ref["version"],
                )
            )
        ).scalar_one_or_none()
        if version_row is None:
            raise not_found("Skill of the run", f"{ref['slug']}@{ref['version']}")
        if version_row.review_status != "approved":
            # Defence in depth (S32-06): prepare_stage never names a version waiting for review.
            raise conflict(f"skill `{ref['slug']}` v{version_row.version} waits for its second reviewer")
        rendered.append(
            {
                "slug": ref["slug"],
                "version": version_row.version,
                "digest": version_row.digest,
                "files": version_row.files,
            }
        )
    return RunSkillPage(items=rendered, meta=meta)


def _declared_inputs(run: Run) -> list[str]:
    return [str(name) for name in ((run.stage_input or {}).get("transition") or {}).get("inputs") or []]


@router.get("/runs/{id}/inputs", response_model=RunInputFilePage, operation_id="getRunInputs")
async def get_inputs(id: str, session: Db, claims: OpenRunAuth, page: Pagination) -> RunInputFilePage:
    """The declared inputs of the run that an earlier step produced, latest revision of each (ADR 0049),
    one page at a time (ADR 0206). The cursor is a position in the list, which the runner follows to the
    end.

    The runner mounts them as files in `.tranibor/inputs/`, so a large report no longer has to fit
    in the prompt. An input nothing has produced yet is simply absent. When the transition declares
    `attachments`, every file handed to the work item is listed too (ADR 0201 §8); a handed name that
    is also a declared input is listed once, the declared input's revision winning."""
    run, item, _ = await _run_and_item(session, id)
    declared = _declared_inputs(run)
    rows: list[ArtifactRecord] = []
    for name in declared:
        if name == ATTACHMENTS_INPUT:
            continue
        row = await latest_artifact(session, item.id, name)
        if row is not None:
            rows.append(row)
    if ATTACHMENTS_INPUT in declared:
        listed = {row.name for row in rows}
        rows.extend(row for row in await handed_artifacts(session, item.id) if row.name not in listed)
    window, meta = position_page(rows, page)
    return RunInputFilePage(
        items=[
            RunInputFile(
                name=row.name,
                version=row.version,
                filename=filename_of(row),
                type=row.type,
                media_type=row.media_type,
                digest=row.digest,
                size=row.size,
            )
            for row in window
        ],
        meta=meta,
    )


@router.get("/runs/{id}/inputs/{name}", operation_id="getRunInputContent")
async def get_input_content(id: str, name: str, session: Db, claims: OpenRunAuth) -> Response:
    """The bytes of a declared input, digest checked; reading it leaves a *read* receipt (S25-04)
    under the digest of what was read. Only the inputs the run's transition declares are served, and
    a handed file only when it declares `attachments` (ADR 0201 §8)."""
    run, item, project = await _run_and_item(session, id)
    declared = _declared_inputs(run)
    row: ArtifactRecord | None
    if name in declared and name != ATTACHMENTS_INPUT:
        row = await latest_artifact(session, item.id, name)
    elif ATTACHMENTS_INPUT in declared:
        row = next((one for one in await handed_artifacts(session, item.id) if one.name == name), None)
    else:
        raise not_found("Declared input of the run", name)
    if row is None:
        raise not_found("Artifact", name)
    try:
        data = await read_content(object_store(), row)
    except ArtifactCorruptedError as exc:
        raise conflict(str(exc)) from exc
    except ObjectStoreError as exc:
        raise conflict(f"input `{name}` cannot be read from the object store: {exc}") from exc
    # An inline value keeps the receipt convention of S25-04 (its canonical JSON); a file, its sha256.
    if row.storage_key is None:
        await record(
            session,
            org_id=project.org_id,
            work_item_id=item.id,
            run_id=run.id,
            stage=run.stage_role,
            outputs={name: value_for_receipt(row, item.documents or {})},
            genre=READ,
        )
    else:
        await record_digests(
            session,
            org_id=project.org_id,
            work_item_id=item.id,
            run_id=run.id,
            stage=run.stage_role,
            digests={name: row.digest},
            genre=READ,
        )
    return Response(content=data, media_type=row.media_type, headers={header("Digest"): row.digest})


@router.put("/runs/{id}/outputs/{name}", response_model=Artifact, operation_id="putRunOutput")
async def put_output(
    id: str,
    name: str,
    request: Request,
    session: Db,
    claims: OpenRunAuth,
    type: Annotated[str, Query(description="a type of the artifact vocabulary (ADR 0049)")],
) -> Artifact:
    """A deliverable the agent wrote in `.tranibor/outputs/` (S31-05, ADR 0049).

    The API hashes the bytes it received and refuses them unless they match the digest the runner
    computed; it stores them in the object store and records a typed artifact revision with its
    *produced* receipt. Idempotent: the same bytes again make no new version. Once the run is
    closed, so are its outputs (`OpenRunAuth`)."""
    run, item, project = await _run_and_item(session, id)
    if type not in ARTIFACT_TYPES:
        raise unprocessable(f"unknown artifact type `{type}`")
    limit = get_settings().artifact_max_bytes
    declared_size = request.headers.get("content-length", "")
    if declared_size.isdigit() and int(declared_size) > limit:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "Artifact too large", f"limit {limit} bytes")
    data = await request.body()
    if len(data) > limit:
        raise ApiError(status.HTTP_413_CONTENT_TOO_LARGE, "Artifact too large", f"limit {limit} bytes")
    received = artifact_digest(data)
    if read_header(request.headers, "Digest") != received:
        raise unprocessable(f"the bytes received hash to {received}, not to the digest announced")
    try:
        row = await store_file(
            session,
            object_store(),
            org_id=project.org_id,
            item=item,
            run=run,
            name=name,
            type_=type,
            data=data,
        )
    except ValueError as exc:
        raise unprocessable(str(exc)) from exc
    except ObjectStoreError as exc:
        raise ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "Object store unavailable", str(exc)) from exc
    await record_digests(
        session,
        org_id=project.org_id,
        work_item_id=item.id,
        run_id=run.id,
        stage=run.stage_role,
        digests={name: row.digest},
        genre=PRODUCED,
    )
    return to_contract(row)


@router.get("/runs/{id}/knowledge", response_model=RunKnowledgePage, operation_id="getRunKnowledge")
async def get_knowledge(id: str, session: Db, claims: OpenRunAuth, page: Pagination) -> RunKnowledgePage:
    """The pinned documents of the `files` knowledge bases the run's `StageInput` names (ADR 0051), one
    base per item and one page at a time (ADR 0206): the cursor is a position in the run's list, which
    the runner follows to the end.

    Exactly the documents pinned when the run was prepared, and only while the base is still served
    to the run's project and, when restricted, readable by the person the run acts for (ADR 0097);
    the runner recomputes the digest before laying them down.
    """
    from ..knowledge.on_behalf import OnBehalf
    from ..knowledge.serving import KnowledgeRefusedError, deliver

    run, item, project = await _run_and_item(session, id)
    on_behalf = OnBehalf.for_run(session, project.org_id, run, item)
    delivered: list[dict[str, Any]] = []
    served = [
        ref for ref in (run.stage_input or {}).get("knowledge", []) if ref.get("mode", "files") == "files"
    ]
    refs, meta = position_page(served, page)
    for ref in refs:
        try:
            delivered.append(await deliver(session, project.org_id, project.slug, ref, on_behalf))
        except KnowledgeRefusedError as refusal:
            raise not_found("Knowledge base of the run", str(ref.get("slug"))) from refusal
    return RunKnowledgePage(items=delivered, meta=meta)


@router.post(
    "/runs/{id}/knowledge/search",
    response_model=KnowledgeSearchResult,
    operation_id="searchRunKnowledge",
)
async def search_knowledge(
    id: str, body: KnowledgeSearchRequest, session: Db, claims: OpenRunAuth
) -> KnowledgeSearchResult:
    """`knowledge_search` of the sidecar (ADR 0051): the `index` bases the run's `StageInput` names,
    and only while they are served to the run's project and, when restricted, readable by the person
    the run acts for (ADR 0097). Answers citations."""
    from dataclasses import asdict

    from ..db.models import KnowledgeBase
    from ..knowledge.backends.router import search
    from ..knowledge.on_behalf import OnBehalf

    run, item, project = await _run_and_item(session, id)
    on_behalf = OnBehalf.for_run(session, project.org_id, run, item)
    slugs = [
        str(ref.get("slug"))
        for ref in (run.stage_input or {}).get("knowledge", [])
        if ref.get("mode") == "index" and body.knowledge_base in (None, ref.get("slug"))
    ]
    bases = [
        base
        for base in (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.org_id == project.org_id, KnowledgeBase.slug.in_(slugs)
                )
            )
        ).scalars()
        if await on_behalf.refusal(base, project.slug) is None
    ]
    # An external base answers for the person the run acts for (ADR 0291): nobody, when none is resolvable.
    result = await search(session, bases, body.query, k=body.k, reader=await on_behalf.reader())
    # What the run was shown, for the grounding guard (ADR 0257 §7): excerpts only, no broadcast.
    if result.hits:
        session.add(
            Event(
                project_id=project.id,
                work_item_id=run.work_item_id,
                type="tranibor.run.knowledge_passages",
                subject=run.id,
                payload={"passages": [h.excerpt[:1500] for h in result.hits[:20]]},
                ts=utcnow(),
            )
        )
    return KnowledgeSearchResult.model_validate(
        {
            "mode": result.mode,
            "hits": [asdict(h) for h in result.hits],
            "unavailable": result.unavailable,
            "lexical_only": result.lexical_only,
            "reranked": result.reranked,
        }
    )


@router.post(
    "/runs/{id}/knowledge/read",
    response_model=KnowledgeReading,
    operation_id="readRunKnowledge",
)
async def read_knowledge(
    id: str, body: KnowledgeReadRequest, session: Db, claims: OpenRunAuth
) -> KnowledgeReading:
    """`knowledge_read` of the sidecar (ADR 0051 decision 33): one document of an `index` base the run's
    `StageInput` names, whole or one section, under the same reach as `knowledge_search` — served to the
    run's project and, when restricted, readable by the person the run acts for (ADR 0097). Anything else
    is 404, the same answer as a document that does not exist."""
    from ..db.models import KnowledgeBase
    from ..knowledge.backends import router as backends
    from ..knowledge.backends.base import IndexMisconfiguredError, IndexUnavailableForReadError
    from ..knowledge.on_behalf import OnBehalf

    run, item, project = await _run_and_item(session, id)
    named = {
        str(ref.get("slug"))
        for ref in (run.stage_input or {}).get("knowledge", [])
        if ref.get("mode") == "index"
    }
    base = (
        (
            await session.execute(
                select(KnowledgeBase).where(
                    KnowledgeBase.org_id == project.org_id, KnowledgeBase.slug == body.knowledge_base
                )
            )
        ).scalar_one_or_none()
        if body.knowledge_base in named
        else None
    )
    on_behalf = OnBehalf.for_run(session, project.org_id, run, item)
    if base is None or await on_behalf.refusal(base, project.slug) is not None:
        raise not_found("Knowledge base of the run", body.knowledge_base)
    try:
        found = await backends.read(
            session, base, body.document_id, body.section, reader=await on_behalf.reader()
        )
    except (IndexUnavailableForReadError, IndexMisconfiguredError) as error:
        # The agent is told the index does not answer, never why: a configuration error is for administrators.
        raise backends.unavailable_error(error) from error
    # Absent, withdrawn or (an external index) not visible to the person the run acts for: one answer.
    if found is None:
        raise not_found("Knowledge document", body.document_id)
    reading = found.reading
    return KnowledgeReading(
        found=reading.found,
        knowledge_base=found.knowledge_base,
        document_id=found.document_id,
        document=found.document,
        filename=found.filename,
        version=found.version,
        section=reading.section,
        heading_path=reading.heading_path,
        text=reading.text,
        characters=reading.characters,
        cut=reading.cut,
        outline=reading.outline,
    )


@router.post(
    "/runs/{id}/memory/search",
    response_model=list[RunMemoryHit],
    operation_id="searchRunMemory",
)
async def search_memory(
    id: str, body: RunMemorySearch, session: Db, claims: OpenRunAuth
) -> list[RunMemoryHit]:
    """`search_memory` of the sidecar (S40-11): the memories the run's `StageInput` names, and no others.

    The run token proves the run; what it may read is what its `StageInput` resolved when it was
    prepared. A label that is not one of them is 404. Each memory is searched under the read timeout.
    """
    from ..services.memory_access import search_run_memories

    run, _, project = await _run_and_item(session, id)
    policy = await effective_policy(session, project.id)
    if not policy.memory.enabled:
        return []
    organisation = await session.get(Organization, project.org_id)
    org_slug = organisation.slug if organisation is not None else ""
    hits = await search_run_memories(
        session,
        run,
        project,
        org_slug,
        body.query,
        body.k,
        body.memory,
        policy.memory.read_timeout_ms / 1000 * 10,
    )
    return [RunMemoryHit.model_validate(hit) for hit in hits]


def _body_given(run: Run, item: WorkItem) -> str:
    """The body as the step was given it when it started with messages received since the request
    (S112-64): what arrives while it runs was read by no guard, and is not served to it."""
    given = str(((run.stage_input or {}).get("work_item") or {}).get("body") or "")
    if work_item_messages.HEADING in given:
        return given
    return body_for_a_model(item) or ""


@router.get("/runs/{id}/ticket", response_model=RunTicket, operation_id="getRunTicket")
async def get_ticket(id: str, session: Db, claims: OpenRunAuth) -> RunTicket:
    """The work item as the run sees it. `spec_markdown` and `plan_markdown` are earlier steps'
    outputs, so they follow the same rule as `/inputs/{name}` (ADR 0077 §4): served only when the
    run's transition declares them, and only what is served leaves a *read* receipt (S25-04)."""
    run, item, project = await _run_and_item(session, id)
    documents = item.documents or {}
    declared = set(_declared_inputs(run))
    served = {name: documents.get(name) for name in PROMPT_DOCUMENTS if name in declared}
    # What the run reads here, under the fingerprint of what it reads (S25-04): the exact revision.
    await record(
        session,
        org_id=project.org_id,
        work_item_id=item.id,
        run_id=run.id,
        stage=run.stage_role,
        outputs=served,
        genre=READ,
    )
    return RunTicket(
        key=item.tracker_key,
        title=title_for_a_model(item),
        body=_body_given(run, item),
        fields=dict(item.fields or {}),
        # A script step reads what is set for its project (S112-75); an agent has it in its prompt.
        settings=await settings_for_steps(session, project) if (run.stage_input or {}).get("job") else None,
        url=item.url,
        spec_markdown=served.get("spec_markdown"),
        plan_markdown=served.get("plan_markdown"),
        comments=[
            RunTicketComment(author=c.get("author", ""), body=c.get("body", ""), ts=c.get("ts", utcnow()))
            for c in documents.get("comments", [])
        ],
    )


@router.post("/runs/{id}/git-token", response_model=GitToken, operation_id="postRunGitToken")
async def post_git_token(id: str, session: Db, claims: OpenRunAuth) -> GitToken:
    """The run's git token (docs/security.md: "issued per run, repository scope, 1 h, in memory").

    The page promised it, the code did not do it: the runner cloned without credentials, and a
    private repository (the dev tenant's sandbox, on 08/10) answered "Repository not found" on every
    run (S22-07). The token is an installation token of the App, restricted to the run's ONLY
    repository and to `contents: write`; without an App it is null and the run clones without.

    On GitLab (#1289), when the run's repository is the project of the project's GitLab `scm` connector,
    the token is a project access token of that project, `write_repository` only, named after the run and
    revoked when it ends (`services.gitlab_run_token`). Any other forge, or a GitLab repository no connector
    of the project serves, gets null.

    A scope of several repositories (ADR 0275 §8) gets one token per owner, in `grants`
    (`services.git_grants`): every owner claimed by the organisation, or 409 `owner_unclaimed`.
    """
    from datetime import UTC, datetime

    import httpx
    from tranibor_adapters.github import RUNNER_PERMISSIONS, GitHubAppAuth

    from ..services import github_app_credentials
    from ..services.git_grants import github_repository, scope_git_token
    from ..services.github_app import claimed_installation_for, implicit_claim_enabled
    from ..services.gitlab_run_token import gitlab_run_token

    run, _item, project_row = await _run_and_item(session, id)
    delivery = (run.stage_input or {}).get("delivery") or {}
    url = str((delivery.get("repo") or {}).get("url") or "")
    repository = github_repository(url)
    scope = [m for m in delivery.get("repositories") or [] if isinstance(m, dict)]
    members = [str(m.get("url") or "") for m in scope]
    if len(members) > 1:
        read_only = [str(m.get("url") or "") for m in scope if m.get("access") == "read"]
        return await scope_git_token(session, project_row.org_id, members, repository, read_only)
    if repository is None and url and (gitlab := await gitlab_run_token(session, run, project_row, url)):
        return gitlab
    # The deployment's App: its settings, else the one registered from a manifest (ADR 0167).
    app = await github_app_credentials.refresh(session)
    if repository is None or app is None:
        return GitToken(token=None, repository=repository)
    # The installation THIS organisation claimed on the repository's owner, never another's (ADR 0073).
    # Without a claim, a single-organisation instance still discovers it from the repository; with
    # several organisations a repository outside the claims gets no token.
    owner = repository.split("/", 1)[0]
    claimed = await claimed_installation_for(session, project_row.org_id, owner)
    if claimed is None and not await implicit_claim_enabled(session):
        return GitToken(token=None, repository=repository)
    auth = GitHubAppAuth(
        app_id=app.app_id,
        private_key=app.private_key,
        pinned_installation=claimed.id if claimed else None,
        pinned_account=owner if claimed else None,
    )
    async with httpx.AsyncClient(timeout=20) as client:
        # Clone and push its branch: `contents: write`, nothing else; the platform opens the PR.
        installation_token = await auth.token_for(
            client, repository, permissions=RUNNER_PERMISSIONS, ttl_s=3600
        )
    return GitToken(
        token=installation_token.token,
        expires_at=datetime.fromtimestamp(installation_token.expires_at, tz=UTC),
        repository=repository,
    )


@router.get("/runs/{id}/ci-logs", response_model=CiLogs, operation_id="getRunCiLogs")
async def get_ci_logs(
    id: str, session: Db, claims: OpenRunAuth, tail: int = Query(default=500, le=5000)
) -> CiLogs:
    """Logs of the last CI failure, for the `fix_ci` role."""
    _run, item, _project = await _run_and_item(session, id)
    documents = item.documents or {}
    logs = str(documents.get("ci_logs", ""))
    return CiLogs(logs="\n".join(logs.splitlines()[-tail:]), ref=documents.get("ci_ref"))


#: The frame tool that reads what the run proposed (ADR 0251 §2), as the injection guard names its source.
GET_ACTION = SimpleNamespace(name="get_action")


@router.get("/runs/{id}/actions/{action}", response_model=RunAction, operation_id="getRunAction")
async def get_run_action(id: str, action: str, session: Db, claims: OpenRunAuth) -> RunAction:
    """An action THIS run proposed through a tool, and what became of it (ADR 0251 §2, the frame tool
    `get_action`): its status, its decisions (who decided is a role), a rejection's reason, the result or
    the error once settled. Any other action answers 404, whoever proposed it. A person's reason and a
    server's result are text from outside the frame: the injection guard reads them like a tool's result,
    and `block` withholds them."""
    from ..services.broker import proposed_by_run

    run, _item, project = await _run_and_item(session, id)
    seen = await proposed_by_run(session, run, action)
    if seen is None:
        raise not_found("Action", action)
    outside = {"reason": seen["reason"], "result": seen["result"], "error": seen["error"]}
    code, _guarded, suspicions = await _injection_guard(session, run, project, GET_ACTION, 200, outside)
    if code == 451:
        withheld = f"withheld: suspected injection in what {GET_ACTION.name} would show — a human reviews it"
        seen.update(reason=withheld if seen["reason"] else None, result=None, error=withheld)
    return RunAction(**seen, suspicions=suspicions)


# ───────────────────────── tool catalogue ─────────────────────────
#
# An agent that works a case needs third-party APIs, and those APIs have keys. Giving them to it
# would give it the means to spend without a cap, to exfiltrate in a commit, or to keep them.
# So it names a tool; the platform builds the request, injects the key, and counts the call.
# Its own egress stays closed.


async def _extension_tools(
    session: Any, run: Run, project: Project, taken: set[str]
) -> dict[str, tuple[str, dict[str, Any]]]:
    """{name: (extension, MCP tool)} of the providers the extensions declare (`services.extension_tools`).
    Kept under this name: a patch on it (a test, an edition package) is seen by the run's tool routes."""
    return await extension_tools(session, run, project, taken)


def _announced(plugin: str, tool: dict[str, Any]) -> dict[str, Any]:
    """An extension's tool as the agent sees it: the platform's own keys are not the agent's business."""
    own = {k: v for k, v in tool.items() if k not in {"result_max_bytes", ACCESS_KEY}}
    return _run_tool(own, extension_access(plugin, tool))


def _run_tool(
    entry: dict[str, Any],
    access: str,
    output_schema: dict[str, Any] | None = None,
    *,
    conditional: bool = False,
) -> dict[str, Any]:
    """An entry of the run's tool list: MCP's keys, MCP's `readOnlyHint` (true for a read only, and not for
    a read some of whose calls a person decides, ADR 0250 §5), the access the platform knows, and the output
    schema the operation declares, when it declares one."""
    own = entry.get("annotations")
    annotations = {
        **(own if isinstance(own, dict) else {}),
        "readOnlyHint": access == "read" and not conditional,
    }
    listed = {**entry, "annotations": annotations, ACCESS_KEY: access}
    if output_schema:
        listed["outputSchema"] = output_schema
    return listed


def canonical_json(value: Any) -> bytes:
    """The canonical JSON of a value: sorted keys, compact separators, UTF-8."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return text.encode("utf-8")


def json_sha256(value: Any) -> str:
    """The SHA-256 of the canonical JSON of a value (`canonical_json`)."""
    return hashlib.sha256(canonical_json(value)).hexdigest()


@router.get("/runs/{id}/tools", operation_id="getRunTools")
async def get_tools(id: str, session: Db, claims: OpenRunAuth) -> dict[str, Any]:
    """The tools THIS run can call, in MCP format (`name`, `description`, `inputSchema`), each with
    `annotations.readOnlyHint`, its access (`x-tranibor-access`: `read`, `write`, `approval`) and the
    `outputSchema` its operation declares (ADR 0122).
    A catalogue tool and the web tools read: a catalogue tool that may write is not listed, and its call is
    refused."""
    run, _item, project = await _run_and_item(session, id)
    # What the run's agent version closes (ADR 0127) is decided in `tool_reach`, which the access
    # endpoint reads too; a run with no registry agent keeps the project's tools.
    reach = await tool_reach(
        session, run, project, await spec_of_run(session, run, project), list_extensions=_extension_tools
    )
    catalogue_tools, from_extensions, brokered = reach.catalogue, reach.extensions, reach.brokered
    # The governed way to read the web (S40-01f, ADR 0070): offered when the run's network allows a host.
    # Its name cannot be taken by another tool: a masked tool is an agent calling the wrong one.
    web = [web_fetch.announcement()] if reach.fetch else []
    # The governed way to search (S40-01g, ADR 0083): offered when a backend the ceiling accepts serves
    # the project. Its name is reserved the same way.
    if reach.search:
        web.append(web_search.announcement())
    # A project's verification account (ADR 0312 §3): offered to the run whose role its connector names.
    account = await verification_fetch.account_of(session, run, project)
    if account is not None:
        web.append(verification_fetch.announcement(account))
    for builtin in web:
        taken = str(builtin["name"])
        if taken in brokered or taken in from_extensions or any(o.name == taken for o in catalogue_tools):
            raise conflict(f"tool `{taken}` is built in: another tool cannot take its name")
    return {
        "tools": [
            *(
                _run_tool(
                    {"name": o.name, "description": o.description, "inputSchema": o.input_schema}, "read"
                )
                for o in catalogue_tools
            ),
            *(_announced(extension, tool) for extension, tool in from_extensions.values()),
            *(
                _run_tool(
                    tool.announcement(),
                    tool.access,
                    tool.operation.output_schema,
                    conditional=tool.conditional,
                )
                for tool in brokered.values()
            ),
            *(_run_tool(builtin, "read") for builtin in web),
        ]
    }


#: Who made a tool call (ADR 0122 §4): the agent's MCP client, a script through the runner's tool
#: bridge, a job step. Attribution only: no authorisation reads it.
TOOL_ORIGIN_HEADER = header("Tool-Origin")
TOOL_ORIGINS = ("model", "script", "job")
#: The origin of a job step's calls, which the API reads from the run, never from the call (S57-06).
JOB_ORIGIN = "job"
#: The origin of a recipe's calls (ADR 0334 §2): read from the run and its work item, never sent by a call, so
#: it is not one of the header's values.
RECIPE_ORIGIN = recipe_tools.ORIGIN
#: The SHA-256 of the script that made the call, as the runner's tool bridge knows it.
SCRIPT_HEADER = header("Script")
_SHA256 = re.compile(r"[0-9a-f]{64}")


def _call_origin(origin: str | None, script: str | None) -> tuple[str, str | None]:
    """The door a call came through and its script's digest, read from the request's headers.

    Absent, the origin is `model`, what the run's tool server sends. A value outside the contract
    is a 400 problem: an attribution nobody can read back is worse than none."""
    if origin is not None and origin not in TOOL_ORIGINS:
        detail = f"{TOOL_ORIGIN_HEADER} must be one of {', '.join(TOOL_ORIGINS)}, not {origin[:40]!r}"
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "Tool origin refused",
            detail,
            errors=[{"code": "tool_origin_refused", "loc": ["header", TOOL_ORIGIN_HEADER], "msg": detail}],
        )
    if script is not None and _SHA256.fullmatch(script) is None:
        detail = f"{SCRIPT_HEADER} must be a SHA-256 in 64 lowercase hexadecimal characters"
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "Script digest refused",
            detail,
            errors=[{"code": "script_digest_refused", "loc": ["header", SCRIPT_HEADER], "msg": detail}],
        )
    return origin or "model", script


def _refuse_past_the_cap(cap: int | None, already_called: int) -> None:
    """429 for a call past the run's cap of tool calls (S57-03)."""
    if cap and already_called >= cap:
        raise ApiError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Tool call cap reached",
            f"this run has already called {already_called} tools (cap {cap})",
        )


def _attributed(
    run: Run, item: WorkItem, origin: str, script_sha256: str | None
) -> tuple[str, str | None, recipe_tools.RecipeRun | None]:
    """The door the API records for a call of `run` (S57-06): what the call says, checked against
    what the API knows of the run.

    A job step's calls are `job` whatever the call says: the API reads it from the run, which the
    orchestrator wrote and the run cannot rewrite, so a job needs no header and cannot pass for
    another door. A script digest it sends is not kept: a digest names a script the runner's tool
    bridge journaled, and a job step has no bridge (its command's digest is on the run already).
    A run that is not a job step claiming `job` is a 400 problem, as an origin outside the contract
    is: the API knows the attribution false, and booking it would make the ledger lie. Neither rule
    decides what a call may do: every refusal of the route is the same for every door (ADR 0122 §2).

    A recipe's job step (ADR 0334 §2, `recipe`) is `recipe` with the digest of the script its work item
    holds, which the API computed: the script the person confirmed, whatever the call says. The recipe
    is returned too: its run has its own cap and its own identity."""
    from ..services.broker import is_job_step

    recipe = recipe_tools.recipe_of_run(run, item)
    if recipe is not None:
        return RECIPE_ORIGIN, recipe.digest, recipe
    if is_job_step(run):
        return JOB_ORIGIN, None, None
    if origin == JOB_ORIGIN:
        detail = f"run {run.id} is not a job step: `{JOB_ORIGIN}` is the origin of a job step's calls"
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "Tool origin refused",
            detail,
            errors=[{"code": "tool_origin_refused", "loc": ["header", TOOL_ORIGIN_HEADER], "msg": detail}],
        )
    return origin, script_sha256, None


def _traced_tool_call(
    endpoint: Callable[..., Awaitable[dict[str, Any]]],
) -> Callable[..., Awaitable[dict[str, Any]]]:
    """Every call of the tool route is an `execute_tool` span of the run's trace (ADR 0018).

    Opened before anything is checked, so a refused call is a span too, with its error status.
    """

    @functools.wraps(endpoint)
    async def traced(*args: Any, **kwargs: Any) -> dict[str, Any]:
        with telemetry.tool_span(kwargs["id"], kwargs["name"]):
            outcome = await endpoint(*args, **kwargs)
            telemetry.record_tool_call(status_code=int(outcome["status_code"]))
            return outcome

    return traced


def _refuse_a_denied_tool(reach: Any, name: str) -> None:
    """A tool a `deny` rule took out of the listing is refused with the rule, not answered as unknown."""
    for closed in reach.refused:
        if closed.name == name and (closed.reason or "").startswith("denied by"):
            raise ApiError(
                status.HTTP_403_FORBIDDEN, "Denied by a permission rule", f"tool `{name}` is {closed.reason}"
            )


def _refuse_a_held_definition(reach: Any, name: str) -> None:
    """An operation the run names and has a right to, closed because its server changed its definition, is
    refused with that reason (ADR 0254 §3). One it does not name, or that anything else closes, is not in
    `reach.held`: it stays unknown."""
    if name not in reach.held:
        return
    connector = name.removesuffix(f"__{reach.held[name][1]}")
    raise conflict(
        f"tool `{name}`: its server changed the operation's definition, so the operation is closed until an "
        f"administrator of the organisation reviews the new definition and reopens it, among the operations "
        f"of the connector `{connector}`",
        extra={"code": "definition_held"},
    )


async def _permission_of_the_call(
    session: Any, run: Run, project: Project, name: str, brokered: dict[str, Any], arguments: dict[str, Any]
) -> Decision:
    """What the permission rules say of this call (ADR 0257): a `deny` refuses it; an `ask` with no grant of
    the run goes to a person where the call proposes an action (a connector's operation), and is refused
    with the way to ask (`request_capability`) for any other tool."""
    tool = brokered.get(name)
    connector = (tool.connector.type, tool.operation.name) if tool is not None else None
    call = tool_call(name, connector, arguments)
    decision = judged(
        call,
        await levels_for(session, project, await spec_of_run(session, run, project)),
        await grants_of(session, run),
    )
    if decision.effect == "deny":
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "Denied by a permission rule",
            f"tool `{name}` is denied by {decision.sentence()}",
        )
    if decision.effect == "ask" and tool is None:
        kind, asked = capability_of(call)
        raise ApiError(
            status.HTTP_403_FORBIDDEN,
            "A person must approve this tool",
            f"tool `{name}` asks a person first ({decision.sentence()}): "
            f"call `request_capability` with kind `{kind}` and name `{asked}`",
        )
    return decision


def _unknown_tool(project: Project, name: str) -> dict[str, Any]:
    """A tool the run is not offered: not found, without telling "unknown" from "not allowed" (an agent has
    no business discovering the deployment's catalogue by trying names). A person's own app is answered with
    a typed refusal instead (ADR 0401)."""
    if project.app_person_id is None:
        raise not_found("Tool", name)
    connector = name.partition("__")[0]
    code = "not_a_read_of_the_app" if connector in (project.app_agreed or {}) else "not_a_need_of_the_app"
    said = f"{code}: `{name}` is not among what the app of this project may call"
    return {"status_code": 403, "result": {"error": said, "type": code}}


@router.post("/runs/{id}/tools/{name}", operation_id="callRunTool")
@_traced_tool_call
async def call_tool(
    id: str,
    name: str,
    body: dict[str, Any],
    session: Db,
    claims: OpenRunAuth,
    tool_origin: Annotated[str | None, Header(alias=TOOL_ORIGIN_HEADER)] = None,
    script: Annotated[str | None, Header(alias=SCRIPT_HEADER)] = None,
) -> dict[str, Any]:
    """Call a tool of the catalogue or of an extension for the run, and record it in the cost ledger.

    The origin headers are read here and recorded on the span, the ledger line and the event,
    nowhere else: the call is governed the same way whatever door it came through (ADR 0122 §2)."""
    origin, script_sha256 = _call_origin(tool_origin, script)
    run, item, project = await _run_and_item(session, id)
    # A recipe's job step (ADR 0334 §2): its door, its own cap, its person's identity.
    origin, script_sha256, recipe = _attributed(run, item, origin, script_sha256)
    # On the span from here on: a call refused below is a span with its door too.
    telemetry.record_tool_origin(origin, script_sha256)
    if recipe is not None and (replay := recipe_replays.replay_of(item)) is not None:
        # A replay's call is answered from the trace of the run it replays, and never sent (ADR 0341 §3).
        return await recipe_replays.answer(
            session,
            run=run,
            item=item,
            project=project,
            replay=replay,
            recipe=recipe,
            name=name,
            body=body or {},
        )
    reach = await tool_reach(
        session,
        run,
        project,
        await spec_of_run(session, run, project),
        list_extensions=_extension_tools,
        include_writers=True,
    )
    from_catalogue, from_extensions, brokered = reach.catalogue, reach.extensions, reach.brokered
    _refuse_a_denied_tool(reach, name)
    _refuse_a_held_definition(reach, name)
    catalogue_tool = next((o for o in from_catalogue if o.name == name), None)
    is_web = name == web_fetch.TOOL_NAME and reach.fetch
    is_search = name == web_search.TOOL_NAME and reach.search
    # A project's verification account, for the run whose role its connector names alone (ADR 0312 §3).
    account = (
        await verification_fetch.account_of(session, run, project)
        if name == verification_fetch.TOOL_NAME
        else None
    )
    if (is_web or is_search or account is not None) and (
        catalogue_tool is not None or name in from_extensions or name in brokered
    ):
        raise conflict(f"tool `{name}` is built in: another tool cannot take its name")
    if (
        catalogue_tool is None
        and name not in from_extensions
        and name not in brokered
        and not (is_web or is_search or account is not None)
    ):
        return _unknown_tool(project, name)

    permission = await _permission_of_the_call(session, run, project, name, brokered, body or {})
    engine = PolicyEngine(await effective_policy(session, project.id))
    cap = recipe_tools.call_cap(engine.max_tool_calls_per_run(), recipe)
    # Counted under the run's lock, and this call's place taken before it leaves: calls of one run
    # made at once (a script through the tool bridge) cannot all pass at `cap - 1` (S57-03).
    slot = await take_tool_call_slot(session, run, name, cap)
    already_called = slot.already_called
    _refuse_past_the_cap(cap, already_called)

    suspicions: list[dict[str, str]] = []
    price_usd = 0.0
    # A call that sends data out from a run that read a restricted base needs a person, whatever the
    # operation's policy says (ADR 0253 §1, ADR 0114). Read before any connection is given back.
    restricted_export = await _restricted_export(session, run, brokered.get(name))
    # A call whose arguments match a level's condition needs a person, this call only (ADR 0250 §4).
    approval_reason = brokered[name].approval_for(body or {}) if name in brokered else None
    #: What the event says of a search query: its fingerprint and its length, never its text (ADR 0015).
    about_query: dict[str, Any] = {}
    #: The engine a search is booked to, which knows whether the question left and for which others.
    searched: web_search.Backend | None = None
    trace_id: str | None = None
    # Every external call below runs with no connection of this request (#1354): the request's
    # transaction commits before the call leaves (`outside_the_transaction`) — the place above is
    # committed already, and nothing read or written since needs the call's outcome to be kept —, and
    # the call's line is booked after it, in the transaction its return begins, under the same scope.
    allow_release_during_calls(session)
    try:
        if is_search:
            code, result_body, provider, price_usd, about_query, searched = await _web_search(
                session, run, project, body or {}
            )
            price_eur = 0.0
            result_body = _bounded_web(run, result_body)
            code, result_body, suspicions = await _injection_guard(
                session, run, project, SimpleNamespace(name=name), code, result_body
            )
        elif account is not None:
            code, result_body, provider, suspicions = await _verification_fetch(
                session, run, project, account, body or {}
            )
            price_eur = 0.0
        elif is_web:
            code, result_body, provider = await _web_fetch(session, run, project, body or {})
            price_eur = 0.0
            result_body = _bounded_web(run, result_body)
            code, result_body, suspicions = await _injection_guard(
                session, run, project, SimpleNamespace(name=name), code, result_body
            )
        elif catalogue_tool is not None:
            code, result_body, suspicions = await _call_the_catalogue(
                session, run, project, catalogue_tool, body or {}
            )
            provider, price_eur = catalogue_tool.provider, catalogue_tool.price_eur
        elif (
            name in brokered
            # A recipe's write is never proposed one by one: its run's batch is (ADR 0334 §4), below.
            and not (recipe is not None and brokered[name].is_write)
            and (
                brokered[name].needs_approval
                or restricted_export
                or permission.effect == "ask"
                or approval_reason is not None
            )
            # A read a scheduled run may not make is refused by the read's own path, never proposed.
            and not (recipe is not None and await task_reads.off_schedule(session, run, brokered[name]))
        ):
            # Under approval (ADR 0035), a call that sends data out after a restricted read (ADR 0253
            # §1), or a rule of ADR 0257 that asks first: the call PROPOSES the action; nothing goes to
            # the server. The proposal counts against the run's cap, so that a loop does not fill the
            # inbox.
            code, result_body, suspicions = await _propose_by_the_broker(
                session,
                run,
                project,
                brokered[name],
                body or {},
                restricted_export=restricted_export,
                approval_reason=approval_reason,
            )
            provider, price_eur = f"mcp:{brokered[name].connector.name}", 0.0
        elif name in brokered and brokered[name].is_write:
            # A write, even an allowed one, is a governed action (#241): done once, journaled,
            # compensable, played by the `ActionWorkflow`. Its price is counted when it is born.
            code, result_body, suspicions, created = await _write_by_the_broker(
                session, run, project, brokered[name], body or {}, recipe=recipe, item=item
            )
            provider, price_eur, trace_id = (
                f"mcp:{brokered[name].connector.name}",
                0.0,
                _trace_id_sent(brokered[name], run),
            )
            price_usd = (brokered[name].operation.price_usd or 0.0) if created else 0.0
        elif name in brokered:
            code, result_body, suspicions = await _read_by_the_broker(
                session, run, project, brokered[name], body or {}, recipe=recipe is not None
            )
            provider, price_eur, trace_id = (
                f"mcp:{brokered[name].connector.name}",
                0.0,
                _trace_id_sent(brokered[name], run),
            )
            price_usd = brokered[name].operation.price_usd or 0.0
        else:
            extension, extension_tool = from_extensions[name]
            code, result_body, suspicions = await _call_the_extension(
                session, run, project, name, extension, extension_tool, body or {}
            )
            provider, price_eur = f"greffon:{extension}", 0.0  # lang: fr-ok — persisted cost provider, S45-39
    except BaseException:
        # A call that fails is not booked, as it never was: its place is given back.
        await slot.give_back(session)
        raise
    # A call the organisation's network policy stopped never reached the server: it is not counted
    # against the per-host rate either, or an agent that keeps retrying would never recover (ADR 0070).
    # A search query or a fetch address refused for what it holds was not sent either (ADR 0083 §5).
    refused_by_network = _never_left(result_body, searched)
    # The booking commits here: the call's line, its place given back, the budget's alerts and the
    # event, whose `pg_notify` leaves with the same commit (ADR 0085); all are kept or none. After an
    # external call it is a transaction of its own, begun in the scope the call left with (#1354).
    try:
        session.add_all(
            _lines_of_the_call(
                CostLedger(
                    project_id=project.id,
                    work_item_id=item.id,
                    run_id=run.id,
                    # `ts` has no model-side default: the column is NOT NULL and forgetting it
                    # fails the INSERT, not the read.
                    ts=utcnow(),
                    kind="tool",
                    provider=provider,
                    model=name,
                    cost_eur=price_eur,
                    cost_usd=price_usd,
                    stage_role=run.stage_role,
                    **await dimensions_of(session, run.id),
                    # Which door the call came through (S57-06, ADR 0122 §4): what `group_by=origin`
                    # reads.
                    origin=origin,
                    script_sha256=script_sha256,
                ),
                left=not refused_by_network,
                searched=searched,
            )
        )
        # The provisional line goes with this transaction, which holds the call's own line (if any).
        await slot.settle(session)
        if _spends_the_organisation_s_money(run, 0.0 if refused_by_network else price_usd):
            await check_after_spend(session, run.id)
        await persist_event(
            session,
            EventType.TOOL_CALLED,
            project_id=project.id,
            work_item_id=item.id,
            project_slug=project.slug,
            subject=run.id,
            tool=name,
            provider=provider,
            status_code=code,
            # Provenance: WHAT went in and WHAT came back, as digests of the canonical JSON — the event
            # keeps no payload, but a result that is later disputed can be matched to the bytes served.
            request_sha256=json_sha256(body or {}),
            # The response's digest, and what it weighs (S57-01, ADR 0122): the size of the same canonical
            # bytes, the measure of what a round trip puts back into the model's context.
            **_served(result_body),
            # Which door the call came through (ADR 0122 §4), and the script's digest when one made it.
            origin=origin,
            **({"script_sha256": script_sha256} if script_sha256 is not None else {}),
            # What a recipe's run page says of the call (S102-08, ADR 0334 §9), never what it carried.
            **_call_audit(brokered.get(name), result_body),
            # The W3C trace id the connector received with this call (ADR 0169 §6): what finds the call in
            # the remote system's logs. Only for a call that left for a connector, and never refused by the
            # network policy before it did.
            **({"trace_id": trace_id} if trace_id and not refused_by_network else {}),
            **_member_audit(),
            **about_query,
        )
        # A recipe's run keeps what each call answered, masked and bounded (ADR 0341 §1): its trace.
        await recipe_traces.record_call(
            session,
            recipe=recipe,
            org_id=project.org_id,
            item=item,
            run=run,
            tool=name,
            access="write" if name in brokered and brokered[name].is_write else "read",
            arguments=body or {},
            status_code=code,
            result=result_body,
        )
        await session.commit()
    except Exception as failure:
        # The call was made and its line is not booked: said here, with what the line would have
        # held, besides the 500 the caller gets. The place taken before the call stays committed, so
        # the run's cap still counts the call until the sweep (`IN_FLIGHT_STALE_AFTER`): one call
        # fewer for the run, never one more (S57-03).
        logger.warning(
            "tool_call.not_booked",
            run_id=run.id,
            project=project.slug,
            tool=name,
            provider=provider,
            status_code=code,
            cost_eur=price_eur,
            cost_usd=price_usd,
            error=type(failure).__name__,
        )
        raise
    telemetry.record_tool_call(
        status_code=code,
        provider=provider,
        project=project.slug,
        work_item=item.tracker_key,
        stage=run.stage_role,
    )
    return {
        "status_code": code,
        "result": result_body,
        "remaining": max(0, cap - already_called - 1) if cap else None,
        **({"suspicions": suspicions} if suspicions else {}),
        # Said for every call, `null` when nothing was bounded: what a caller reads does not change
        # shape with its door (ADR 0122 §2).
        "result_max_bytes": _result_bound(run, name, catalogue_tool, brokered, from_extensions),
    }


def _served(result_body: Any) -> dict[str, Any]:
    """The digest of the canonical JSON a call answered and its size, as its `tool.called` event keeps it."""
    served = canonical_json(result_body)
    return {"response_sha256": hashlib.sha256(served).hexdigest(), "response_bytes": len(served)}


def _never_left(result_body: Any, searched: web_search.Backend | None) -> bool:
    """Whether the call was stopped before anything was sent (see `call_tool`): then it has no ledger line.
    A search knows it for itself, whatever its refusal reads (ADR 0386 §4, amended): an engine's own 429 is
    `rate_limited` too and answers a question that was sent, and a key that could not be read is `upstream`
    like an engine's failure and sent nothing."""
    if searched is not None:
        return not searched.asked
    return isinstance(result_body, dict) and result_body.get("type") in {
        "network_policy",
        "rate_limited",
        "query_redacted",
        "url_redacted",
    }


#: What the line of another engine a search was sent to keeps of the call's own line: where it was spent
#: and through which door, never the run nor a person. The readers that count a person's activity or a
#: run's calls take a line that names one for a call or a turn of theirs.
_SPENT_BY = (
    "project_id",
    "work_item_id",
    "stage_role",
    "agent_slug",
    "agent_version",
    "workflow_name",
    "workflow_version",
    "origin",
    "script_sha256",
)


def _lines_of_the_call(
    line: CostLedger, *, left: bool, searched: web_search.Backend | None
) -> list[CostLedger]:
    """The ledger lines a tool call books: its own (`line`) when it left, and, for a search, one for each
    other engine the question was sent to, spent where `line` is but naming no run: the run made one call,
    and each engine's rate counts every question that left (ADR 0386 §4, amended)."""
    lines = [line] if left else []
    if searched is not None:
        lines += web_search.lines_of_the_others_asked(
            searched, **{name: getattr(line, name) for name in _SPENT_BY}
        )
    return lines


def _spends_the_organisation_s_money(run: Run, booked_usd: float) -> bool:
    """Whether a tool call's booking runs the budget checks (S29-04, S27-09).

    A run on its work owner's own subscription (ADR 0264 §7) runs them only for a call it booked USD for:
    its free calls (a tool at 0, or a call refused before it left, which books no line whatever its
    operation's price) spent nothing of the organisation's, and raise no alert and suspend no agent, where
    the agent's gateway runs may have left it past its monthly cap. A run on the gateway runs them for every
    call, as before."""
    return booked_usd > 0 or run.credential != RunCredential.SUBSCRIPTION.value


def _bounded_web(run: Run, result_body: Any) -> Any:
    """A built-in web tool's answer as the agent may read it (#1383): a page or a search's results are
    third-party text, masked and bounded like a broker read (`bounded_result`, the platform's default
    bound, the page's text kept up to it with the marker), a job step's masked only (S40-13b); a
    refusal, the platform's own JSON, as it is."""
    from ..services.broker import bounded_result

    if isinstance(result_body, dict) and isinstance(result_body.get("content"), list):
        return bounded_result(result_body, cut=run.backend != "job")
    return result_body


def _result_bound(
    run: Run,
    name: str,
    catalogue_tool: Any,
    brokered: dict[str, Any],
    from_extensions: dict[str, tuple[str, dict[str, Any]]],
) -> int | None:
    """The bound the API held a call's result to, which its answer states (`result_max_bytes`, #1383),
    so that the run's tool server cuts what it shows the model where a script's client stops reading:
    the cap of the catalogue entry, the operation or the plugin tool (`result_limit`), the platform's
    default for a built-in web tool. None when nothing was bounded: a proposal under approval is the
    platform's own words, a job step's read is masked, never cut (S40-13b)."""
    from ..services.broker import result_limit

    if catalogue_tool is not None:
        return result_limit(catalogue_tool.result_max_bytes)
    if name in brokered:
        tool = brokered[name]
        if tool.needs_approval or (not tool.is_write and run.backend == "job"):
            return None
        return result_limit(tool.operation.result_max_bytes)
    if name in from_extensions:
        extension, declared = from_extensions[name]
        return result_limit(extension_result_cap(extension, declared))
    return None if run.backend == "job" else result_limit()


async def _web_fetch(
    session: Any, run: Run, project: Project, arguments: dict[str, Any]
) -> tuple[int, Any, str]:
    """`web_fetch` (S40-01f): arguments checked against the announced schema BEFORE anything is read
    (400, nothing counted by the schema), then the governed read (`services/web_fetch.py`)."""
    import jsonschema

    try:
        jsonschema.validate(arguments, web_fetch.INPUT_SCHEMA)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "Arguments refused",
            f"argument refused by the schema of web_fetch at {where}: {exc.message}",
        ) from exc
    return await web_fetch.fetch(
        session, WebCaller.for_run(run, project), arguments, fakes=get_settings().fakes
    )


async def _verification_fetch(
    session: Any, run: Run, project: Project, account: Any, arguments: dict[str, Any]
) -> tuple[int, Any, str, list[dict[str, str]]]:
    """`verification_fetch` (ADR 0312 §3): arguments checked against the announced schema BEFORE the account
    is opened (400), then the signed-in read, audited and redacted (`services/verification_fetch.py`), bounded
    and read by the injection guard as a web page is."""
    import jsonschema

    try:
        jsonschema.validate(arguments, verification_fetch.INPUT_SCHEMA)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "Arguments refused",
            f"argument refused by the schema of {verification_fetch.TOOL_NAME} at {where}: {exc.message}",
        ) from exc
    code, result_body, provider = await verification_fetch.fetch(
        session, run, project, account, arguments, fakes=get_settings().fakes
    )
    guarded = await _injection_guard(
        session,
        run,
        project,
        SimpleNamespace(name=verification_fetch.TOOL_NAME),
        code,
        _bounded_web(run, result_body),
    )
    return guarded[0], guarded[1], provider, guarded[2]


async def _web_search(
    session: Any, run: Run, project: Project, arguments: dict[str, Any]
) -> tuple[int, Any, str, float, dict[str, Any], web_search.Backend]:
    """`web_search` (S40-01g): arguments checked against the announced schema BEFORE anything leaves
    (400), then the governed search (`services/web_search.py`). A query that was not sent costs
    nothing. The backend returned is the one the search is booked to."""
    import jsonschema

    try:
        jsonschema.validate(arguments, web_search.INPUT_SCHEMA)
    except jsonschema.ValidationError as exc:
        where = "/".join(str(p) for p in exc.absolute_path) or "(root)"
        raise ApiError(
            status.HTTP_400_BAD_REQUEST,
            "Arguments refused",
            f"argument refused by the schema of web_search at {where}: {exc.message}",
        ) from exc
    code, result_body, backend = await web_search.search(session, WebCaller.for_run(run, project), arguments)
    if backend is None:
        raise not_found("Tool", web_search.TOOL_NAME)
    price = web_search.price_usd(backend) if code == 200 else 0.0
    about = web_search.audit_of(str(arguments["query"]), backend)
    return code, result_body, backend.provider, price, about, backend


def _arguments_problem(refusal: Exception) -> ApiError:
    """The 400 for arguments the broker refuses (S60-06), as an approver's change gets it (S90-17)."""
    from ..services.changed_arguments import arguments_problem

    return arguments_problem(refusal)


def _call_audit(tool: Any, result_body: Any) -> dict[str, Any]:
    """Whether the call read or wrote, who it went out as (`broker.identity_used`: None when nothing left, as
    for a recipe's write, proposed and never sent by its run), and the type of a refusal: what a recipe's run
    page groups its calls by (S102-08); nothing of what it carried. Recorded whatever the door."""
    from ..services.broker import identity_used

    found: dict[str, Any] = {
        "access": "write" if tool is not None and tool.is_write else "read",
        "identity": identity_used(),
    }
    refusal = result_body.get("type") if isinstance(result_body, dict) else None
    if isinstance(refusal, str):
        found["refusal"] = refusal[:64]
    return found


def _member_audit() -> dict[str, Any]:
    from ..services.broker import member_audit

    return member_audit()


def _trace_id_sent(tool: Any, run: Run) -> str | None:
    from ..services.broker import trace_id_sent

    return trace_id_sent(tool, run)


async def _read_by_the_broker(
    session: Any,
    run: Run,
    project: Project,
    tool: Any,
    arguments: dict[str, Any],
    *,
    recipe: bool = False,
) -> tuple[int, Any, list[dict[str, str]]]:
    """A call through the broker, a READ: arguments checked BEFORE (400, nothing counted), the
    connector's key resolved HERE, and what the server returns passed to the injection guard: a
    third-party server writes what the agent will read. A recipe's read (ADR 0334 §2, §3) is judged by
    the same rule as any step of a task's work item (`task_reads.acting_for_read`): as its owner when their
    gesture started it, only what needs no person when its schedule did, never under the connector's own
    identity instead. A recipe's read of a connector with no person's mode stands on an administrator's grant
    (ADR 0334 §10): checked here against the grants before anything leaves (`grant_constraint`,
    `grant_expired`, `not_granted`, 403), then made in the connector's own identity, whoever started it."""
    from ..services.assistant_delegations import DelegationRefused
    from ..services.automation_grants import GrantRefused
    from ..services.broker import (
        ArgumentsRefused,
        call,
        check_arguments,
        confirmed_for_a_read,
        forget_identity,
    )
    from ..services.task_reads import acting_for_read, journal_run_read

    forget_identity()  # a read refused before it leaves went out as nobody
    try:
        check_arguments(tool, arguments)
    except ArgumentsRefused as refusal:
        raise _arguments_problem(refusal) from refusal
    arguments = confirmed_for_a_read(tool, arguments)  # ADR 0290: a read never applies a two-step write
    granted = recipe and recipe_tools.needs_a_grant(tool)
    if granted:
        try:
            await recipe_tools.check_grant(session, run, project, tool, arguments)
        except GrantRefused as refused:
            return refused.status, {"error": str(refused), "type": refused.code}, []
    # A step of a task's work item reads as the person under a standing delegation (S63-14), and its read
    # is a line of the reads journal (S63-16).
    try:
        acting, task_run, need = await acting_for_read(session, run, tool, recipe=recipe, granted=granted)
    except DelegationRefused as refused:
        # A recipe's run with nobody behind it is `identity_unavailable` (422, ADR 0334 §3), as the broker's.
        return refused.status, {"error": str(refused), "type": refused.code}, []
    code, result_body = await call(session, tool, arguments, run=run, project=project, acting=acting)
    if code == 200 and task_run is not None:
        await journal_run_read(session, task_run, need, tool, result_body)
    return await _injection_guard(session, run, project, tool, code, result_body, from_a_connector=True)


async def _propose_by_the_broker(
    session: Any,
    run: Run,
    project: Project,
    tool: Any,
    arguments: dict[str, Any],
    *,
    restricted_export: bool,
    approval_reason: dict[str, str] | None = None,
) -> tuple[int, Any, list[dict[str, str]]]:
    """A call that needs a person: arguments checked BEFORE (400, nothing proposed), then a governed action
    proposed, or the one this same call already proposed. It answers what became of it: still waiting
    (202), done (200, the server's result, which goes through the guard), rejected or failed (422), or in
    doubt (504, ADR 0149 §5), never a settled action told as pending (ADR 0251 §1, #2535)."""
    from ..services.broker import (
        EXPORTS_AFTER_RESTRICTED_READ,
        ArgumentsRefused,
        check_arguments,
        propose_call,
    )

    try:
        check_arguments(tool, arguments)
    except ArgumentsRefused as refusal:
        raise _arguments_problem(refusal) from refusal
    if not tool.is_write:
        # A read of a person's own app is never proposed past its rule (ADR 0401).
        from ..services.apps.personal import PersonalRefused, acting_for_run

        try:
            await acting_for_run(
                session,
                project,
                run.work_item_id,
                tool.connector,
                tool.operation.name,
                write=False,
            )
        except PersonalRefused as refused:
            return refused.status, {"error": str(refused), "type": refused.code}, []
    reason = EXPORTS_AFTER_RESTRICTED_READ if restricted_export else None
    code, result_body = await propose_call(
        session, run, project, tool, arguments, reason=reason, approval_reason=approval_reason
    )
    if code != 200:
        return code, result_body, []
    return await _injection_guard(session, run, project, tool, code, result_body, from_a_connector=True)


async def _restricted_export(session: Any, run: Run, tool: Any) -> bool:
    """Whether a brokered call that its policy does not already send to a person sends data out from a run
    that read a restricted base (ADR 0253 §1, ADR 0114): it then needs one."""
    if tool is None or tool.needs_approval:
        return False
    from ..services.broker import exports_after_restricted_read

    return await exports_after_restricted_read(session, run, tool)


async def _write_by_the_broker(
    session: Any,
    run: Run,
    project: Project,
    tool: Any,
    arguments: dict[str, Any],
    *,
    recipe: recipe_tools.RecipeRun | None = None,
    item: WorkItem | None = None,
) -> tuple[int, Any, list[dict[str, str]], bool]:
    """A write called by a run: arguments checked BEFORE (400, nothing proposed), then a
    governed action whose outcome the broker waits for; what it returns goes through the same guard.

    A recipe's write (ADR 0334 §4) is not made: once its arguments are checked (the source's `key` taken out
    first, it is the platform's), it is recorded in its run's batch and answered `proposed`; its owner
    confirms the batch once the run has ended (`write_batches`)."""
    from ..services import write_batches
    from ..services.assistant_delegations import DelegationRefused
    from ..services.broker import ArgumentsRefused, check_arguments, write_through_action
    from ..services.task_reads import refuse_write

    try:
        check_arguments(tool, write_batches.key_of(tool, arguments)[1] if recipe is not None else arguments)
    except ArgumentsRefused as refusal:
        raise _arguments_problem(refusal) from refusal
    if recipe is not None and item is not None:
        code, recorded = await write_batches.record(session, run, item, project, recipe, tool, arguments)
        return code, recorded, [], False
    try:
        await refuse_write(session, run)
    except DelegationRefused as refused:
        return 403, {"error": str(refused), "type": refused.code}, [], False
    code, result_body, created = await write_through_action(session, run, project, tool, arguments)
    code, result_body, suspicions = await _injection_guard(
        session, run, project, tool, code, result_body, from_a_connector=True
    )
    return code, result_body, suspicions, created


async def _call_the_catalogue(
    session: Any, run: Run, project: Project, tool: Any, arguments: dict[str, Any]
) -> tuple[int, Any, list[dict[str, str]]]:
    """A catalogue tool, called: refused when it may write, made with no connection of the request held
    (#1354), what the provider returns bounded and passed to the injection guard."""
    if tool.may_write:
        detail = (
            f"catalogue tool `{tool.name}` may write (an http POST or a remote MCP tool) and catalogue "
            "calls are not governed actions: the deployment marks it `read_only: true` if it only "
            "reads, or the organisation declares the server as an MCP connector, whose writes are "
            "governed (ADR 0034)"
        )
        raise ApiError(
            status.HTTP_409_CONFLICT,
            "Catalogue write refused",
            detail,
            errors=[{"code": "catalogue_write_refused", "msg": detail}],
        )
    from ..services.broker import bounded_payload

    async with outside_the_transaction(session):
        code, result_body = await call_catalogue_tool(tool, arguments)
    # A catalogue provider writes what the agent reads, as the broker's servers do (#759).
    result_body = bounded_payload(result_body, tool.result_max_bytes)
    # ... and what it writes may be an injection, read by the same guard (S40-18).
    return await _injection_guard(session, run, project, SimpleNamespace(name=tool.name), code, result_body)


async def _call_the_extension(
    session: Any,
    run: Run,
    project: Project,
    name: str,
    extension: str,
    tool: dict[str, Any],
    arguments: dict[str, Any],
) -> tuple[int, Any, list[dict[str, str]]]:
    """An extension's tool, called, its answer bounded as the extension declares and guarded.

    The extension is handed the session with no transaction open (#1354): what it reads first begins
    one under the run token's scope, which holds a connection until the call answers unless the
    extension wraps its own external call in `outside_the_transaction` (`ToolProvider`)."""
    from ..extensions import tool_providers
    from ..services.broker import bounded_payload

    async with outside_the_transaction(session):
        code, result_body = await tool_providers()[extension].call_tool(
            session, run, project, name, arguments
        )
    result_body = bounded_payload(result_body, extension_result_cap(extension, tool))
    return await _injection_guard(session, run, project, SimpleNamespace(name=name), code, result_body)


async def _injection_guard(
    session: Any,
    run: Run,
    project: Project,
    tool: Any,
    code: int,
    result_body: Any,
    *,
    from_a_connector: bool = False,
) -> tuple[int, Any, list[dict[str, str]]]:
    """What a third-party server returns, the agent will read: `warn` says so, `block` withholds it.

    `from_a_connector`: the answer's structure is a declared server's, so its page cursors are known by their
    place in it. Never said of a web page or a file, whose author writes the structure too."""
    from tranibor_core.injection import suspicions as find_suspicions
    from tranibor_core.page_cursors import page_cursors

    from ..services.broker import readable_text

    mode = PolicyEngine(await effective_policy(session, project.id)).policy.sandbox.prompt_injection
    suspected = (
        []
        if mode == "ignore"
        else find_suspicions(
            readable_text(result_body),
            source=f"tool.{tool.name}",
            cursors=page_cursors(result_body) if from_a_connector else frozenset(),
        )
    )
    if not suspected:
        return code, result_body, []
    await persist_event(
        session,
        EventType.SECURITY_INJECTION_SUSPECTED,
        project_id=project.id,
        work_item_id=run.work_item_id,
        project_slug=project.slug,
        subject=run.id,
        run_id=run.id,
        tool=tool.name,
        suspicions=[s.to_dict() for s in suspected],
    )
    if mode == "block":
        withheld = {"error": f"result of {tool.name} withheld: suspected injection — a human reviews it"}
        return 451, withheld, [s.to_dict() for s in suspected]
    return code, result_body, [s.to_dict() for s in suspected]


# The former private name of `_extension_tools`: a patch on it (a test, an edition package) is seen by
# `get_tools` and `call_tool` (S45-16).
