# SPDX-License-Identifier: Apache-2.0
"""Memory, A/B, costs, DORA, cross review."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto, PageMeta, absent


class MemoryDto(Dto):
    id: str
    kind: str
    subject: str
    content: str
    score: float | None = None
    status: str = "active"
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    proposed_by: str | None = None


class MemoryPage(Dto):
    """One page of a memory's review queue, oldest first (ADR 0206)."""

    items: list[MemoryDto]
    meta: PageMeta


class MemoryDecision(Dto):
    id: str
    action: Literal["accept", "reject"]
    reason: str | None = None


class MemoryReimport(Dto):
    sources: list[str] = Field(default_factory=list)


class CrossBackendArm(Dto):
    """The reviews done by the same backend as the implementer, or by another."""

    reviews: int = 0
    caught: int = 0
    catch_rate: float | None = None
    backends: list[str] = Field(default_factory=list)


class CrossBackendReport(Dto):
    """Does multi-backend catch what a single backend lets through? (S13-03)"""

    since: datetime
    cross_backend_required: bool = False
    same_backend: CrossBackendArm = Field(default_factory=CrossBackendArm)
    other_backend: CrossBackendArm = Field(default_factory=CrossBackendArm)
    verdict: str = "not enough data"
    detail: str = ""


class MemoryAbGroup(Dto):
    """One of the two arms of the A/B: the projects with, or without, a context pack."""

    projects: list[str] = Field(default_factory=list)
    tickets: int = 0
    #: The share of the work items accepted without a rework loop (ADR 0181 C1).
    first_pass_acceptance_rate: float | None = None
    cost_per_ticket_usd: float | None = None


class MemoryAbReport(Dto):
    """Proof before dependency: does memory pay off? (docs/plan/04, decision 4)"""

    org: str
    weeks: int = 4
    since: datetime | None = None
    with_memory: MemoryAbGroup = Field(default_factory=MemoryAbGroup)
    without_memory: MemoryAbGroup = Field(default_factory=MemoryAbGroup)
    verdict: str
    detail: str = ""
    #: Projects with memory on whose runs received no memory over the window (#2776): counted in neither
    #: group, since their work was done without memory whatever their policy says.
    starved_projects: list[str] = Field(default_factory=list)


class ProjectMemorySummary(Dto):
    """What a project's agents learnt and whether its memory works (#2776)."""

    project: str
    name: str | None = None
    #: The project's policy turns memory on.
    enabled: bool = False
    #: The caller may change this memory (its proposals, its policy): only they get the provider's raw error.
    can_manage: bool = False
    #: `ok`: its loop's last cycle did not fail, nor its runs' last read; `failing`: one did (no search is
    #: made to tell; #3544 for the reads); `off`: memory is off for this project. `health_detail` is the raw
    #: error, for who can manage the memory, else empty.
    health: Literal["ok", "failing", "off"] = "off"
    health_detail: str = ""
    #: Proposals waiting for review in the project's shared memory, counted up to 100; `None` when the
    #: queue could not be read.
    pending: int | None = None
    pending_more: bool = False
    #: Runs created over the window, and those whose context pack carried at least one memory.
    runs: int = 0
    runs_fed: int = 0
    last_fed_at: datetime | None = None
    #: The project's memory loop: its last cycle failed (no success since), when it last pushed facts,
    #: when it last failed and with what (`ingestion_error` empty for who cannot manage the memory).
    ingestion_failing: bool = False
    last_ingested_at: datetime | None = None
    ingestion_failed_at: datetime | None = None
    ingestion_error: str = ""


class MemoryOverview(Dto):
    """The project memories of an organisation, as `/memories` shows them (#2776)."""

    org: str
    weeks: int = 4
    projects: list[ProjectMemorySummary] = Field(default_factory=list)


class CostRow(Dto):
    key: str
    cost_usd: float = 0.0
    cost_eur: float = 0.0
    #: The line in the report's `currency` (ADR 0214): the ledger's EUR or USD column, or USD times the
    #: organisation's declared rate.
    cost_display: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0
    tokens_cache_write: int = 0
    #: The part of `tokens_cache_write` written with the 1-hour TTL (S4-12, ADR 0200).
    tokens_cache_write_1h: int = 0
    runs: int = 0
    #: The part of `cost_usd` that a demonstration history import wrote (ADR 0216): never measured.
    imported_usd: float = 0.0
    #: The slug of the project the row's discussion lines are about, when they are all about one (ADR 0348
    #: §11): filled in a project's report (a space's, read by its owner); left out of the answer otherwise.
    subject_project: str | None = Field(default=None, exclude_if=absent)


