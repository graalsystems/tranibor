# SPDX-License-Identifier: Apache-2.0
"""Enumerations shared by all the Tranibor contracts."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal, get_args


class Size(StrEnum):
    S = "S"
    M = "M"
    L = "L"
    XL = "XL"


class Risk(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class StageRole(StrEnum):
    """The core's stage roles: each has its playbook in `tranibor_playbooks`. A plugin's extension
    declares its own (`tranibor_core.stage_roles.declare_stage_roles`, the open list `STAGE_ROLES`):
    the software-delivery roles (repairing a pipeline, answering a review, writing release notes,
    checking production) are the `software-delivery` plugin's since ADR 0181, under the same strings."""

    TRIAGE = "triage"
    REFINE = "refine"
    PLAN = "plan"
    IMPLEMENT = "implement"
    VERIFY = "verify"
    REVIEW = "review"
    #: A request that delivers no code (ADR 0110): the brief a person approves, then the deliverable.
    #: The playbooks package always had them (`KNOWN_ROLES`); the two lists agree since ADR 0181 C0.
    BRIEF = "brief"
    DELIVER = "deliver"
    CUSTOM = "custom"


class ActorType(StrEnum):
    AGENT = "agent"
    HUMAN = "human"
    SYSTEM = "system"
    #: A deterministic step: a command run in the runner's sandbox, no model (ADR 0056).
    JOB = "job"
    #: A decision model answers typed questions about a named state, through the gateway, in the
    #: orchestrator: no pod, no agent loop (ADR 0121).
    DECISION = "decision"


class StateKind(StrEnum):
    WORK = "work"
    WAIT = "wait"
    TERMINAL = "terminal"


class StateOutcome(StrEnum):
    """How a TERMINAL state ends a work item: a success, a request turned down, or one dropped.

    Only a terminal state declares it; absent means `success`, the meaning every terminal state had
    before. The console shows a success green, and neither of the others: a declined access request
    is finished, not granted.
    """

    SUCCESS = "success"
    DECLINED = "declined"
    CANCELLED = "cancelled"


class StageStatus(StrEnum):
    DONE = "done"
    BLOCKED = "blocked"
    NEEDS_HUMAN = "needs_human"
    FAILED = "failed"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class FindingType(StrEnum):
    SECURITY = "security"
    DOCS = "docs"
    UX = "ux"
    #: A problem of the platform the run works on, not of the project: its workspace, its runner, the
    #: tools of its sandbox, its tokens. Filed in the project the policy names (ADR 0342).
    PLATFORM = "platform"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class FindingStatus(StrEnum):
    PENDING = "pending"
    CREATED = "created"
    DUPLICATE = "duplicate"
    DISMISSED = "dismissed"
    #: Below the policy's bar: kept without a work item until a digest gathers it (ADR 0343).
    HELD = "held"


class ProjectStatus(StrEnum):
    DRAFT = "draft"
    PROVISIONING = "provisioning"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class ConnectorKind(StrEnum):
    TRACKER = "tracker"
    RUNTIME = "runtime"
    MEMORY = "memory"
    NOTIFY = "notify"
    GATEWAY = "gateway"


class Role(StrEnum):
    """A person's role in an organisation or a project.

    `CONTRIBUTOR` and `APPROVER` are the neutral names of ADR 0181 (round C1); their former names
    left on 2026-11-23, and an Alembic migration rewrote the rows that held them.
    """

    ORG_ADMIN = "org_admin"
    PROJECT_OWNER = "project_owner"
    #: Does the project's work and decides its work items.
    CONTRIBUTOR = "contributor"
    #: A contributor who also approves what leaves the project for production.
    APPROVER = "approver"
    VIEWER = "viewer"
    #: Belongs to the organisation and to no team project (ADR 0372): their own space and discussions; each
    #: project is opened by a role on that project.
    MEMBER = "member"
    #: A member in their own space (ADR 0348 §4): the space gives it, never a membership row.
    SPACE_OWNER = "space_owner"


