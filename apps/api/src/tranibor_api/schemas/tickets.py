# SPDX-License-Identifier: Apache-2.0
"""Tickets, runs, demandes humaines, diffs, questions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import ConfigDict, Field, model_validator
from tranibor_contracts import Artifact, Effort, StageResult

from .base import Dto, PageMeta, absent
from .work_item_handoff import HandoffHeldBy

#: The most work items one may wait for (ADR 0308 §1): a plan's order, not a graph of the project.
MAX_BLOCKERS = 50


class WorkItemCreate(Dto):
    """A request made INSIDE Tranibor, when the tracker is internal (`tracker: internal`)."""

    title: str = Field(min_length=1, max_length=500)
    body: str = ""
    size: Literal["S", "M", "L", "XL"] | None = None
    risk: Literal["low", "medium", "high", "critical"] | None = None
    #: Start the interpreter right away (the equivalent of `mark_agent_ready`).
    start: bool = True
    #: The workflow where the ticket is born (ADR 0031); otherwise the project's routing, else its default.
    workflow: str | None = None
    #: The ticket's labels, which the routing rules read.
    labels: list[str] = Field(default_factory=list)
    #: The ticket's fields, validated by `metadata.inputs` of its workflow.
    fields: dict[str, Any] = Field(default_factory=dict)
    #: The most this work item may spend, in USD (S27-06, ADR 0047). It may only tighten the
    #: workflow's `budget.ticket_usd` and the policy's ticket budget: wider is refused (422).
    budget_usd: float | None = Field(default=None, gt=0)
    #: Who holds the work item at birth (ADR 0247 §7): `me` or a member's e-mail; `None` names nobody.
    #: Declared by the contract before it is served: `create_work_item` refuses one until S89-77 sets it.
    responsible: str | None = Field(default=None, min_length=1, max_length=320)
    #: The work items it waits for (ADR 0308 §1): keys or ids of the same project; another project's, an
    #: unknown one or a cycle is 422 and nothing is created.
    blocked_by: list[str] = Field(default_factory=list, max_length=MAX_BLOCKERS)
    #: Start it now even though one of `blocked_by` is open (ADR 0308 §2), audited `workitem.force`. Without
    #: it, `start: true` on a blocked work item files it held, and it starts once they are done.
    force: bool = False


class WorkItemUpdate(Dto):
    """What changes (S20-05, ADR 0308 §1): `fields` replace its own, `null` removes one; `blocked_by`
    replaces the work items it waits for, `[]` clears them; `size` is the size the platform judges it by
    (the diff bound of `diff_size_max`, the stage budgets). At least one of the three."""

    model_config = ConfigDict(extra="forbid")

    fields: dict[str, Any] | None = None
    blocked_by: list[str] | None = Field(default=None, max_length=MAX_BLOCKERS)
    size: Literal["S", "M", "L", "XL"] | None = None

    @model_validator(mode="after")
    def _something_changes(self) -> WorkItemUpdate:
        if self.fields is None and self.blocked_by is None and self.size is None:
            raise ValueError("nothing to change: give `fields`, `blocked_by`, `size` or several")
        return self


class Totals(Dto):
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0
    tokens_cache_write: int = 0
    cost_usd: float = 0.0
    cost_eur: float = 0.0
    duration_s: float = 0.0
    runs: int = 0
    #: The model calls the gateway counted (S57-01, ADR 0122): a run's round trips, or a work item's
    #: summed over its runs. Null when unknown: a run booked before S57-01, a remote agent, a gateway
    #: that cannot read a spend back, or a work item one such run belongs to.
    requests: int | None = None
    #: How the cost was priced (ADR 0060): the gateway's figure, the organisation's override, or not at all.
    priced_by: Literal["gateway", "override", "none"] | None = None
    #: The gateway's own figure when an override replaced it.
    gateway_cost_usd: float | None = None
    unmeasured: bool = False


class CostEstimate(Dto):
    median_usd: float | None = None
    p80_usd: float | None = None
    sample_size: int = 0
    over_p80: bool = False


class RunPhasesDto(Dto):
    """A run's four durations, in seconds (ADR 0326): each null when one of its two instants is unknown."""

    #: `queued_at` → `admitted_at`: the wait for a slot of the executor (`max_active`).
    waited_s: float | None = None
    #: `admitted_at` → `ready_at`: the sandbox, its image and the runner's start.
    start_s: float | None = None
    #: `ready_at` → `ended_at`: the agent's or the job's own time.
    work_s: float | None = None
    #: `ended_at` → `settled_at`: the interpreter applying the outcome to the work item.
    settle_s: float | None = None