class CostDiscussionsAbout(Dto):
    """What the discussions about a project cost, paid by their people's spaces (ADR 0348 §11)."""

    spent_usd: float = Field(default=0.0, ge=0)
    count: int = Field(default=0, ge=0)


class CostTotal(Dto):
    cost_usd: float = 0.0
    cost_eur: float = 0.0
    #: The total in the report's `currency` (ADR 0214).
    cost_display: float = 0.0
    #: Always USD: budgets are set, enforced and alerted in USD (ADR 0214).
    budget_usd: float | None = None
    #: Whether a person set that budget (#2400): the organisation's ceiling caps the daily spend per
    #: project, or a project's active policy is a version a person published after the one its template or
    #: preset wrote. `False`: every budget is a template's or preset's default. `None`: no budget.
    budget_set: bool | None = None
    #: The report's tokens, its rows' summed (ADR 0141 §1); `tokens_cached` is part of `tokens_in`.
    tokens_in: int = 0
    tokens_out: int = 0
    tokens_cached: int = 0
    tokens_cache_write: int = 0
    #: The part of `tokens_cache_write` written with the 1-hour TTL (S4-12, ADR 0200).
    tokens_cache_write_1h: int = 0
    #: The part of `cost_usd` that a demonstration history import wrote (ADR 0216): never measured.
    imported_usd: float = 0.0


class CostFx(Dto):
    """How a report's `cost_display` was obtained (ADR 0214)."""

    #: True when it is USD converted at the organisation's declared rate; False for the ledger's own column.
    declared: bool = False
    #: The declared units of `currency` per 1 USD.
    rate: float | None = None
    #: The UTC date the organisation set that rate.
    set_on: date | None = None


class CostReport(Dto):
    group_by: str
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    fx: CostFx = Field(default_factory=CostFx)
    rows: list[CostRow] = Field(default_factory=list)
    #: In a project's report only (ADR 0348 §11): what the discussions about it cost, an amount and a count;
    #: left out of every other report.
    discussions_about: CostDiscussionsAbout | None = Field(default=None, exclude_if=absent)
    total: CostTotal = Field(default_factory=CostTotal)


class BudgetAlertDto(Dto):
    """A budget that crossed a threshold (S29-04): what waits in the inbox until someone has seen it."""

    id: str
    scope: str
    subject: str
    period: str
    period_key: str
    #: The share of the budget crossed, in percent: 80, 100.
    threshold: int
    spent_usd: float
    budget_usd: float
    status: str
    created_at: datetime | None = None
    acknowledged_by: str | None = None
    acknowledged_at: datetime | None = None
    #: Whether the person reading may acknowledge it (project owner or above, S29-04c): the console
    #: offers the gesture only to them. The acknowledge endpoint checks again.
    can_acknowledge: bool = False


class DoraMetric(Dto):
    """One of the four DORA measures, with its tier (`elite`...`low`) and its sample."""

    value: float | None = None
    unit: str
    level: str = "unknown"
    sample: int = 0


class DoraReport(Dto):
    """The four DORA measures, computed on the deployments actually recorded."""

    env: str = "prod"
    since: datetime
    until: datetime
    deployments: int = 0
    deployment_frequency: DoraMetric
    lead_time: DoraMetric
    change_failure_rate: DoraMetric
    time_to_restore: DoraMetric


class BudgetAlertPage(Dto):
    """One page of budget alerts, newest first (ADR 0206)."""

    items: list[BudgetAlertDto]
    meta: PageMeta


class DemoHistoryCounts(Dto):
    """What a demonstration history import wrote, or found already written (ADR 0216)."""

    work_items: int = 0
    runs: int = 0
    decisions: int = 0
    findings: int = 0
    #: Requests that still wait for a person: the inbox lists them.
    pending: int = 0
    #: Governed actions the work items' transitions proposed, pending or done (ADR 0216, point 14).
    actions: int = 0


class DemoHistoryImport(Dto):
    created: DemoHistoryCounts
    unchanged: DemoHistoryCounts
    #: The cost the created runs carry, in USD: declared by the document, never measured.
    cost_usd: float = 0.0