class HumanRequestKind(StrEnum):
    APPROVAL = "approval"
    QUESTION = "question"
    SCOPE_CHANGE = "scope_change"
    #: A gesture a person DOES (handing over a badge, unpacking a workstation), with its values and
    #: what they attest (S20-06).
    TASK = "task"
    #: An agent asks for a capability it lacks: a tool, an operation, a host or a scope (ADR 0256).
    CAPABILITY = "capability"


class MemoryKind(StrEnum):
    DECISION = "decision"
    CONVENTION = "convention"
    INCIDENT = "incident"
    TICKET_SUMMARY = "ticket_summary"
    RUN_LESSON = "run_lesson"
    FINDING = "finding"
    OTHER = "other"


class ExecutorKind(StrEnum):
    TEKTON = "tekton"
    K8S_JOB = "k8s_job"
    LOCAL_DOCKER = "local_docker"
    ACA = "aca"
    #: kubernetes-sigs/agent-sandbox: warm pool, suspend across a human question (ADR 0016).
    AGENT_SANDBOX = "agent_sandbox"
    FAKE = "fake"
    #: A person's own machine, through the outposts' door (ADR 0262 §6): the run is offered to the
    #: personal outpost of its work owner and claimed once by one of its instances, and its run token
    #: is minted at that claim, never at the start.
    OUTPOST = "outpost"


#: How hard a model thinks before it answers (ADR 0255): the platform's scale, never a provider's
#: parameter. `auto` (what an absent value means) sends nothing and leaves the choice to the model.
Effort = Literal["auto", "low", "medium", "high", "max"]
EFFORTS: tuple[str, ...] = get_args(Effort)


