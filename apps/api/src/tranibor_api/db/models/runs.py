# SPDX-License-Identifier: Apache-2.0
"""What a run leaves behind: actions and effects, hand-offs, artifacts, decisions, inbound events."""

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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin, utcnow


class A2aPushConfig(Base, PkMixin, TimestampMixin):
    """A URL an A2A client registered to hear of a task (ADR 0078 §5, S40-23d).

    Bound to the `chg_` token that registered it: deleted with it, and read again before each
    delivery. The signing secret and the client's own token are sealed in the secret store under
    `a2a/push/<id>`, never here. `cursor_*` is the last event delivered: a delivery that fails
    leaves it, and the next pass sends again (at least once)."""

    __tablename__ = "a2a_push_configs"
    __table_args__ = (
        UniqueConstraint("work_item_id", "client", "config_id", name="uq_a2a_push_configs_client_config"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    api_token_id: Mapped[str] = mapped_column(ForeignKey("api_tokens.id", ondelete="CASCADE"), index=True)
    #: `jeton:<id>`, as the door's rate limit and audit name the client.
    client: Mapped[str] = mapped_column(String(255))
    #: The client's id for this registration (A2A `pushNotificationConfig.id`).
    config_id: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(Text)
    cursor_ts: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cursor_event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: What the last delivery said (A2A state, workflow state, pending request): an event that
    #: changes none of it moves the cursor without a call.
    last_view: Mapped[str | None] = mapped_column(String(400), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(400), nullable=True)
    #: Set once the final state is delivered, or the registration given up: no more deliveries.
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WebhookDelivery(Base, PkMixin):
    """Webhook deduplication: a delivery is processed only once."""

    __tablename__ = "webhook_deliveries"
    __table_args__ = (UniqueConstraint("source", "delivery_id", name="source_delivery"),)

    source: Mapped[str] = mapped_column(String(32), index=True)
    delivery_id: Mapped[str] = mapped_column(String(255))
    event_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    payload_digest: Mapped[str | None] = mapped_column(String(80), nullable=True)


class ReceivedEvent(Base, PkMixin):
    """A webhook event a project received, and what the platform did with it (S42-06f).

    One row per event of a verified delivery that reached a project — never the payload, a header, a
    comment or an email: the summary is built from typed fields. `webhook_deliveries` stays the
    deduplication table (one row per delivery, written before the outcome is known)."""

    __tablename__ = "received_events"
    __table_args__ = (Index("ix_received_events_project_received", "project_id", "received_at"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True
    )
    work_item_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: `jira`, `github`, `gitlab`, `tekton`, `argocd`, `alertmanager`, `plugin:<plugin>/<server>`,
    #: `trigger:<name>` (S56-01), `schedule:<name>`
    source: Mapped[str] = mapped_column(String(160))
    event_type: Mapped[str] = mapped_column(String(80))
    delivery_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    #: `created_work_item`, `started`, `signalled`, `boarded`, `labels_updated`,
    #: `ignored_no_item_key`, `ignored_not_agent_ready`, `already_open` or `refused` (S56-01)
    outcome: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(String(300), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class TriggerToken(Base, PkMixin):
    """The token of a project's HTTP trigger (S56-01, ADR 0113): its SHA-256, never the token.

    The trigger itself is declared in the project's configuration (`triggers:`); this row is what a
    caller must prove. Minting a new one replaces the old: one token per trigger, shown once."""

    __tablename__ = "trigger_tokens"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_trigger_tokens_project_name"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(63))
    token_sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DecisionRecordRow(Base, PkMixin):
    """One answered question and what followed it: the decision ledger (ADR 0121 §6, S52-05).

    A decision step's answer (`source = decision_model`), the confidence an agent declared
    (`source = agent`), one row per run and question, or a work item's routing by a decision model
    (`source = router`, no run, one row per work item: ADR 0123), written once.
    `transition` is filled when the workflow selects its next transition; the outcome fields when they
    become known — a person's verdict (`overridden`), the work item's end (`terminal`), its return
    (`reopened`). Calibration is computed from these rows (`services.decision_ledger`)."""

    __tablename__ = "decision_records"
    __table_args__ = (
        UniqueConstraint("run_id", "question", name="uq_decision_records_run_question"),
        Index("ix_decision_records_step", "project_id", "workflow", "step"),
        # A routing's record has no run (ADR 0123): one per work item and question.
        Index(
            "uq_decision_records_work_item_question_without_run",
            "work_item_id",
            "question",
            unique=True,
            postgresql_where=text("run_id IS NULL"),
            sqlite_where=text("run_id IS NULL"),
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    #: `None` for a work item's routing, recorded at its birth before any run (ADR 0123).
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), index=True, nullable=True
    )
    #: The work item's tracker key and the project's slug, as the contract names them.
    work_item_key: Mapped[str] = mapped_column(String(255))
    project_slug: Mapped[str] = mapped_column(String(64))
    workflow: Mapped[str] = mapped_column(String(100))
    workflow_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: The state the step ran from, and the step's transition.
    step: Mapped[str] = mapped_column(String(64))
    transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    question: Mapped[str] = mapped_column(String(64))
    #: `decision_model` or `agent`.
    source: Mapped[str] = mapped_column(String(16))
    model: Mapped[str] = mapped_column(String(200))
    model_version: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: A boolean, a number or a short text, kept as JSON.
    answer: Mapped[Any] = mapped_column(Json)
    probability: Mapped[float] = mapped_column(Float)
    #: The state the workflow went to after the step, once known.
    transition: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    overridden: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    #: `success`, `declined` or `cancelled`.
    terminal: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reopened: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Action(Base, PkMixin, TimestampMixin):
    """A governed action (ADR 0035): proposed, decided by re-authenticated humans,
    executed by Temporal (`action-<id>`), never inside the request that approves it. Its effects
    are recorded one by one (`action_effects`): a resumption does not redo what is done."""

    __tablename__ = "actions"
    __table_args__ = (Index("ix_actions_project_status", "project_id", "status"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    origin: Mapped[str] = mapped_column(String(16))
    #: what it does, as a name (`entra.create_user`, `arrivee.comptes`)  # lang: fr-ok - a recorded kind
    kind: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(300))
    justification: Mapped[str | None] = mapped_column(Text, nullable=True)
    params: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: [{effect, with, compensate?}]: played in order, compensated in reverse
    effects: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    #: {kind: user|agent|system, id, via?}
    proposed_by: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: {approvers: [{role, min}], step_up_minutes, separation_of_duties}
    approval: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    decisions: Mapped[list[dict[str, Any]]] = mapped_column(Json, default=list)
    status: Mapped[str] = mapped_column(String(24), default="pending_approval")
    result: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    temporal_wf_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    send_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  #: its approver's (ADR 0398)
    #: Proposed by a demonstration history import (ADR 0216, point 14): deciding it records the decision and
    #: plays nothing, and the relay never starts it.
    imported: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ActionEffect(Base, PkMixin, TimestampMixin):
    """An effect of an action, under its KEY (`<action>:<n>`): recorded BEFORE it is attempted,
    confirmed after. A replayed activity sees the key done and redoes nothing; an effect started
    and not confirmed (a killed worker) is retried: effects are idempotent by construction."""

    __tablename__ = "action_effects"
    __table_args__ = (UniqueConstraint("action_id", "position", name="uq_action_effects_action_position"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    action_id: Mapped[str] = mapped_column(ForeignKey("actions.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(128), unique=True)
    effect: Mapped[str] = mapped_column(String(128))
    params: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: started | done | compensated | compensation_failed | in_doubt | not_made
    status: Mapped[str] = mapped_column(String(24), default="started")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: What a person recorded once the effect was in doubt (S65-26, ADR 0149 §5): the outcome, who,
    #: when, their note and stated result, and the doubt's evidence (`in_doubt`). Null otherwise.
    settlement: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)


class HandOffReceipt(Base, PkMixin, TimestampMixin):
    """A receipt for a hand-off between stages (S25-04): a stage output, its digest, and the run that
    PRODUCED or READ it. A row never changes: a new revision makes a new receipt, and so does
    a read. This is what shows that the next stage read the exact revision produced,
    and that an output modified afterwards no longer has the digest of its receipt."""

    __tablename__ = "hand_off_receipts"
    __table_args__ = (
        UniqueConstraint(
            "work_item_id", "output", "digest", "run_id", "kind", name="uq_hand_off_receipts_passage"
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str] = mapped_column(ForeignKey("work_items.id", ondelete="CASCADE"), index=True)
    #: the name of the output: `spec_markdown`, `plan_markdown`, or the one a transition declares
    output: Mapped[str] = mapped_column(String(128))
    #: `sha256:<hex>` of the value, in canonical JSON (`services/recus.py`)
    digest: Mapped[str] = mapped_column(String(80))
    #: produced | read
    kind: Mapped[str] = mapped_column(String(16))
    run_id: Mapped[str] = mapped_column(String(64))
    #: the role of the run's stage, kept for display: a deleted run leaves its receipt readable
    stage: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ArtifactHead(Base, PkMixin, TimestampMixin):
    """A named output a person holds (ADR 0295 §2): its revisions are rows of `artifacts` with `head_id` set.

    Its owner's alone: on PostgreSQL a restrictive policy lets only the platform scope and the owner read
    it and its revisions (§3), and the application reads it through `artifact_access.readable` only (§8).
    `origin` is the discussion that first wrote it, kept as text with no foreign key so that it outlives the
    discussion. `layout` says how the content is laid out (`document`, `slides`, `sheet`, `page`, `diagram`):
    a fact of display, not a type. A head is erased with its discussion unless `kept_at` is set (S95-04).
    `published_version` is the one revision its readers read (S95-06, §9), set when it is first shared and
    moved by its owner; `published_at` is when it last moved; `published_title` and `published_layout` are
    the title and the layout it had then, which is what its readers are shown: a later write changes
    `title` and `layout`, the owner's, and nothing a reader sees. All four are null while nobody but the
    owner reads it.
    `installation_id` is the assistant installation whose discussion first wrote it (S95-08, §12), kept as
    text with no foreign key, as a discussion keeps its own: it is what the erasures of ADR 0133 §6, which
    are an installation's, find a head by once its discussion is gone. Null for a head no discussion wrote.

    `source_work_item_id` is set on a copy of a work item's output (S95-11, §14): the work item it was shared
    from, whose output carries the head's `name`; null for what an assistant wrote. One head per owner, work
    item and name. It goes with the work item.

    `owner_left_at` is when the owner lost their role in the organisation, null while nobody saw them without
    one; it says nothing while they hold a role. A shared artifact is held as it was for a time from there
    (`person_artifacts.owner_stands`, then `artifact_grants.settle_departures`), and the retention erases a
    copy of a work item's output once it is old enough (`person_artifacts.purge_left_copies`).

    `source_subscription_id` is set on the head a task subscription writes (S103-01, ADR 0335): each run of
    the task that ends in success copies its output there as the next revision. One head per owner,
    subscription and name; no foreign key, so that it outlives the subscription, which then writes no more."""

    __tablename__ = "artifact_heads"
    __table_args__ = (
        UniqueConstraint("owner_user_id", "origin", "name", name="uq_artifact_heads_owner_origin_name"),
        UniqueConstraint(
            "owner_user_id", "source_work_item_id", "name", name="uq_artifact_heads_owner_source_name"
        ),
        UniqueConstraint(
            "owner_user_id",
            "source_subscription_id",
            "name",
            name="uq_artifact_heads_owner_subscription_name",
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    owner_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    layout: Mapped[str | None] = mapped_column(String(16), nullable=True)
    origin: Mapped[str] = mapped_column(String(64))
    installation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    published_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    published_layout: Mapped[str | None] = mapped_column(String(16), nullable=True)
    kept_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), index=True, nullable=True
    )
    owner_left_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_subscription_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    #: The values its owner set for the parameters of its recipe (S102-05, ADR 0334 §5), `{script_digest,
    #: params}`: what the next run takes while its script is that one, outside the script and its digest. Null
    #: while they are the ones the newest recipe ran with. Read and written by `person_artifacts` only.
    recipe_params: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The offer a member took this automation from (S102-11, ADR 0338 §1), `tool_offers.id`: its script is
    #: the offer's owner's, and moves only to a newer approved offer of the same tool. Null for anything else.
    taken_offer_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)


class ArtifactRecord(Base, PkMixin, TimestampMixin):
    """One revision of a named output of a work item (ADR 0049) or of a person (ADR 0295): typed, stored,
    traced.

    An inline artifact (markdown, JSON) keeps its value in `content`; a file keeps its bytes in the
    object store under `storage_key`. Either way `digest` is the sha256 of the bytes served on
    download, recomputed on every read. A row never changes: a new content makes the next version.

    A row is held by a work item or by a person's head, never both and never neither (the check below).
    """

    __tablename__ = "artifacts"
    __table_args__ = (
        UniqueConstraint("work_item_id", "name", "version", name="uq_artifacts_version"),
        UniqueConstraint("head_id", "version", name="uq_artifacts_head_version"),
        CheckConstraint("(work_item_id IS NULL) <> (head_id IS NULL)", name="work_item_or_head"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    work_item_id: Mapped[str | None] = mapped_column(
        ForeignKey("work_items.id", ondelete="CASCADE"), index=True, nullable=True
    )
    #: the person's output this revision belongs to (ADR 0295 §2); null for a work item's
    head_id: Mapped[str | None] = mapped_column(
        ForeignKey("artifact_heads.id", ondelete="CASCADE"), index=True, nullable=True
    )
    name: Mapped[str] = mapped_column(String(128))
    version: Mapped[int] = mapped_column(Integer)
    #: a key of `tranibor_contracts.ARTIFACT_TYPES`
    type: Mapped[str] = mapped_column(String(16))
    kind: Mapped[str] = mapped_column(String(16))
    media_type: Mapped[str] = mapped_column(String(200))
    digest: Mapped[str] = mapped_column(String(80))
    size: Mapped[int] = mapped_column(Integer)
    content: Mapped[Any | None] = mapped_column(Json, nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    storage_url: Mapped[str | None] = mapped_column(String(700), nullable=True)
    #: who produced it: the run, its stage and attempt, the registry agent and its version
    run_id: Mapped[str] = mapped_column(String(128))
    stage: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_slug: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: How the console shows it (ADR 0129), snapshotted when recorded; outside the digest.
    display: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: What a person's revision was made from (ADR 0295 §10, `services.artifact_provenance`): the references
    #: of what its discussion had read when it was written, never their content; snapshotted when recorded,
    #: outside the digest. Null for a work item's revision, and for one written outside a discussion.
    provenance: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: Whether the discussion had made a restricted read (ADR 0114) when this revision was written. Always
    #: false for a work item's revision: its restriction is its work item's mark. A copy of one (S95-11)
    #: keeps that mark as it was when it was copied.
    restricted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: The version of the work item's output this revision copies (S95-11, ADR 0295 §14), the work item being
    #: its head's `source_work_item_id`; null for any other revision. Never told to a reader.
    source_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: What the revision showed when it was opened before delivery (ADR 0309 §6, S97-04): the render
    #: check's document (`tranibor_contracts.RenderCheck`), `running` while its sandbox works, then written
    #: once by the check's pod or by the platform when the pod said nothing (`services.render_checks`).
    #: Outside the digest, like `display` and `provenance`. Null for a revision nothing checks.
    checks: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: What made the revision when a make wrote it (ADR 0309 §5, S97-08): the script, the request, the inputs
    #: by name and digest and the job image (`tranibor_core.make.Recipe`), written once when it is delivered,
    #: outside the digest. Read by the platform alone, never told to a reader. Null for any other revision.
    recipe: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
