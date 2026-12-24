# SPDX-License-Identifier: Apache-2.0
"""Backends, executors, keys, audit, webhooks."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto, PageMeta


class ConformanceReport(Dto):
    last_run_at: datetime | None = None
    passed: int | None = None
    total: int | None = None
    report_url: str | None = None
    failures: list[str] = Field(default_factory=list)


class AgentBackendInfo(Dto):
    name: str
    enabled: bool
    version: str | None = None
    capabilities: list[str] = Field(default_factory=list)
    conformance: ConformanceReport = Field(default_factory=ConformanceReport)
    disabled_reason: str | None = None


class AgentBackendUpdate(Dto):
    name: str
    enabled: bool
    disabled_reason: str | None = None


class ExecutorInfo(Dto):
    kind: Literal["tekton", "k8s_job", "local_docker", "aca", "agent_sandbox"]
    enabled: bool = True
    cluster: str | None = None
    namespace_pattern: str | None = None
    runner_image: str | None = None
    default_timeout_minutes: int = 120


class GatewayKeyInfo(Dto):
    key_id: str
    run_id: str | None = None
    project_slug: str | None = None
    budget_usd: float | None = None
    spend_usd: float = 0.0
    expires_at: datetime | None = None
    revoked: bool = False
    created_at: datetime


class GatewayKeyPage(Dto):
    """One page of gateway keys, newest first (ADR 0206)."""

    items: list[GatewayKeyInfo]
    meta: PageMeta


class AuditEntry(Dto):
    id: str
    actor_id: str | None = None
    actor_kind: str
    action: str
    target_type: str | None = None
    target_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    ts: datetime
    #: The organisation's slug (None for a platform entry), and the actor's e-mail and name when the actor
    #: is a user the session can see.
    org: str | None = None
    actor_email: str | None = None
    actor_name: str | None = None
    #: A personal gesture of somebody else: the actor is not told (ADR 0359).
    actor_withheld: bool = False


class AuditEntryIntegrity(Dto):
    """The local check of one entry (ADR 0276): not the chain's verdict, which `audit verify` gives."""

    seq: int
    prev_hash: str
    hash: str
    content_matches: bool
    links_to_previous: bool


class AuditEntryDetail(AuditEntry):
    """One entry with its integrity; null outside the hash chain (SQLite, or the trigger was off)."""

    integrity: AuditEntryIntegrity | None = None


class AuditPage(Dto):
    items: list[AuditEntry]
    meta: PageMeta
    #: A search (`q`) sent without `since` reads only what came after this instant (ADR 0357).
    search_since: datetime | None = None


class WebhookAck(Dto):
    accepted: bool
    duplicate: bool = False
    events: int = 0


class PlatformIdentityRow(Dto):
    key: str
    label: str
    #: Display value; a secret shows only `set` or `missing`.
    value: str
    #: `settings`: set by the deployment; `derived`: computed from other settings; `default`: built in.
    source: Literal["settings", "derived", "default"]


class PlatformIdentity(Dto):
    items: list[PlatformIdentityRow]


class RelinkWindow(Dto):
    """The re-link window of a change of identity provider (ADR 0164)."""

    #: `open` until `until`; `closed` once `until` passed; `none` when the deployment sets no window.
    state: Literal["open", "closed", "none"]
    until: datetime | None = None
    #: The plan's issuer is the configured one: the window applies to the sign-ins it describes.
    applies: bool


class RelinkCounts(Dto):
    pending: int
    ambiguous: int
    current: int
    unbound: int
    not_concerned: int


class RelinkAccount(Dto):
    user_id: str
    email: str
    display_name: str
    #: The issuer of the account's subject, null when it was bound before issuers were recorded.
    issuer: str | None = None
    last_login_at: datetime | None = None
    #: For an ambiguous account: the other accounts' addresses that are the same, letter case aside.
    same_address_as: list[str] = Field(default_factory=list)