class ApiFormat(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"


class EventType(StrEnum):
    """The internal events' types (CloudEvents `type`), `tranibor.<object>.<event>` since 0.30.0 (ADR 0226,
    R9c). The former prefix is not read since 0.34.0, whose migration rewrote the stored rows."""

    WORKITEM_CREATED = "tranibor.workitem.created"
    WORKITEM_STATE_CHANGED = "tranibor.workitem.state_changed"
    WORKITEM_CLOSED = "tranibor.workitem.closed"
    WORKITEM_HUMAN_REQUESTED = "tranibor.workitem.human_requested"
    WORKITEM_HUMAN_DECIDED = "tranibor.workitem.human_decided"
    #: The ticket's interpreter is dead (activity failed for good, timeout): the ticket will not
    #: move again until it is restarted. Seen on the 2026-09-24 bench, where two HR tickets stayed
    #: "pending" with no screen saying they were dead.
    WORKITEM_WORKFLOW_FAILED = "tranibor.workitem.workflow_failed"
    #: The ticket changed definition (`migrate`): the pin follows, the state is remapped.
    WORKITEM_MIGRATED = "tranibor.workitem.migrated"
    #: An impossible migration (state missing from the target, no mapping): the ticket stays alive,
    #: on its own definition. This event is what says so.
    WORKITEM_MIGRATION_REFUSED = "tranibor.workitem.migration_refused"
    #: The tracker did not take the work item's status comment once its retries were spent: the work
    #: item goes on (S62-17), and this says the board may lag until the next state rewrites the comment.
    WORKITEM_STATUS_COMMENT_MISSED = "tranibor.workitem.status_comment_missed"
    #: The work item's responsible person changed (ADR 0247 §5): offered, accepted, refused, handed over,
    #: assigned or released. Its data carries the gesture, the states and the people's ids, never the
    #: reason; a marked work item's carries no content (ADR 0114 §6).
    WORKITEM_RESPONSIBLE_CHANGED = "tranibor.workitem.responsible_changed"
    #: A person's code session held, handed back or lost a work item (ADR 0344 §8-§9, S104-02): its data
    #: carries the gesture (`opened`, `closed`, `revoked`, `expired`), the session's id, the tool and the
    #: credential. Never a key, a token or any content of the session.
    WORKITEM_CODE_SESSION = "tranibor.workitem.code_session"
    #: A person commented on a work item through the platform (S63-83). Its data says who, on which tracker
    #: and the comment's reference, never the text: that stays on the stored row, read through the timeline.
    WORKITEM_COMMENTED = "tranibor.workitem.commented"
    #: The workflow shared one of the work item's outputs with the audience it declares (S95-12). Its data
    #: names the output, its version, the audience and for whom the platform acted.
    WORKITEM_OUTPUT_PUBLISHED = "tranibor.workitem.output_published"
    #: It did not: nobody to act for, a restricted content, sharing off, an audience that is gone, an owner
    #: who withdrew it. Its data carries the reason's code, never the output's content.
    WORKITEM_OUTPUT_NOT_PUBLISHED = "tranibor.workitem.output_not_published"
    #: A start (or a resume) asked while the work item was blocked (ADR 0308 §2): its data's `step` says it
    #: was `asked`, then `started` or `resumed` once the last blocker was done, or `dropped` (a blocker that
    #: ended otherwise, or an asker who may no longer control it), with `by`, `action` and the `blocker`.
    WORKITEM_START_WHEN_UNBLOCKED = "tranibor.workitem.start_when_unblocked"
    #: A message arrived on an open work item and was kept with it (S112-64): the event carries no text.
    WORKITEM_MESSAGE_RECEIVED = "tranibor.workitem.message_received"
    #: An assistant finished answering a discussion of an app (S112-46): its data holds the discussion's id
    #: and no word of it.
    CONVERSATION_ANSWERED = "tranibor.conversation.answered"
    #: A customer's step of a change of version moved (S112-43): its data holds the rollout's id.
    APP_ROLLOUT_UPDATED = "tranibor.app.rollout_updated"
    RUN_QUEUED = "tranibor.run.queued"
    RUN_STARTED = "tranibor.run.started"
    RUN_PROGRESS = "tranibor.run.progress"
    RUN_FINISHED = "tranibor.run.finished"
    FINDING_REPORTED = "tranibor.finding.reported"
    FINDING_CREATED = "tranibor.finding.created"
    FINDING_DUPLICATE = "tranibor.finding.duplicate"
    FINDING_DISMISSED = "tranibor.finding.dismissed"
    FINDING_HELD = "tranibor.finding.held"
    TOOL_CALLED = "tranibor.tool.called"
    NETWORK_DENIED = "tranibor.network.denied"
    #: Prompt-injection patterns in what the agent was about to read (ticket, documents,
    #: memory): always logged, blocking according to `sandbox.prompt_injection`.
    SECURITY_INJECTION_SUSPECTED = "tranibor.security.injection_suspected"
    #: A content guard (personal data, moderation, denied topics, grounding) looked at a text and did
    #: something other than nothing: masked, warned or blocked (ADR 0257 §7). Never the text.
    SECURITY_CONTENT_CHECKED = "tranibor.security.content_checked"
    #: The organisation's data policy judged the model of a run, a session or a conversation against the data
    #: its agent can reach, and it would refuse (`report`) or did (`enforce`): ADR 0351 §8. Never the data.
    SECURITY_DATA_CLASS_CHECKED = "tranibor.security.data_class_checked"
    COST_RECORDED = "tranibor.cost.recorded"
    COST_ALERT = "tranibor.cost.alert"
    PROVISIONING_STEP = "tranibor.project.provisioning.step"
    PROVISIONING_COMPLETED = "tranibor.project.provisioning.completed"
    PROVISIONING_FAILED = "tranibor.project.provisioning.failed"
    #: Governed actions (ADR 0035): proposed, decided, each effect done or compensated,
    #: and its end. The evidence file of an arrival or a departure is read from these events.
    ACTION_PROPOSED = "tranibor.action.proposed"
    ACTION_DECIDED = "tranibor.action.decided"
    ACTION_EFFECT_DONE = "tranibor.action.effect_done"
    ACTION_EFFECT_COMPENSATED = "tranibor.action.effect_compensated"
    ACTION_SUCCEEDED = "tranibor.action.succeeded"
    #: An action that ended and did not succeed. Its data carries the `status` it ended with:
    #: `failed` (what it had done was compensated, and it says what it could not undo) or `in_doubt`
    #: (nothing was compensated, ADR 0149 §5). A consumer that reads the type alone reads "not
    #: succeeded", which is true of both.
    ACTION_FAILED = "tranibor.action.failed"
    #: A person recorded what they found of an action in doubt (ADR 0149 §5): its data carries the
    #: `outcome` (`made` or `not_made`), the effect's `position` and who settled it. The action then
    #: resumes, and its end is said again by `succeeded` or `failed`.
    ACTION_SETTLED = "tranibor.action.settled"


class ActionStatus(StrEnum):
    """The lifecycle of a governed action (ADR 0035)."""

    PENDING_APPROVAL = "pending_approval"
    REJECTED = "rejected"
    APPROVED = "approved"
    RUNNING = "running"
    #: Its effects are done; it waits for the PROOF that they served: a report to come, an
    #: outside event, until a deadline (S20-08).
    AWAITING_EVIDENCE = "awaiting_evidence"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    #: One of its effects was sent and nobody knows whether it was executed: a write through an
    #: outpost that an instance claimed and never answered (ADR 0149 §5). The platform does nothing
    #: more by itself: it is never replayed and nothing it had done is compensated automatically. A
    #: person checks the system the write was for and settles it (`SettlementOutcome`), which makes
    #: it `approved` again.
    IN_DOUBT = "in_doubt"


class SettlementOutcome(StrEnum):
    """What a person found of an effect in doubt (ADR 0149 §5)."""

    #: The write is in the system: the effect is `done`, and the action resumes after it.
    MADE = "made"
    #: It is not: the effect is `not_made`, and the action fails, compensating what came before.
    NOT_MADE = "not_made"


class ActionOrigin(StrEnum):
    """Where an action comes from: an ontology operation, a tool under validation (ADR 0034), a
    workflow stage effect."""

    ONTOLOGY = "ontology"
    TOOL = "tool"
    TRANSITION = "transition"


class InboundEventType(StrEnum):
    ITEM_CREATED = "tracker.item.created"
    ITEM_UPDATED = "tracker.item.updated"
    ITEM_MOVED = "tracker.item.moved"
    ITEM_COMMENTED = "tracker.item.commented"
    ITEM_LABELED = "tracker.item.labeled"
    ITEM_CLOSED = "tracker.item.closed"
    ALERT_FIRED = "alert.fired"
    ALERT_RESOLVED = "alert.resolved"
    HUMAN_DECISION = "human.decision"


class OutpostStatus(StrEnum):
    """An outpost, as its organisation keeps it (ADR 0147)."""

    ACTIVE = "active"
    #: Nothing more is handed to it and the poll's stop flag tells its instances; what they already
    #: hold may finish (ADR 0148 §10). Resumed, it is `active` again.
    PAUSED = "paused"
    #: Terminal. Its instances are revoked and its epoch moved (ADR 0147 §5); a connector that still
    #: names it is refused as it is for a paused one (ADR 0149 §7).
    REVOKED = "revoked"


class OutpostInstanceStatus(StrEnum):
    """One copy of the daemon `choregos-outpost` (ADR 0147 §2, §4)."""

    #: Enrolled with a token, handed nothing: a person has not compared its fingerprint yet.
    PENDING = "pending"
    ACTIVE = "active"
    #: Terminal: its signature is refused from the next request.
    REVOKED = "revoked"


class OutpostCapability(StrEnum):
    """What an instance may announce and an organisation enable (ADR 0147 §11)."""

    TOOLS = "tools"
    #: A person's own runs (ADR 0262 §1, §3): announced from protocol 2 only, by an instance of a
    #: personal outpost and of no other, with what the instance takes (`runner`). No organisation
    #: enables it: an organisation's outpost announces `tools` and its creation refuses `runs`. The
    #: door refuses an enrolment or a poll that announces it until it serves the runs lane (S89-16).
    RUNS = "runs"


class OutpostCallKind(StrEnum):
    """What a call asks of an outpost in protocol 1. A daemon refuses a kind it does not know with
    `OutpostRefusalCode.UNSUPPORTED_KIND`: a later kind never breaks an older daemon."""

    CALL_TOOL = "call_tool"
    #: Discovery: the tools the endpoint's server lists and the outpost's policy lets through.
    LIST_TOOLS = "list_tools"


class OfferKind(StrEnum):
    """What an offer of the door's runs lane asks of a personal outpost (door protocol 2, ADR 0262 §3,
    §11). An instance announces the kinds it knows (`runner.offer_kinds`) and is handed no other."""

    #: A stage's run: the runner runs it as an executor would, and calls the run's API back.
    STAGE_RUN = "stage_run"
    #: One turn of a conversation placed on its owner's runner: one offer per turn, never queued
    #: across a sleep (ADR 0262 §11).
    CONVERSATION_TURN = "conversation_turn"


class RunCredential(StrEnum):
    """Where a run's model credential comes from (ADR 0264 §1). It travels in the sealed offer
    (`outpost-run.schema.json`) and on the run's row, never in `StageInput`."""

    #: The platform's gateway, with a key it mints and a budget it reserves: every run until ADR 0264.
    GATEWAY = "gateway"
    #: The work owner's own subscription, used only by the vendor's CLI on that person's runner: the
    #: platform reserves nothing, mints no key and books a `subscription` line (ADR 0264 §2, §3, §7).
    SUBSCRIPTION = "subscription"


class SubscriptionProvider(StrEnum):
    """A vendor whose subscription a person's runner may hold (ADR 0264 §4, §12). A daemon announces a
    provider only while a sign-in to it is present on the runner."""

    ANTHROPIC = "anthropic"
    #: Named, and refused by placement until a record decides how a Google sign-in may be used
    #: (ADR 0264 §12).
    GOOGLE = "google"


class OutpostCallState(StrEnum):
    """The short life of a call through an outpost, a row of the rendezvous (ADR 0149 §4-5)."""

    #: Written by its caller, claimed by no instance yet.
    PENDING = "pending"
    #: Leased to one instance, under the outpost's epoch of that moment.
    CLAIMED = "claimed"
    #: The claiming instance answered within its lease: a result, a server's error or a result too large.
    ANSWERED = "answered"
    #: The outpost's own policy refused it: nothing reached its server.
    REFUSED = "refused"
    #: No active instance claimed it in time: nothing reached any server (`OutpostOffline`).
    EXPIRED = "expired"
    #: A claimed read got no answer within its lease; it may be asked again (`OutpostTimeout`).
    TIMED_OUT = "timed_out"
    #: A claimed write got no answer within its lease: nobody knows whether the server executed it. It
    #: is never leased again (`OutpostInDoubt`).
    IN_DOUBT = "in_doubt"


class OutpostAnswerOutcome(StrEnum):
    """What a daemon reports of a call it took to its server. Each of them says the call left the
    outpost's policy checks; a call that did not is a refusal (`OutpostRefusalCode`), never an answer."""

    #: The server answered: a tool's result (which may itself say `isError`), or the tool listing.
    RESULT = "result"
    #: The server answered a JSON-RPC error: it says it did not do the call.
    ERROR = "error"
    #: The call was sent, or begun, and the daemon holds no answer (a timeout at the endpoint, a lost
    #: connection, a restart in the middle, a read abandoned because the door cancelled it): executed
    #: or not, nobody knows.
    UNANSWERED = "unanswered"
    #: The server answered and its result weighs more than the outpost's ceiling or the door's cap: the
    #: call was executed and its result is not sent.
    OVERSIZED = "oversized"


class OutpostRefusalCode(StrEnum):
    """Why an outpost did not execute a call it received: a closed list (ADR 0148 §9). A code names a
    class of refusal and never the rule that produced it (ADR 0147 §10). Whatever the code, the
    endpoint's server did not receive the call."""

    #: The policy file has no endpoint under this alias.
    UNKNOWN_ENDPOINT = "unknown_endpoint"
    #: The tool is outside the endpoint's patterns.
    TOOL_NOT_ALLOWED = "tool_not_allowed"
    #: The endpoint denies writes and its server does not declare the tool read-only.
    WRITE_DENIED = "write_denied"
    #: The arguments weigh more than the endpoint's ceiling.
    PAYLOAD_TOO_LARGE = "payload_too_large"
    #: The outpost cannot take the call now: its concurrency ceiling is reached, or it is stopping. It
    #: also covers a call the daemon claimed and never began because it was stopping or was restarted.
    BUSY = "busy"
    #: The outpost could not reach or open its own server, and sent it nothing.
    ENDPOINT_UNAVAILABLE = "endpoint_unavailable"
    #: The outpost could not write its journal or its audit line, so it did not make the call: what it
    #: cannot record, it does not do.
    CANNOT_RECORD = "cannot_record"
    #: The daemon does not know this kind of call (a kind later than its protocol).
    UNSUPPORTED_KIND = "unsupported_kind"
    #: The call is not signed by a key the outpost's policy file pins, or its signature binds another
    #: call, another instance or another envelope. The envelope was not opened (ADR 0148 §13).
    SIGNATURE_REFUSED = "signature_refused"
    #: The envelope does not open with this instance's key, or what it holds is not a call.
    CALL_UNREADABLE = "call_unreadable"
    #: The call's deadline had passed before the outpost could start it.
    DEADLINE_PASSED = "deadline_passed"
    #: The door cancelled the call before the outpost started it.
    CANCELLED = "cancelled"


class OutpostDoorCode(StrEnum):
    """The `code` of every problem the outposts' door answers (`outpost-door.yaml`, ADR 0148)."""

    #: 422: the body is not what the verb's schema describes.
    INVALID_REQUEST = "invalid_request"
    #: 413: the body is above the verb's cap; refused before it is parsed.
    BODY_TOO_LARGE = "body_too_large"
    #: 401: no signature, one that does not verify, or a key the door does not know.
    INVALID_SIGNATURE = "invalid_signature"
    #: 401: the signature verifies and binds another method, URL or body.
    REQUEST_MISMATCH = "request_mismatch"
    #: 401: `iat` is more than 60 seconds from the door's clock; the problem carries the door's time.
    STALE_IAT = "stale_iat"
    #: 401: the nonce is absent or too old; the answer carries a fresh one.
    STALE_NONCE = "stale_nonce"
    #: 401: the sequence is not above the last one the door took from this instance.
    REPLAYED_SEQUENCE = "replayed_sequence"
    #: 401: the enrolment token is unknown, already used or expired; the door does not say which.
    INVALID_ENROLMENT_TOKEN = "invalid_enrolment_token"  # noqa: S105 - a problem code, not a secret
    #: 409: this signing key is already an approved or revoked instance, or is pending at another outpost.
    #: A key still pending at the token's own outpost is enrolled again as the same instance. A revoked
    #: key does not come back for as long as its outpost exists; once that outpost is deleted the key is
    #: unknown again (ADR 0147 §5).
    KEY_ALREADY_ENROLLED = "key_already_enrolled"
    #: 403: nobody has approved this instance yet; it is handed nothing.
    INSTANCE_PENDING = "instance_pending"
    #: 403: this instance, or its outpost, was revoked.
    INSTANCE_REVOKED = "instance_revoked"
    #: 426: the daemon's protocol is below the door's minimum; the problem names the window.
    PROTOCOL_UNSUPPORTED = "protocol_unsupported"
    #: 429: too many requests from this instance; the problem says when to come back.
    RATE_LIMITED = "rate_limited"
    #: 409: another poll is waiting under this instance's key.
    POLL_CONFLICT = "poll_conflict"
    #: 404: no such call for this outpost. Another outpost's call answers the same.
    NOT_FOUND = "not_found"
    #: 409: the call is not leased to this instance any more: its lease ended, or the epoch moved.
    LEASE_LOST = "lease_lost"


class OutpostAuditEvent(StrEnum):
    """What a line of an outpost's local audit log records about an assignment (ADR 0147 §8)."""

    RECEIVED = "received"
    EXECUTED = "executed"
    REFUSED = "refused"
    #: A call id the journal already held was answered from it; the server was not called again.
    REPLAYED = "replayed"
