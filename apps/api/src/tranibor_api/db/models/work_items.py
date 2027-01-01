# SPDX-License-Identifier: Apache-2.0
"""Work items, their runs and run events, human requests, events and findings; who holds a work item, and
the history of who held it (ADR 0247)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship, synonym

from ..base import Base, Json, PkMixin, TimestampMixin, utcnow, uuid7
from .responsible_values import RESPONSIBILITY_GESTURES, RESPONSIBLE_SOURCES, RESPONSIBLE_STATES

#: The credentials of a person's own session (`PERSON_CREDENTIALS` of `decision_session.py`): the only ones
#: an acceptance is made through (ADR 0247 §2).
PERSON_SESSION_CREDENTIALS = ("cookie", "frame", "surface")
#: What an acceptance by the person is made through: their session, or their own API token where the
#: deployment lets it (ADR 0405), which lends less (`WorkItem.responsible_by_token`).
ACCEPTING_CREDENTIALS = (*PERSON_SESSION_CREDENTIALS, "api_token")
#: The audit action of each gesture (ADR 0247 §5): `workitem.responsible.<gesture>`.
RESPONSIBILITY_AUDIT_ACTIONS = {
    gesture: f"workitem.responsible.{gesture}" for gesture in RESPONSIBILITY_GESTURES
}


def _one_of(column: str, values: tuple[str, ...]) -> str:
    """A check that `column` is null or one of `values`."""
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


#: A run's credential source (ADR 0264 §1, `RunCredential`).
RUN_CREDENTIALS = ("gateway", "subscription")
#: Where a run executed (ADR 0262 §7): the platform, or a named outpost.
EXECUTED_AT_CHECK = "executed_at = 'platform' OR (executed_at LIKE 'outpost:%' AND length(executed_at) > 8)"


class WorkItem(Base, PkMixin, TimestampMixin):
    __tablename__ = "work_items"
    __table_args__ = (
        UniqueConstraint("project_id", "tracker_key", name="project_tracker_key"),
        Index("ix_work_items_project_state", "project_id", "state"),
        CheckConstraint(
            "(responsible_user_id IS NULL) = (responsible_state IS NULL)"
            " AND (responsible_user_id IS NULL) = (responsible_since IS NULL)"
            " AND (responsible_user_id IS NULL) = (responsible_source IS NULL)",
            name="responsible_named",
        ),
        CheckConstraint(_one_of("responsible_state", RESPONSIBLE_STATES), name="responsible_state"),
        CheckConstraint(_one_of("responsible_source", RESPONSIBLE_SOURCES), name="responsible_source"),
        CheckConstraint(
            "responsible_agreement_id IS NULL OR responsible_state = 'accepted'", name="responsible_agreement"
        ),
        CheckConstraint(
            "NOT responsible_by_token OR (coalesce(responsible_state, '') = 'accepted'"
            " AND responsible_agreement_id IS NULL)",
            name="responsible_by_token",
        ),
    )

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    tracker_key: Mapped[str] = mapped_column(String(255), index=True)
    title: Mapped[str] = mapped_column(String(500))
    body_snapshot: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    size: Mapped[str | None] = mapped_column(String(4), nullable=True)
    risk: Mapped[str | None] = mapped_column(String(8), nullable=True)
    state: Mapped[str] = mapped_column(String(64), default="inbox", index=True)
    #: The VERSION of the workflow the ticket was born in (ADR 0031): publishing a new version never
    #: moves it; only `migrate` does, on purpose.
    workflow_def_id: Mapped[str | None] = mapped_column(
        ForeignKey("workflow_defs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    policy_id: Mapped[str | None] = mapped_column(
        ForeignKey("policies.id", ondelete="SET NULL"), nullable=True
    )
    temporal_wf_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: Who filed the work item, as its tracker names them (Jira: the reporter, `Name <e-mail>`; GitHub,
    #: GitLab: the author's login; the console: the person's e-mail). Written once at birth (#1179):
    #: an agent whose rules depend on the requester reads it. Personal data, never in a redacted entry.
    reporter: Mapped[str | None] = mapped_column(String(320), nullable=True)
    #: Who started the work item, as `<kind>:<subject>` (`services/initiator.py`, ADR 0077 §2):
    #: written once at birth by the door it came through; `None` for a work item born before S40-22.
    initiated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: The restricted knowledge bases its runs were served (ADR 0114): only ever added to; reading the
    #: work item and everything under it needs reading every one of them (`knowledge/marked.py`).
    restricted_knowledge: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    #: A migration (`migrate`, `reroute`) sent while the work item was paused (ADR 0308 §6): its interpreter
    #: applies it at the resume; until then the item says so (`{workflow, version, workflow_def_id, action,
    #: by, at}`). Cleared when the interpreter records it, applied or refused, and when the work item ends.
    pending_migration: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The person of a personal app who started it by a gesture (ADR 0401): only `startFromApp` writes it.
    app_person_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: Filed with `start: false`: until it has an interpreter (`temporal_wf_id`), only a person or the caller
    #: that filed it starts it, never the catch-up of a project whose tracker is internal (ADR 0201 §7).
    start_held: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: A start or a resume asked while it was blocked (ADR 0308 §2): `{action, user_id, email, at}`. The last
    #: blocker closing as done makes it, as that person; one ending otherwise drops it. `None`: nobody asked.
    start_when_unblocked: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: Why the ticket's interpreter died (`{message, activity, at}`), or nothing.
    #: Set by the workflow itself as it dies, cleared when it restarts.
    failure: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    allowed_paths: Mapped[list[str]] = mapped_column(Json, default=list)
    #: The ticket's fields, validated at birth by `metadata.inputs` of its workflow (ADR 0031).
    fields: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    pr_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: How many times the work item came back after it ended (C1): its ticket reopened, its start label
    #: applied again, a trigger delivery. Each is a new pass of the same item and the next run of the same
    #: interpreter id; what the earlier passes left stays where it is (`services/recurrence.py`).
    recurrence: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    #: When the current pass began: its attempts budget and its ticket spend count from there.
    recurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    totals: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    documents: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)  # spec_markdown, plan_markdown…
    #: What people granted on top of the ticket budget, in USD (S27-04, ADR 0047). Each grant is in
    #: the audit log (`workitem.budget_top_up`).
    budget_top_up_usd: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    #: The budget given at launch, or by the workflow's `budget.ticket_usd` (S27-06, ADR 0047). It
    #: only tightens the policy's ticket budget; `None`: the policy's applies.
    budget_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    #: Written by a demonstration history import (ADR 0216), never by a run: nothing measured it.
    imported: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: Who holds the work item (ADR 0247 §1), beside its initiator and never instead of it: a person, or
    #: nobody (`None`, every work item born before S89-75). `initiated_by`, `reporter` and `created_by` stay
    #: what the door wrote. A person who holds a work item is not deleted (`RESTRICT`): a gesture releases it.
    responsible_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    #: `offered` or `accepted` (`RESPONSIBLE_STATES`); null exactly when nobody holds it.
    responsible_state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Since when the holder holds it in that state.
    responsible_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: The agreement the holder accepted it through in advance (ADR 0404); null when they accepted by hand.
    responsible_agreement_id: Mapped[str | None] = mapped_column(
        ForeignKey("standing_acceptances.id"), nullable=True
    )
    #: The holder accepted it through their API token (ADR 0405): it lends their subscription only.
    responsible_by_token: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: The door or the gesture that named the holder (`RESPONSIBLE_SOURCES`).
    responsible_source: Mapped[str | None] = mapped_column(String(16), nullable=True)

    runs: Mapped[list[Run]] = relationship(back_populates="work_item", cascade="all, delete-orphan")


class WorkItemResponsibility(Base, PkMixin):
    """One change of a work item's holder (ADR 0247 §5): from whom, to whom, the state and the source it
    gave, the gesture, the reason, who made it and through which credential (`via`: `cookie`, `frame`,
    `surface`, a token's kind, or `system` for a door or a membership change), and when. A row that gives
    `accepted` was made by the person who holds the item after it, from their own session (ADR 0247 §2) or
    their own API token (ADR 0405), or names their agreement (ADR 0404).

    Only ever added to, on PostgreSQL: the API's role holds a policy to read and one to insert, under forced
    row-level security keyed on the project as `work_items` is, and a row's project must be its work item's;
    `UPDATE` and `TRUNCATE` are revoked from every role, the table's owner included, and a trigger refuses an
    update or a delete whatever the policies say. A work item's or a project's deletion takes its rows with
    it (their foreign keys' cascade, which the trigger lets through)."""

    __tablename__ = "work_item_responsibility"
    __table_args__ = (
        CheckConstraint("(to_user_id IS NULL) = (state IS NULL)", name="named_state"),
        CheckConstraint("(to_user_id IS NULL) = (source IS NULL)", name="named_source"),
        CheckConstraint(_one_of("state", RESPONSIBLE_STATES), name="state"),
        CheckConstraint(_one_of("source", RESPONSIBLE_SOURCES), name="source"),
        CheckConstraint(
            "(coalesce(state, '') <> 'accepted' OR (by_user_id IS NOT NULL AND by_user_id = to_user_id"
            f" AND {_one_of('via', ACCEPTING_CREDENTIALS)}))"
            " OR (agreement_id IS NOT NULL AND by_user_id IS NULL AND via = 'system')",
            name="accepted_by_self",
        ),
        CheckConstraint(
            "agreement_id IS NULL OR (state = 'accepted' AND by_user_id IS NULL AND via = 'system')",
            name="agreement",
        ),
        Index("ix_work_item_responsibility_item_at", "work_item_id", "at"),
    )

    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"))
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    #: The holder before the change; `None` when nobody held it.
    from_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    #: The holder after the change; `None` when nobody holds it (a refusal, a release).
    to_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    #: The state the change gave (`RESPONSIBLE_STATES`); null exactly when nobody holds it after the change.
    state: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: One of `RESPONSIBILITY_GESTURES`.
    gesture: Mapped[str] = mapped_column(String(16))
    #: The source the change gave the holder (`RESPONSIBLE_SOURCES`); null when nobody holds it after it.
    source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Why, in the words of whoever made the change: never in the event (ADR 0247 §5).
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Who made the change; `None` for the system (a door, a membership change).
    by_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=True)
    via: Mapped[str] = mapped_column(String(32))
    #: The agreement that accepted for the holder (ADR 0404): theirs, in force, for this project. PostgreSQL
    #: checks it as the row is written.
    agreement_id: Mapped[str | None] = mapped_column(ForeignKey("standing_acceptances.id"), nullable=True)
    at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), default=utcnow, nullable=False
    )