class RunSummary(Dto):
    id: str
    status: str
    stage_role: str
    attempt: int = 1
    backend: str | None = None
    model: str | None = None
    cost_usd: float = 0.0
    started_at: datetime | None = None
    #: True for a run a demonstration history import wrote (ADR 0216): no agent ran it, nothing measured it.
    imported: bool = False
    #: Why a `queued` run waits, in its executor's words (finding #3299); null when it is not queued.
    queued_reason: str | None = None


class HumanRequestAssignee(Dto):
    """Who a waiting request is addressed to (ADR 0153): a person, a group, or a person first."""

    user: str | None = None
    group: str | None = None
    #: An organisation administrator reassigned the request: the workflow's actor no longer answers it.
    reassigned: bool = False
    #: The step is addressed to the work item's responsible person (ADR 0247 §9): `user` is the accepted
    #: holder, `None` while nobody has accepted the work item.
    responsible: bool = False


class DecisionDraftVia(Dto):
    """Through what a draft came (ADR 0163 point 4)."""

    #: `ask`: a discussion's assistant (S63-64, ADR 0163 amended); `mcp`: a client of the door.
    door: Literal["mcp", "ask"] = "mcp"
    #: The client: the name of the token it used, or its OAuth client id.
    client: str | None = None
    #: The external agent the client embodies, when it is attached to one (ADR 0033).
    agent: str | None = None
    user_agent: str | None = None


class DecisionDraft(Dto):
    """A draft of a person's decision, deposited by their client through the MCP door (ADR 0163)."""

    kind: Literal["approve", "reject", "answer", "complete"]
    answer: str | None = None
    reason: str | None = None
    values: dict[str, Any] | None = None
    note: str | None = None
    summary: str
    by: str
    via: DecisionDraftVia
    at: datetime


class CertifiesMerge(Dto):
    """Approving this request certifies the merge under the DCO (ADR TRANIBOR-3): the merge commit of each of
    these repositories ends with a `Signed-off-by` line for the person who approves. The identity is the
    caller's own, read from `getMe` (`git_name`, `git_email`): never the account's address."""

    workspaces: list[str] = Field(default_factory=list)


class HumanRequestDto(Dto):
    id: str
    work_item_id: str | None = None
    transition_id: str | None = None
    kind: str
    payload: dict[str, Any] = Field(default_factory=dict)
    requested_at: datetime
    due_at: datetime | None = None
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision: dict[str, Any] | None = None
    assignee: HumanRequestAssignee | None = None
    #: What a person's client prepared through the MCP door (ADR 0163); never a decision.
    draft: DecisionDraft | None = None
    #: Present only on a request that guards a merge, on a repository whose source control signs it off.
    certifies_merge: CertifiesMerge | None = None