class RelinkPlan(Dto):
    """What a re-link window for `issuer` does to each account: a dry run, nothing is changed."""

    issuer: str
    configured_issuer: str
    window: RelinkWindow
    counts: RelinkCounts
    pending: list[RelinkAccount]
    ambiguous: list[RelinkAccount]
    generated_at: datetime


class RunContainer(Dto):
    """One container of a run's pod (ADR 0340): what it reserves and the most it may use."""

    name: str
    role: Literal["main", "sidecar", "init"] = "main"
    requests: dict[str, str] = Field(default_factory=dict)
    limits: dict[str, str] = Field(default_factory=dict)


class RunVolume(Dto):
    """A run's workspace volume (claimed per run) or a scratch space (dies with the pod)."""

    name: str
    kind: Literal["workspace", "scratch"] = "workspace"
    size: str | None = None
    storage_class: str | None = None


class RunPod(Dto):
    """A run's pod as its executor makes it, and what one pod reserves and may burst to in all."""

    containers: list[RunContainer] = Field(default_factory=list)
    volumes: list[RunVolume] = Field(default_factory=list)
    runtime_class: str | None = None
    requests: dict[str, str] = Field(default_factory=dict)
    limits: dict[str, str] = Field(default_factory=dict)


class RunWarmPool(Dto):
    name: str
    desired: int = 0
    ready: int = 0


class NamespaceQuota(Dto):
    """A ResourceQuota of the runs' namespace: what it allows and what is taken now (ADR 0340, round 2)."""

    name: str
    hard: dict[str, str] = Field(default_factory=dict)
    used: dict[str, str] = Field(default_factory=dict)


class RunnerUsage(Dto):
    """What the runs' pods use now, per the cluster's metrics API."""

    pods: int = 0
    cpu: str | None = None
    memory: str | None = None


class ExecutorCapacity(Dto):
    """What the deployment's runs may hold, as its executor last reported it (ADR 0340)."""

    executor: str
    namespace: str | None = None
    max_active: int = 0
    max_active_jobs: int = 0
    max_active_per_project: int = 0
    agent_isolation: str | None = None
    shape: RunPod | None = None
    warm_pool: RunWarmPool | None = None
    quotas: list[NamespaceQuota] = Field(default_factory=list)
    usage: RunnerUsage | None = None
    reported_at: datetime | None = None
    reported_by: str | None = None
    gaps: list[str] = Field(default_factory=list)


class ProjectOccupancy(Dto):
    """One project's runs now: holding a slot (agents, `job` steps) and waiting for one."""

    org: str
    project: str
    agents_running: int = 0
    jobs_running: int = 0
    queued: int = 0
    #: Of `queued`, the runs held back by their organisation's limit of agents at work (ADR 0379).
    queued_by_organisation_limit: int = 0
    #: When its longest-waiting run was queued: the wait the console shows.
    oldest_queued_at: datetime | None = None


class PlatformCapacity(Dto):
    """The runs' capacity and its occupation (ADR 0340). `scope` says what the caller sees: `platform`, the
    whole instance with the executors' settings; `organisations`, the occupation of the projects of the
    organisations the caller administers, and nothing of the settings."""

    scope: Literal["platform", "organisations"]
    read_at: datetime
    agents_running: int = 0
    jobs_running: int = 0
    queued: int = 0
    #: Of `queued`, the runs held back by their organisation's limit of agents at work (ADR 0379).
    queued_by_organisation_limit: int = 0
    oldest_queued_at: datetime | None = None
    projects: list[ProjectOccupancy] = Field(default_factory=list)
    executors: list[ExecutorCapacity] = Field(default_factory=list)
    #: How often an executor reports: a report older than twice this is stale.
    report_every_s: int
    #: The deployment's capacity dashboard (`monitoring.capacityDashboardUrl`), for the platform's
    #: administrator.
    dashboard_url: str | None = None