class Run(Base, PkMixin, TimestampMixin):
    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_project_status", "project_id", "status"),
        CheckConstraint(EXECUTED_AT_CHECK, name="executed_at"),
        CheckConstraint(_one_of("credential", RUN_CREDENTIALS), name="credential"),
        # `services.run_audit.ended_at`: what the summary pass and the retention filter and order on.
        Index("ix_runs_ended", text("coalesce(ended_at, started_at, created_at)"), "id"),
    )

    # A run's identifier is NOT a UUID: it is deterministic and readable,
    # `<ticket>-<transition>-<attempt>` (activities/stage.py), and it is what makes
    # the stage replayable without creating a second run. The 36 characters inherited from `PkMixin`
    # are not enough: PostgreSQL answers "value too long for type character
    # varying(36)", where SQLite, which does not enforce lengths, says nothing.
    id: Mapped[str] = mapped_column(String(128), primary_key=True, default=uuid7)
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    stage_role: Mapped[str] = mapped_column(String(32), index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    actor: Mapped[str | None] = mapped_column(String(64), nullable=True)
    backend: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: The effort the model resolution applied to this run (ADR 0255, S91-24); null when none was recorded.
    effort: Mapped[str | None] = mapped_column(String(8), nullable=True)
    executor_kind: Mapped[str | None] = mapped_column(String(32), nullable=True)
    #: The registry agent that made this run, and its version (ADR 0033); empty for a playbook.
    agent_slug: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    agent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: The draft a trial runs (S32-03), as the API checked it: a trial is no registry agent's run, so its
    #: tools are read from here (the broker, the run's access). Written by the orchestrator, never by a run.
    trial_spec: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    executor_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    #: Why the run is `queued`, in the executor's words ("waiting for a slot ..."):
    #: the orchestrator keeps its latest message while the run waits and clears it when the run starts or
    #: ends (finding #3299). Null for a run that is not waiting.
    queued_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The run waits for a place under its organisation's limit of agents at work (ADR 0379), and this is when
    #: it last asked for one: nothing of it is prepared, reserved or minted yet. Null for every other run, the
    #: ones that hold a place included. A run that stopped asking (its interpreter died) lets the others pass.
    place_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: When the run was created, before any executor admitted it: its `queued_at` (ADR 0326), under the name
    #: it has always had, which every duration read so far (`duration_s`, a remote agent's declared cost)
    #: keeps.
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: A run's phases (ADR 0326, `tranibor_core.run_phases`): when the executor gave it a slot (`queued_at`
    #: for an executor without a queue), when its runner first called the platform, when its outcome was
    #: applied to its work item. Null for a run before S101-01, and for an instant not reached yet.
    admitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: When the interpreter applied this run's outcome to its work item (#552): written with the
    #: state the decision moved it to. A run over but not decided is read back by a restarted
    #: interpreter; a decided one is a spent attempt, and a later pass plays the next one.
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tokens: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    # A run's spend is read from the gateway only once: this flag prevents double counting.
    spend_collected: Mapped[bool] = mapped_column(Boolean, default=False)
    gateway_key_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    stage_input: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    transcript_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: How the run's pod ended and the last lines of its log, redacted (S36-02, `RunLogArchive`).
    #: Written once, at the end of the run, by the orchestrator through the `Executor` protocol.
    log_archive: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    context_pack_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    context_pack: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    playbook_checksum: Mapped[str | None] = mapped_column(String(80), nullable=True)
    allowed_paths: Mapped[list[str]] = mapped_column(Json, default=list)
    #: The run's chain (ADR 0077 §2), written at stage start by the orchestrator, never by the agent:
    #: its work item's initiator, and the runs whose outputs the step reads as declared inputs (the
    #: latest `produced` receipt of each). `None` on both for a run started before S40-22.
    initiated_by: Mapped[str | None] = mapped_column(String(255), nullable=True)
    inputs_from: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    #: What the data's housekeeping did of this ended run (ADR 0358): its `run.finish` audit entry written,
    #: its journal compacted, its journal removed. `resume_run` clears the three.
    finish_audited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    compacted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detail_pruned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: Written by a demonstration history import (ADR 0216), never by a run: nothing measured it.
    imported: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: Where placement put the run before its model and its money (ADR 0262 §7): `platform`, or
    #: `outpost:<id>` for its work owner's runner. A recorded fact, not an assurance level. `None` for a run
    #: placed before S89-18, and for a step placement does not judge (a job, a decision).
    executed_at: Mapped[str | None] = mapped_column(String(160), nullable=True)
    #: The run's credential source (ADR 0264 §1, `RUN_CREDENTIALS`): never in `StageInput`.
    credential: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Whose run this is (ADR 0262 §8, ADR 0248 §1): the owner of the personal space it belongs to, else the
    #: work item's accepted responsible person, never its initiator; `None` when nobody holds it. It says
    #: whose run it is, not where it executes (`executed_at`). A snapshot beside the chain.
    work_owner_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    #: For whom the run acts (ADR 0248 §1): `initiator:<user_id>` (a person who started the work, ADR 0097
    #: §1), and in phase C `responsible:<user_id>` or `delegation:<id>`; `None` when nobody stands behind
    #: it. A snapshot beside the chain, never a credential.
    on_behalf_of: Mapped[str | None] = mapped_column(String(255), nullable=True)

    work_item: Mapped[WorkItem] = relationship(back_populates="runs")
    events: Mapped[list[RunEvent]] = relationship(back_populates="run", cascade="all, delete-orphan")

    #: The first of a run's phases (ADR 0326): its creation, stored as `started_at`.
    queued_at: Mapped[datetime | None] = synonym("started_at")


class RunEvent(Base, PkMixin):
    __tablename__ = "run_events"
    __table_args__ = (
        UniqueConstraint("run_id", "seq", name="run_seq"),
        Index("ix_run_events_ts", "ts"),
    )

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    run: Mapped[Run] = relationship(back_populates="events")


class HumanRequest(Base, PkMixin, TimestampMixin):
    __tablename__ = "human_requests"

    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: Who an organisation administrator reassigned the request to (ADR 0153): `{user, group}`, which
    #: replaces the workflow's actor for this request only. Null: the workflow's actor answers.
    assignee: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: What a person's client prepared for this request through the MCP door (ADR 0163): `{kind, answer,
    #: reason, values, note, summary, by, via, at}`. A proposal, never a decision; one per request.
    draft: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The action this request's decision released, once (ADR 0391 point 7, `services/decision_permits.py`).
    spent_by: Mapped[str | None] = mapped_column(String(36), nullable=True)


class Event(Base, PkMixin):
    __tablename__ = "events"
    __table_args__ = (Index("ix_events_project_ts", "project_id", "ts"), Index("ix_events_ts", "ts"))

    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), nullable=True, index=True
    )
    type: Mapped[str] = mapped_column(String(80), index=True)
    subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Finding(Base, PkMixin, TimestampMixin):
    __tablename__ = "findings"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    origin_work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True
    )
    origin_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(300))
    type: Mapped[str] = mapped_column(String(32))
    severity: Mapped[str] = mapped_column(String(16), index=True)
    evidence: Mapped[str] = mapped_column(Text)
    suggested_fix: Mapped[str | None] = mapped_column(Text, nullable=True)
    estimate: Mapped[str | None] = mapped_column(String(4), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    created_work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True
    )
    duplicate_of: Mapped[str | None] = mapped_column(String(36), nullable=True)
    occurrences: Mapped[int] = mapped_column(Integer, default=1)
    relevant: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    embedding: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    #: Written by a demonstration history import (ADR 0216), never by a run: nothing measured it.
    imported: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