class AssigneeChange(Dto):
    """`POST /work-items/{id}/human-requests/{request_id}/assignee` (ADR 0153): a person, a group, or
    both (the person first, the group once the SLA has passed), and why."""

    user: str | None = Field(default=None, min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    group: str | None = Field(default=None, min_length=1, max_length=200)
    reason: str = Field(min_length=1, max_length=2000)


class PlatformWait(Dto):
    """A service the work item's interpreter cannot reach: it asks again by itself, until `until`."""

    service: str
    activity: str | None = None
    since: datetime | None = None
    until: datetime | None = None


class WorkflowFailure(Dto):
    """Why a ticket's interpreter died. The ticket will not move again without a restart."""

    message: str
    activity: str | None = None
    state: str | None = None
    at: datetime | None = None


class LinkDto(Dto):
    """Where some work can be seen, by relation (ADR 0181 C1)."""

    rel: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    url: str


class ResponsibleDto(Dto):
    """Who holds a work item (ADR 0247 §1-2): `offered` names the person and gives nothing until they
    accept; `accepted` is set by the person themself."""

    user_id: str
    #: `None` when the person is not visible to the caller (no longer a member of an organisation the caller
    #: sees): the holder's id is served, never another organisation's address or name.
    email: str | None
    display_name: str | None
    state: Literal["offered", "accepted"]
    since: datetime
    #: The door or the gesture that named them (`RESPONSIBLE_SOURCES` of the model).
    source: Literal["door", "claim", "handover", "assign", "tracker", "trigger", "launch", "event", "default"]
    #: When the holder gave the agreement that accepted the item for them (ADR 0404); absent when they
    #: accepted it themself: only then does it lend their rights and their machine.
    agreed_in_advance_at: datetime | None = Field(default=None, exclude_if=absent)
    #: True when they accepted it through their API token, as their assistant does (ADR 0405): it lends their
    #: subscription only. Absent otherwise.
    accepted_by_token: bool | None = Field(default=None, exclude_if=absent)
    #: False when the holder no longer meets ADR 0247 §3's conditions. Left out of the answer until it is
    #: read (an addition to the contract, ADR 0168): no route reads it yet (S89-76, S89-80).
    can_hold: bool | None = Field(default=None, exclude_if=absent)


class ChangeSetMemberDto(Dto):
    """One change request of a work item's change set (ADR 0275 §5): the workspace it changes, where it can
    be seen, the work ref it proposes and its state; `partially_merged` is the set's, never a member's."""

    workspace: str
    url: str
    ref: str
    state: Literal["open", "merged", "closed"]


class WorkItemBlocker(Dto):
    """A work item another one waits for (ADR 0308 §1): its key and title, and whether it is closed. One of
    another project (ADR 0390 §2) shows a neutral title: the readers of the one that waits may not be its."""

    id: str
    tracker_key: str
    #: The project it is in: the one of the work item that waits, or another of the organisation.
    project_slug: str
    title: str
    #: Closed (`closed_at` is set), however it ended: done, declined or abandoned.
    closed: bool


class WorkItemPause(Dto):
    """Why and by whom a paused work item was paused (ADR 0308 §3): the latest pause its audit log holds."""

    #: The reason given with the pause; `None` when none was given.
    reason: str | None = None
    #: The person's e-mail and display name; `None` when the pause was not a person's or they are not seen.
    by: str | None = None
    by_name: str | None = None
    at: datetime


class PendingMigrationDto(Dto):
    """A change of workflow waiting for the resume of a paused work item (ADR 0308 §6)."""

    workflow: str
    version: int | None = None
    action: Literal["migrate", "reroute"]
    by: str | None = None
    at: datetime


class AppReceivedMessage(Dto):
    """Something that arrived on a work item after it was opened (S112-64). Its text and its sender were
    written by a stranger."""

    at: datetime
    text: str
    via: Literal["message", "call", "mail", "event"]
    sender: str | None = None


class WorkItemDto(Dto):
    id: str
    fields: dict[str, Any] = Field(default_factory=dict)
    project_slug: str
    tracker_key: str
    title: str
    body_snapshot: str | None = None
    url: str | None = None
    size: str | None = None
    risk: str | None = None
    state: str
    state_display: str | None = None
    #: How the current state ends the work item when it is terminal (`success`, `declined`,
    #: `cancelled`); `None` while it can still move.
    state_outcome: str | None = None
    workflow_name: str | None = None
    workflow_version: int | None = None
    temporal_wf_id: str | None = None
    #: Temporal status of the workflow (RUNNING, COMPLETED, FAILED...) when it was asked for and
    #: Temporal answered; otherwise nothing. A ticket in a waiting state with a FAILED
    #: workflow is not waiting: it is dead.
    workflow_status: str | None = None
    #: The mark the workflow left when dying. It stays after Temporal has forgotten.
    failure: WorkflowFailure | None = None
    #: The work item waits for an unreachable service and resumes by itself; left out otherwise.
    platform_wait: PlatformWait | None = Field(default=None, exclude_if=absent)
    paused: bool = False
    #: Why, by whom and when it was paused (ADR 0308 §3); left out of the answer while it is not paused.
    pause: WorkItemPause | None = Field(default=None, exclude_if=absent)
    #: A change of workflow sent while it was paused, applied at the resume (ADR 0308 §6): left out of the
    #: answer when none waits.
    pending_migration: PendingMigrationDto | None = Field(default=None, exclude_if=absent)
    current_run: RunSummary | None = None
    pending_request: HumanRequestDto | None = None
    #: Where its work can be seen, by relation: `change_request` for the change it proposes (ADR 0181 C1).
    links: list[LinkDto] = Field(default_factory=list)
    #: The workspace it works on (ADR 0124, ADR 0181 C1), the lead of its scope (ADR 0275): the primary
    #: when it is a member, else the first named; `None` for a project without one.
    workspace: str | None = None
    #: Whether a step touched its workspace, so its scope may widen and only drop what it has not changed.
    workspace_fixed: bool = False
    #: Every workspace it works on (ADR 0275 §1), `workspace` first; empty for a project without one.
    workspaces: list[str] | None = Field(default=None, exclude_if=absent)
    #: Its change set and the set's state (ADR 0275 §5): additions to the contract, left out of the
    #: answer until they are read (S58-12).
    change_set: list[ChangeSetMemberDto] | None = Field(default=None, exclude_if=absent)
    change_set_state: Literal["open", "merged", "partially_merged", "closed"] | None = Field(
        default=None, exclude_if=absent
    )
    #: The code session that holds it now (ADR 0344 point 7): left out of the answer while none does.
    held_by: HandoffHeldBy | None = Field(default=None, exclude_if=absent)
    totals: Totals = Field(default_factory=Totals)
    #: The budget given at launch (or by the workflow), if any; the policy's applies otherwise.
    budget_usd: float | None = None
    estimate: CostEstimate | None = None
    #: Who started the work item (ADR 0077): `person:<email>`, `tracker:<source>`…
    initiated_by: str | None = None
    #: Who filed it, as its tracker names them (#1179): Jira's reporter (`Name <e-mail>`), the author's
    #: login on GitHub or GitLab, the person's e-mail in the console; `None` before 0.21.5.
    reporter: str | None = None
    #: Who holds it (ADR 0247 §1), beside `initiated_by` and never instead of it; `None` when nobody does,
    #: every work item born before S89-75 included, and in a redacted entry.
    responsible: ResponsibleDto | None = None
    #: The restricted knowledge bases its runs were served (ADR 0114).
    restricted_knowledge: list[str] = Field(default_factory=list)
    #: A list entry the caller may not read (ADR 0114, point B): only the listed fields are filled.
    redacted: bool = False
    created_at: datetime
    closed_at: datetime | None = None
    #: True for a work item a demonstration history import wrote (ADR 0216): no workflow ran it.
    imported: bool = False
    #: The platform keeps this work item's comments on its timeline whatever the project's tracker: a
    #: fan-out's child (ADR 0199) or an imported work item has no issue outside (#3818).
    comments_stay_here: bool = False
    #: The work items it waits for (ADR 0308 §1), in the project's order (by key number).
    blocked_by: list[WorkItemBlocker] = Field(default_factory=list)
    #: One of them is still open.
    blocked: bool = False
    #: A start or a resume was asked while it was blocked (ADR 0308 §2): it is made once the last blocker
    #: closes as done.
    start_when_unblocked: bool = False
    #: What arrived on it since it was opened (S112-64), the oldest first: on one work item read alone,
    #: never in a list, and left out while nothing did.
    received_messages: list[AppReceivedMessage] | None = Field(default=None, exclude_if=absent)


class WorkItemPage(Dto):
    items: list[WorkItemDto]
    meta: PageMeta


class ReceivedEventDto(Dto):
    """A webhook event the project received, and what the platform did with it (S42-06f)."""

    id: str
    received_at: datetime
    source: str
    event_type: str
    delivery_id: str | None = None
    outcome: str
    work_item_key: str | None = None
    work_item_id: str | None = None
    summary: str


class TriggerDto(Dto):
    """A project's HTTP trigger (S56-01, ADR 0113): what it opens, where it is called, whether it has
    a token. The token itself is shown once, when it is minted. A trigger fed by a chat connector (ADR 0273
    section 15) names it in `connector` and has no `url`: it has no door."""

    name: str
    url: str | None = None
    connector: str | None = None
    workflow: str | None = None
    title: str
    key: str | None = None
    labels: list[str] = Field(default_factory=list)
    fields: dict[str, str] = Field(default_factory=dict)
    when: dict[str, Any] = Field(default_factory=dict)
    auth: Literal["token", "signature"] = "token"
    has_token: bool = False
    token_created_at: datetime | None = None


class TriggerPage(Dto):
    """One page of a project's declared triggers, in the order its configuration declares them (ADR 0206)."""

    items: list[TriggerDto]
    meta: PageMeta


class TriggerTokenDto(Dto):
    """A trigger's new token, shown once: only its SHA-256 is kept."""

    name: str
    url: str
    token: str
    #: The HMAC key of `X-Tranibor-Signature` (S56-04); it changes with the token.
    signing_secret: str


class TriggerAck(Dto):
    """What a trigger call did: the outcome `received_events` recorded, or a replayed delivery."""

    accepted: bool
    duplicate: bool = False
    outcome: str | None = None
    work_item_id: str | None = None
    work_item_key: str | None = None
    workflow: str | None = None


class ReceivedEventPage(Dto):
    items: list[ReceivedEventDto]
    meta: PageMeta


class TrackerWrite(Dto):
    """The tracker write behind a timeline entry (ADR 0107 point 4)."""

    type: str
    account: str | None = None


class TimelineEntry(Dto):
    ts: datetime
    kind: str
    title: str
    detail: str | None = None
    actor: str | None = None
    actor_kind: str = "system"
    ref_id: str | None = None
    cost_usd: float | None = None
    via: TrackerWrite | None = None
    #: A run's entry: its phases (ADR 0326), so the timeline tells its wait for a slot from its work.
    phases: RunPhasesDto | None = None


class TimelinePage(Dto):
    """One page of a work item's timeline, oldest first (ADR 0206)."""

    items: list[TimelineEntry]
    meta: PageMeta


class HandOffEvent(Dto):
    """A hand-over receipt (S25-04): a run produced or read an output, under this digest."""

    kind: Literal["produced", "read"]
    digest: str
    run_id: str
    stage: str | None = None
    attempt: int | None = None
    at: datetime


class HandOff(Dto):
    """A step output and its receipts, in order; `current_digest` is the digest of what it is
    worth today: the one of the last "produced" receipt, unless it was modified afterwards."""

    output: str
    current_digest: str | None = None
    events: list[HandOffEvent] = Field(default_factory=list)


class HandOffPage(Dto):
    """One page of a work item's hand-offs, in the order their first receipt was written (ADR 0206)."""

    items: list[HandOff]
    meta: PageMeta


JourneyMoveKind = Literal[
    "start",
    "nominal",
    "reject",
    "changes_requested",
    "retry",
    "escalate",
    "default",
    "resume",
    "migrated",
    "other",
]


class JourneyMove(Dto):
    """The ticket left `from` for `to`, and the graph edge that led it there (S22-01)."""

    model_config = ConfigDict(populate_by_name=True)

    at: datetime
    from_: str | None = Field(default=None, alias="from")
    to: str
    kind: JourneyMoveKind
    transition_id: str | None = None
    reason: str | None = None


class JourneyStep(Dto):
    """What an actor did for the ticket, on a transition: a run, a request, an action."""

    id: str
    kind: Literal["agent", "human", "action"]
    transition_id: str | None = None
    actor: str | None = None
    role: str | None = None
    attempt: int = Field(default=1, ge=1)
    status: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    summary: str | None = None
    verdict: str | None = None
    cost_usd: float = 0.0
    model: str | None = None
    decided_by: str | None = None
    due_at: datetime | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class WorkItemJourney(Dto):
    """A ticket's journey through ITS workflow, in one read: the map of the version it is
    pinned to, its moves from state to state, and each step of each actor (S22-01)."""

    work_item_id: str
    tracker_key: str | None = None
    workflow_name: str | None = None
    workflow_version: int | None = None
    initial: str | None = None
    state: str
    closed: bool = False
    graph: dict[str, Any]
    process: list[dict[str, Any]] = Field(default_factory=list)
    moves: list[JourneyMove] = Field(default_factory=list)
    steps: list[JourneyStep] = Field(default_factory=list)


class DecisionRequest(Dto):
    request_id: str | None = None
    #: `approve`, `complete`: the transition taken among those the request offers (`payload.choices`, ADR
    #: 0320); `None`: the request's own transition, the first offered.
    transition_id: str | None = None
    kind: Literal["approve", "reject", "answer", "scope_change", "complete"]
    answer: str | None = None
    reason: str | None = None
    granted_paths: list[str] = Field(default_factory=list)
    #: `complete`: the values of the task's form, and the attestation (S20-06).
    values: dict[str, Any] = Field(default_factory=dict)
    attested: bool = False


class WorkItemAction(Dto):
    action: Literal["pause", "resume", "stop", "migrate", "rerun_stage", "mark_agent_ready", "reroute"]
    workflow_def_id: str | None = None
    #: `reroute`: the name of the workflow the work item moves to, at its initial state (ADR 0123).
    workflow: str | None = Field(default=None, min_length=1, max_length=100)
    state_mapping: dict[str, str] = Field(default_factory=dict)
    run_id: str | None = None
    reason: str | None = None
    #: `rerun_stage`: money granted on top of the ticket budget (USD), recorded in the audit log.
    #: Required when the work item's budget is spent (S27-04, ADR 0047).
    top_up_usd: float | None = Field(default=None, gt=0)
    #: `mark_agent_ready`, `resume`: go past the work items it waits for that are still open (ADR 0308 §2),
    #: audited `workitem.force`. Without it, a blocked work item answers 409 and the start waits for them.
    force: bool = False


class WorkItemCommentCreate(Dto):
    """A person's comment on a work item (S63-83): markdown, posted through the project's tracker."""

    markdown: str = Field(min_length=1, max_length=10_000)


class WorkItemComment(Dto):
    """The comment as it was taken. `ref` is the tracker's comment id, or the timeline entry's when the
    platform keeps the work item (`posted_to_tracker` false)."""

    ref: str
    tracker: str
    posted_to_tracker: bool
    url: str


class StopRequest(Dto):
    """A stop and why (ADR 0142): the reason is audited and shown on the work item."""

    reason: str = Field(min_length=1, max_length=500)


class ToolConnector(Dto):
    """An organisation connector a run's agent may call, and the account it calls as (ADR 0107)."""

    name: str
    type: str
    auth_scheme: str | None = None
    account: str | None = None


class RunDto(RunSummary):
    work_item_id: str
    project_slug: str
    transition_id: str | None = None
    actor: str | None = None
    executor_kind: str | None = None
    executor_ref: str | None = None
    #: A run's instants (ADR 0326): `queued_at` is `started_at` (its creation, which `started_at` keeps
    #: meaning), then when its executor gave it a slot, when its runner first called, when it ended, when its
    #: outcome was applied to its work item. Null when not reached, or not measured (a run before S101-01).
    queued_at: datetime | None = None
    admitted_at: datetime | None = None
    ready_at: datetime | None = None
    ended_at: datetime | None = None
    settled_at: datetime | None = None
    phases: RunPhasesDto = Field(default_factory=RunPhasesDto)
    tokens: Totals = Field(default_factory=Totals)
    gateway_key_id: str | None = None
    result: StageResult | None = None
    transcript_url: str | None = None
    context_pack_url: str | None = None
    playbook_checksum: str | None = None
    allowed_paths: list[str] = Field(default_factory=list)
    agent_slug: str | None = None
    agent_version: int | None = None
    initiated_by: str | None = None
    #: Where placement put the run, and on which credential (ADR 0262 §7, ADR 0264 §1): recorded facts, null
    #: for a run placed before they were recorded.
    executed_at: str | None = None
    credential: Literal["gateway", "subscription"] | None = None
    #: The effort the agent version is configured with (ADR 0255, S91-21), read when the run is shown.
    #: The step's own effort is not kept on the run, so this is the version's, not always what ran.
    configured_effort: Effort | None = None
    #: The effort the run was applied with (S91-24): what the model resolution decided, `auto` for a model
    #: that cannot reason. Null for a run that began before it was recorded.
    effort: Effort | None = None
    tool_connectors: list[ToolConnector] = Field(default_factory=list)


class AgentRunPage(Dto):
    """One page of an agent's runs, newest first (ADR 0206)."""

    items: list[RunDto]
    meta: PageMeta


class RunPage(Dto):
    """One page of a work item's runs, oldest first (ADR 0206)."""

    items: list[RunDto]
    meta: PageMeta


class ProjectRunDto(RunDto):
    """A run in a project's list of runs (OR-1204A-project-runs): the run, and the work item it ran for."""

    work_item_key: str
    work_item_title: str


class ProjectRunPage(Dto):
    """One page of a project's runs, newest first (ADR 0206)."""

    items: list[ProjectRunDto]
    meta: PageMeta


class RunEventDto(Dto):
    seq: int
    type: str
    ts: datetime
    payload: dict[str, Any] = Field(default_factory=dict)


class RunEventPage(Dto):
    """One page of a run's ACP log, oldest first: the order of `seq` a tail reads (ADR 0206)."""

    items: list[RunEventDto]
    meta: PageMeta


class RunEventIn(Dto):
    seq: int = Field(ge=0)
    type: str
    ts: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class RunEventsBatch(Dto):
    events: list[RunEventIn]


class RunInputFile(Dto):
    """A declared input of a run, as the runner mounts it in `.tranibor/inputs/` (ADR 0049)."""

    name: str
    version: int
    filename: str
    type: str
    media_type: str
    digest: str
    size: int


class RunInputFilePage(Dto):
    """One page of the declared inputs of a run (ADR 0206), in the order its transition declares them."""

    items: list[RunInputFile]
    meta: PageMeta


class RunSkillPage(Dto):
    """One page of the skills a run's `StageInput` names, files included, in its order (ADR 0206)."""

    items: list[dict[str, Any]]
    meta: PageMeta


class RunKnowledgePage(Dto):
    """One page of the knowledge bases a run's `StageInput` names, documents included (ADR 0206)."""

    items: list[dict[str, Any]]
    meta: PageMeta


class ArtifactPage(Dto):
    """One page of the revisions of a work item's artifacts, by name then version (ADR 0206)."""

    items: list[Artifact]
    meta: PageMeta


class ArtifactRef(Dto):
    url: str
    content_type: str = "application/json"
    size_bytes: int | None = None
    inline: str | None = None


class RunLogsDto(Dto):
    """The runner pod's log tail and how the pod ended (S36-02, S36-03), redacted.

    `source`: `live` while the pod runs (a snapshot refreshed at each orchestrator poll),
    `archive` once the run has ended, `none` when nothing was captured (yet).
    """

    source: Literal["live", "archive", "none"]
    state: str
    exit_code: int | None = None
    reason: str | None = None
    message: str = ""
    lines: list[str] = Field(default_factory=list)
    truncated: bool = False
    error: str | None = None
    captured_at: datetime | None = None


class ContextBreakdownDto(Dto):
    """One model call's context (`ContextBreakdown`, ADR 0141 §3): numbers only. `prompt_tokens` is the
    model's own count; the sections are estimated and scaled to sum to it."""

    call: int
    at: datetime
    model: str
    prompt_tokens: int
    max_input_tokens: int | None = None
    source: Literal["loop", "hosted_proxy", "gateway"] | None = None
    sections: dict[str, int] = Field(default_factory=dict)


class RunContextPoint(Dto):
    call: int
    at: datetime
    prompt_tokens: int


class RunContextDto(Dto):
    """What fills a run's context (`RunContext`): the last breakdown and the series of kept totals."""

    run_id: str
    measurable: bool
    backend: str | None = None
    latest: ContextBreakdownDto | None = None
    series: list[RunContextPoint] = Field(default_factory=list)


class RunAgentNode(Dto):
    """A node of the run's tree (ADR 0154 §5): the run's agent or a sub-agent it delegated to."""

    id: str
    parent_id: str | None = None
    kind: Literal["agent", "subagent"]
    tool: str | None = None
    status: Literal["running", "completed", "failed"]
    started_at: datetime
    ended_at: datetime | None = None
    tool_calls: int = Field(ge=0)


class RunAgentList(Dto):
    items: list[RunAgentNode]


class DiffFileDto(Dto):
    path: str
    status: str = "modified"
    additions: int = 0
    deletions: int = 0
    patch: str | None = None
    in_scope: bool = True


class DiffSummaryDto(Dto):
    base: str | None = None
    head: str | None = None
    files: list[DiffFileDto] = Field(default_factory=list)
    additions: int = 0
    deletions: int = 0


class ScopeChangeRequestIn(Dto):
    paths: list[str] = Field(min_length=1)
    justification: str


class ScopeChangeDecision(Dto):
    decision: Literal["granted", "pending", "denied"]
    allowed_paths: list[str] = Field(default_factory=list)
    reason: str | None = None


class QuestionIn(Dto):
    text: str
    options: list[str] = Field(default_factory=list)
    #: The option the agent would pick, word for word one of `options`, and why (LEARNING-49).
    recommended: str | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _recommendation_is_an_option_and_justified(self) -> QuestionIn:
        if self.recommended is None and self.reason is None:
            return self
        if self.recommended not in self.options or not self.reason:
            raise ValueError("`recommended` must be one of `options`, and come with its `reason`")
        return self


class RunTicketComment(Dto):
    author: str
    body: str
    ts: datetime


class RunTicket(Dto):
    key: str
    title: str
    body: str = ""
    #: The ticket's fields (ADR 0031): the arrival date, the position, what the agent must know.
    fields: dict[str, Any] = Field(default_factory=dict)
    #: What is set for the project, for a script step only; absent otherwise (S112-75).
    settings: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: not value)
    url: str | None = None
    spec_markdown: str | None = None
    plan_markdown: str | None = None
    comments: list[RunTicketComment] = Field(default_factory=list)