class DemoHistoryRemoval(Dto):
    """What removing a project's imported demonstration history deleted (ADR 0216): marked rows only."""

    work_items: int = 0
    runs: int = 0
    #: Human requests of the imported work items, decided or still waiting.
    requests: int = 0
    findings: int = 0
    cost_lines: int = 0
    #: The declared cost of the removed cost lines, in USD.
    cost_usd: float = 0.0
    #: Governed actions an import proposed, with their effects' log (ADR 0216, point 14).
    actions: int = 0


# ───────────────────────── a project's health, week by week (ADR 0347) ─────────────────────────


class HealthOrigins(Dto):
    """Where the work items born in a week came from (ADR 0347 §2): an agent's finding filed alone, a digest
    of held findings (ADR 0343), a person (the console, the MCP door, a tracker issue), an automation (a
    schedule, a trigger, a standing rule, an application), another work item (a child), or a door that names
    nothing."""

    finding: int = 0
    digest: int = 0
    person: int = 0
    automation: int = 0
    derived: int = 0
    other: int = 0


class HealthEnded(Dto):
    """How the work items that ended in a week ended (ADR 0347 §3): delivered (a terminal state of outcome
    `success`, the workflow's abandon state excepted), declined (outcome `declined`), or cancelled (outcome
    `cancelled`, the abandon state, or stopped outside a terminal state)."""

    delivered: int = 0
    declined: int = 0
    cancelled: int = 0


class HealthDecisions(Dto):
    """What people answered in a week (ADR 0347 §4): the requests a person decided, by kind, and how many
    people carried them. A request the platform closed (superseded, ended with its work item) is not one."""

    total: int = 0
    by_kind: dict[str, int] = Field(default_factory=dict)
    per_delivered: float | None = None
    people: int = 0
    #: The share of the decisions the person who answered the most took; `None` without a decision.
    top_person_share: float | None = None


class HealthLeadTime(Dto):
    """From a work item's creation to its first entry into a delivering state, for the ones delivered."""

    median_hours: float | None = None
    p90_hours: float | None = None
    sample: int = 0


class ProjectHealthWeek(Dto):
    """One ISO week of a project (UTC, Monday to Monday), or the whole window (`week: all`)."""

    week: str
    start: date
    #: The first day after the week (exclusive).
    end: date
    #: False for the week in progress, and for the whole window that holds it.
    complete: bool = True
    born: HealthOrigins = Field(default_factory=HealthOrigins)
    born_total: int = 0
    ended: HealthEnded = Field(default_factory=HealthEnded)
    #: Work items born before the week's end and not ended by then: the backlog the week closed on.
    open_at_end: int = 0
    #: What the project's work items spent in the week (lines with a work item; imported lines left out).
    spend_usd: float = 0.0
    spend_by_origin_usd: dict[str, float] = Field(default_factory=dict)
    runs: int = 0
    cost_per_delivered_usd: float | None = None
    runs_per_delivered: float | None = None
    human_decisions: HealthDecisions = Field(default_factory=HealthDecisions)
    #: Steps the platform took by a `when` out of a state a person also leaves by (ADR 0106, ADR 0331): the
    #: decisions it took in a person's place.
    platform_decisions: int = 0
    lead_time: HealthLeadTime = Field(default_factory=HealthLeadTime)
    #: Guarantees judged failed (not pending) and runs that were a step's second attempt or later.
    gate_failures: int = 0
    retries: int = 0
    gate_failures_per_delivered: float | None = None
    retries_per_delivered: float | None = None


class HealthDrift(Dto):
    """One measure of the last complete week set against the complete weeks before it (ADR 0347 §6)."""

    metric: Literal["not_delivered_share", "cost_per_delivered_usd", "human_decisions_per_delivered"]
    week: str
    current: float
    baseline: float
    #: `current / baseline - 1`; `None` when the baseline is zero.
    change: float | None = None
    #: The measure rose by more than `ProjectHealth.drift_threshold`.
    drifting: bool = False


class ProjectHealth(Dto):
    """A project's health over its last weeks, computed from the platform's own records (ADR 0347)."""

    project: str
    read_at: datetime
    weeks: list[ProjectHealthWeek] = Field(default_factory=list)
    overall: ProjectHealthWeek
    #: Work items of the window the caller may not read (ADR 0114): counted in nothing above.
    withheld: int = 0
    drift_threshold: float = 0.25
    drift: list[HealthDrift] = Field(default_factory=list)