class GitGrant(Dto):
    """One owner's token of a scope of several repositories (ADR 0275 §8): it opens that owner's
    repositories of the scope, and no other."""

    owner: str
    repositories: list[str]
    token: str
    expires_at: datetime


class GitToken(Dto):
    """A git token for ONE run: the App's, limited to its repository, one hour (S22-07).

    A scope of several repositories (ADR 0275 §8) adds `grants`, one per owner; `token`, `expires_at` and
    `repository` stay the lead member's, so a runner that reads one token still reads one."""

    token: str | None = None
    expires_at: datetime | None = None
    repository: str | None = None
    grants: list[GitGrant] | None = Field(default=None, exclude_if=absent)


class CiLogs(Dto):
    logs: str = ""
    ref: str | None = None


class RunActionDecision(Dto):
    """One decision on an action, as the agent that proposed it reads it: who decided is a role."""

    decision: str
    #: `approver` (a person; never their name), or `policy` for an action born approved
    by: Literal["approver", "policy"]
    at: str | None = None
    reason: str | None = None


class RunAction(Dto):
    """An action this run proposed through a tool, and what became of it (ADR 0251 §2)."""

    action: str
    status: str
    title: str
    decisions: list[RunActionDecision] = Field(default_factory=list)
    #: the reason the person wrote, once rejected; read as data from outside the frame
    reason: str | None = None
    #: what the write returned, once succeeded (bounded as a tool result is)
    result: dict[str, Any] | None = None
    #: the error, once failed or in doubt
    error: str | None = None
    #: what the injection guard suspected in the reason or the result (ADR 0251 §2)
    suspicions: list[dict[str, str]] = Field(default_factory=list)
