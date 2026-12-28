# SPDX-License-Identifier: Apache-2.0
"""A project's workflow, policy and models."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import ConfigDict, Field

from .base import Dto, PageMeta, absent


class WorkflowDefDto(Dto):
    id: str | None = None
    name: str
    version: int
    source: str
    #: For `source: catalogue`, the entry it was adopted from (ADR 0111).
    origin: str | None = None
    yaml: str
    json_doc: dict[str, Any] | None = Field(default=None, alias="json")
    checksum: str
    is_active: bool = True
    is_default: bool = False
    created_by: str | None = None
    created_at: datetime | None = None

    model_config = ConfigDict(extra="forbid", from_attributes=True, populate_by_name=True)


class WorkflowCatalogueRequirementDto(Dto):
    capability: str
    reasons: list[str]


class WorkflowCatalogueAgentDto(Dto):
    actor: str
    slug: str
    version: int | None = None
    resolution: Literal["org", "plugin", "remote", "catalogue", "unresolved"]
    plugin: str | None = None
    display_name: str | None = None


class WorkflowCatalogueEntryDto(Dto):
    """A workflow the organisation can adopt (ADR 0111)."""

    source: str
    name: str
    version: int
    title: str
    summary: str
    tags: list[str]
    requires: list[WorkflowCatalogueRequirementDto]
    #: It requires a workspace its steps read and write (an `scm` today, ADR 0181 C1).
    needs_workspace: bool = False
    groups: list[str]
    agents: list[WorkflowCatalogueAgentDto]
    #: In the answer to a share only; the list leaves it out (S55-04b).
    yaml: str | None = None
    shared_by: str | None = None
    shared_from: str | None = None
    shared_at: datetime | None = None


class WorkflowAdopt(Dto):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    source: str
    name: str
    version: int | None = None
    as_: str | None = Field(default=None, alias="as", pattern=r"^[a-z][a-z0-9-]{0,62}$")
    make_default: bool = False


class WorkflowShare(Dto):
    model_config = ConfigDict(extra="forbid")

    project: str
    name: str
    version: int | None = None


class WorkflowPut(Dto):
    yaml: str
    source: Literal["repo", "platform", "template"] = "platform"
    activate: bool = True
    #: The active version the editor read: if another was published since, 409.
    base_version: int | None = None
    #: Create, not republish: a workflow of that name, active or not, answers 409 (#336).
    create_only: bool = False


class WorkflowSummaryDto(Dto):
    name: str
    version: int
    description: str | None = None
    is_default: bool = False
    open_items: int = 0
    created_by: str | None = None
    updated_at: datetime | None = None
    #: The caller may share it to the organisation's catalogue (ADR 0111 §4): the server decides.
    can_share: bool = False


class WorkflowSummaryPage(Dto):
    """One page of a project's workflows, by name (ADR 0206)."""

    items: list[WorkflowSummaryDto]
    meta: PageMeta


class WorkflowCatalogueEntryPage(Dto):
    """One page of the workflows an organisation can adopt, in the order of the sources (ADR 0206)."""

    items: list[WorkflowCatalogueEntryDto]
    meta: PageMeta


class WorkflowDefPage(Dto):
    """One page of a workflow's versions, newest first (ADR 0206)."""

    items: list[WorkflowDefDto]
    meta: PageMeta


class RoutingCondition(Dto):
    labels_any: list[str] = Field(default_factory=list)
    labels_all: list[str] = Field(default_factory=list)
    item_type: str | None = None


class RoutingRule(Dto):
    when: RoutingCondition
    workflow: str


#: How a work item that names no workflow finds one (ADR 0116): the rules alone, the rules then a
#: small model when none matched, or the model alone. The default is always the last resort.
RoutingStrategy = Literal["labels", "rules_then_llm", "llm"]


class WorkflowRoutingDto(Dto):
    default: str
    rules: list[RoutingRule] = Field(default_factory=list)
    #: Absent from a PUT: unchanged (a client written before ADR 0116 does not reset it).
    strategy: RoutingStrategy | None = None
    #: What the model reads about each workflow, beside its description: workflow name → hint.
    #: Absent from a PUT: unchanged.
    hints: dict[str, Annotated[str, Field(max_length=500)]] | None = None
    #: Below it, a decision model's choice is not taken and the default takes the item (ADR 0121).
    #: Absent from a PUT: unchanged; `null`: every answer is taken.
    min_confidence: float | None = Field(default=None, ge=0, le=1)


class RoutingPreviewRequest(Dto):
    """A work item as it would arrive, to see where it would be born; nothing is created."""

    title: str = Field(min_length=1, max_length=500)
    body: str | None = Field(default=None, max_length=20000)
    labels: list[str] = Field(default_factory=list)
    item_type: str | None = None


class RoutingPreviewDto(Dto):
    workflow: str | None
    by: Literal["explicit", "rule", "llm", "default"]
    reason: str | None = None
    model: str | None = None
    #: The decision model's probability for its choice; `None` from a chat model or without a model.
    confidence: float | None = None


class WorkflowValidateRequest(Dto):
    yaml: str | None = None
    json_doc: dict[str, Any] | None = Field(default=None, alias="json")

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class WorkflowIssue(Dto):
    code: str
    message: str
    path: str | None = None
    line: int | None = None
    column: int | None = None


class WorkflowValidation(Dto):
    valid: bool
    errors: list[WorkflowIssue] = Field(default_factory=list)
    warnings: list[WorkflowIssue] = Field(default_factory=list)
    graph: dict[str, Any] | None = None
    #: The "process" view: each transition said in plain words (ADR 0031).
    process: list[dict[str, Any]] = Field(default_factory=list)
    #: The workflow as JSON, as the engine read it: the map's panels show the draft's actors and
    #: transitions from it, not the published version's (ADR 0112).
    document: dict[str, Any] | None = None


class WorkflowEditRequest(Dto):
    yaml: str
    #: Validated by `tranibor_core.dsl.edition.OPERATIONS`: a refusal says which one and why.
    operations: list[dict[str, Any]] = Field(min_length=1)


class WorkflowEditResult(WorkflowValidation):
    yaml: str
    diff: str
    inverse: list[dict[str, Any]] = Field(default_factory=list)
    notices: list[str] = Field(default_factory=list)


class WorkflowTemplateDto(Dto):
    name: str
    version: int
    display: str
    description: str = ""
    yaml: str


class PolicyDto(Dto):
    id: str | None = None
    name: str
    version: int
    yaml: str
    json_doc: dict[str, Any] | None = Field(default=None, alias="json")
    is_active: bool = True
    #: What the organisation's ceiling brings down in this policy (S27-05): the policy that runs is
    #: the clamped one. Empty when it is within the ceiling.
    clamps: list[str] = Field(default_factory=list)
    #: What the policy writes that decides nothing (a rule a `deny` of the same level covers): said, never
    #: refused (ADR 0257). Set on a write, empty when read back.
    warnings: list[str] = Field(default_factory=list)

    model_config = ConfigDict(extra="forbid", from_attributes=True, populate_by_name=True)


class PolicyCeilingDto(Dto):
    """An organisation's policy ceiling (S27-05): the caps every project policy stays under."""

    ceiling: dict[str, Any] | None = None
    updated_by: str | None = None
    updated_at: str | None = None


class PolicyCeilingPut(Dto):
    #: `budgets`, `attempts`, `scope`, `findings` caps; `null` removes the ceiling.
    ceiling: dict[str, Any] | None = None


class PolicyPut(Dto):
    yaml: str
    activate: bool = True


class GatewayModelDto(Dto):
    model_name: str
    litellm_model: str
    #: The provider's model behind the deployment, when the gateway's operator names it (OR-1204-03):
    #: `/platform/models` validates the domain's `GatewayModel`, which carries it.
    provider_model: str = ""
    provider: str = ""
    provider_name: str | None = None
    input_cost_per_1k: float | None = None
    output_cost_per_1k: float | None = None
    input_audio_cost_per_1k: float | None = None
    output_audio_cost_per_1k: float | None = None
    cached_input_cost_per_1k: float | None = None
    max_input_tokens: int | None = None
    supports_tool_calling: bool = True
    supports_vision: bool = False
    supports_reasoning: bool | None = None
    mode: str = "chat"
    internal_price: bool = False
    source: Literal["gateway", "manual"] = "gateway"
    owned_by: str = ""


class ProjectModelProfile(Dto):
    litellm_model: str
    params: dict[str, Any] = Field(default_factory=dict)
    #: Strictly positive, as the project configuration's `ModelProfile` it is copied into requires: a
    #: zero or a negative factor passed this schema and failed there, as a 500.
    max_turns_factor: float = Field(default=1.0, gt=0)


class ProjectModels(Dto):
    profiles: dict[str, ProjectModelProfile] = Field(default_factory=dict)
    allow_unvalidated: bool = False
    inherited: dict[str, str] = Field(default_factory=dict)


class ModelMatrixEntry(Dto):
    backend: str
    model: str
    validated: bool
    success_rate: float | None = None
    median_cost_usd: float | None = None
    median_duration_s: float | None = None
    with_memory: bool | None = None
    report_url: str | None = None
    # S37-09 (ADR 0055): the cell's context reduction, and its tokens from the gateway's ledger.
    context: Literal["none", "rtk", "headroom", "rtk+headroom"] | None = None
    metered: int | None = None
    median_tokens_in: float | None = None
    median_tokens_cached: float | None = None
    median_tokens_cache_write: float | None = None
    median_tokens_out: float | None = None
    median_turns: float | None = None


class ModelMatrix(Dto):
    generated_at: datetime | None = None
    entries: list[ModelMatrixEntry] = Field(default_factory=list)


# ───────────── the organisation's model catalogue (S39-07b, ADR 0060) ─────────────

Usage = Literal["agent", "embed", "distill", "eval", "route", "decide", "ocr", "rerank"]


def _agent_usage() -> list[Usage]:
    return ["agent"]


class PriceOverride(Dto):
    input_per_1k: float = Field(ge=0)
    output_per_1k: float = Field(ge=0)


class CacheMultipliers(Dto):
    """What a cached input token costs as a multiple of the input price; null keeps the default
    (S4-12, ADR 0200)."""

    read: float | None = Field(default=None, ge=0)
    write_5m: float | None = Field(default=None, ge=0)
    write_1h: float | None = Field(default=None, ge=0)


class EffectiveCacheMultipliers(Dto):
    read: float = Field(ge=0)
    write_5m: float = Field(ge=0)
    write_1h: float = Field(ge=0)
    source: Literal["override", "gateway", "family_default"]


class ModelDataHandling(Dto):
    """What happens to the data a model receives; every field is null when unknown (ADR 0350)."""

    retention_days: int | None = Field(default=None, ge=0)
    training_use: bool | None = None
    hosting: Literal["on_premise", "vendor", "aggregator"] | None = None
    region: str | None = None
    assurance: Literal["contract", "declared"] | None = None
    terms_ref: str | None = Field(default=None, max_length=500)


class ModelGatewayFacts(Dto):
    provider: str = ""
    upstream_model: str = ""
    #: The provider's model behind `upstream_model` when the gateway names it (`model_info.provider_model`);
    #: empty when it does not, and `upstream_model` may then be an alias at another gateway.
    provider_model: str = ""
    input_cost_per_1k: float | None = None
    output_cost_per_1k: float | None = None
    input_audio_cost_per_1k: float | None = None
    output_audio_cost_per_1k: float | None = None
    cached_input_cost_per_1k: float | None = None
    max_input_tokens: int | None = None
    supports_tool_calling: bool = True
    supports_vision: bool = False
    #: Whether the model reasons before it answers; `None` when the gateway never said.
    supports_reasoning: bool | None = None
    mode: str = "chat"
    vendor: str | None = None
    description: str | None = None
    input_modalities: list[str] = Field(default_factory=list)
    output_modalities: list[str] = Field(default_factory=list)
    max_output_tokens: int | None = Field(default=None, ge=1)
    free: bool = False
    expires_at: datetime | None = None
    data_handling: ModelDataHandling | None = None


class ModelCatalogueEntry(Dto):
    id: str
    model_name: str
    display_name: str
    source: Literal["gateway", "manual"]
    enabled: bool
    #: The declared provider that serves the model (ADR 0258 §5); null: no provider chosen yet.
    provider_name: str | None = None
    allowed_roles: list[str] = Field(default_factory=list)
    usages: list[Usage] = Field(default_factory=list)
    price_override: PriceOverride | None = None
    cache_multipliers: CacheMultipliers | None = None
    effective_cache_multipliers: EffectiveCacheMultipliers | None = None
    #: The most a voice session of this model may spend per minute it lasts (S41-15).
    max_usd_per_minute: float | None = None
    gateway: ModelGatewayFacts | None = None
    #: The administrator's tags, which a data policy may name.
    tags: list[str] = Field(default_factory=list)
    #: What the administrator attests, field by field; a field left null keeps what the provider says.
    data_handling_override: ModelDataHandling | None = None
    #: The effective facts: the override over what the provider says.
    data_handling: ModelDataHandling | None = None
    #: Who stands behind `data_handling`; null when nothing is known.
    data_handling_set_by: Literal["provider", "administrator"] | None = None
    #: The classes the organisation's policy admits this model for (informative whatever the policy's mode).
    allowed_classes: list[Literal["public", "internal", "secret"]] = Field(default_factory=list)
    #: The slugs of the projects the model is granted to while not enabled (ADR 0384), sorted.
    granted_projects: list[str] = Field(default_factory=list)
    last_seen_at: datetime | None = None
    missing_since: datetime | None = None
    notes: str = ""
    updated_by: str | None = None
    updated_at: datetime | None = None


class ModelCatalogueEntryCreate(Dto):
    model_name: str = Field(min_length=1, max_length=200)
    display_name: str | None = Field(default=None, max_length=200)
    enabled: bool = True
    provider_name: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,39}$")
    allowed_roles: list[str] = Field(default_factory=list)
    usages: list[Usage] = Field(default_factory=_agent_usage)
    price_override: PriceOverride | None = None
    cache_multipliers: CacheMultipliers | None = None
    max_usd_per_minute: float | None = Field(default=None, gt=0)
    notes: str = ""


class ModelCataloguePatch(Dto):
    display_name: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None
    allowed_roles: list[str] | None = None
    usages: list[Usage] | None = None
    #: `null` is "no change"; to remove an override send `clear_price_override: true`.
    price_override: PriceOverride | None = None
    clear_price_override: bool = False
    #: Replaces the three multipliers; `clear_cache_multipliers: true` goes back to the defaults.
    cache_multipliers: CacheMultipliers | None = None
    clear_cache_multipliers: bool = False
    #: The same: `null` is "no change", `clear_max_usd_per_minute: true` removes it.
    max_usd_per_minute: float | None = Field(default=None, gt=0)
    clear_max_usd_per_minute: bool = False
    #: A declared provider visible to the organisation; `null` is "no change", `clear_provider_name` clears.
    provider_name: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,39}$")
    clear_provider_name: bool = False
    notes: str | None = None
    #: `null` is "no change"; a list replaces the tags. Checked by the service, which names the label.
    tags: list[str] | None = None
    #: `null` is "no change"; an object replaces the override, a key set to null is a fact not attested.
    #: Checked by the service, which names the key. `clear_data_handling_override: true` removes it.
    data_handling_override: dict[str, Any] | None = None
    clear_data_handling_override: bool = False
    #: `null` is "no change"; a list of project slugs replaces the grants (ADR 0384), through
    #: `services.model_grants.replace`. Refused (422) until S106-41 serves it.
    granted_projects: list[str] | None = None


class ModelTiers(Dto):
    cheap: str | None = None
    standard: str | None = None
    strong: str | None = None
    aux: str | None = None
    embed: str | None = None
    local: str | None = None


class ModelCatalogueGateway(Dto):
    type: str
    capabilities: list[str] = Field(default_factory=list)
    #: Where it is set: the organisation's own `gateway` connector, or the deployment's environment
    #: (`TRANIBOR_GATEWAY_TYPE`, `TRANIBOR_GATEWAY_URL`), which no screen changes.
    source: Literal["organisation", "deployment"] = "deployment"
    #: The address the platform calls. The deployment's is an operator's internal address: only a
    #: platform administrator reads it; the organisation's own is shown to its members.
    base_url: str | None = None


class ModelCatalogue(Dto):
    mode: Literal["open", "curated"]
    gateway: ModelCatalogueGateway
    tiers: ModelTiers
    entries: list[ModelCatalogueEntry]


class ModelCatalogueSettings(Dto):
    mode: Literal["open", "curated"]
    tiers: ModelTiers = Field(default_factory=ModelTiers)


class DataPolicy(Dto):
    """The organisation's data policy (ADR 0351). The values are checked by the service, which names each
    fault in a sentence, so the fields are loose here."""

    mode: str
    default_class: str
    rules: dict[str, Any]


class DataPolicyReportRow(Dto):
    """One line of the report of what the policy would refuse (S106-15)."""

    subject: str
    subject_kind: Literal["project", "agent", "usage"]
    project: str | None = None
    data_class: str
    raised_by: str | None = None
    model: str | None
    verdict: Literal["allowed", "would_refuse", "refused"]
    message: str


class DataPolicyReport(Dto):
    mode: str
    rows: list[DataPolicyReportRow]
    truncated: bool


class ModelCurationRefusal(Dto):
    kind: Literal["agent", "project_profile"]
    ref: str
    model: str


class ModelCuratePreview(Dto):
    refused: list[ModelCurationRefusal] = Field(default_factory=list)


class ModelSyncRequest(Dto):
    #: Read only this declared provider's models; absent: the deployment's gateway.
    provider: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,39}$")


class ModelSyncResult(Dto):
    added: int
    missing: int
    seen: int
    #: The names a provider's sync did not take over because another source holds them.
    conflicts: list[str] = Field(default_factory=list)


ModelAvailability = Literal["usable", "on_request", "refused_by_data", "unavailable"]
ModelRequestStatus = Literal["pending", "approved", "refused", "withdrawn"]


class ModelRequest(Dto):
    """A member's request for a model in a project (ADR 0384)."""

    id: str
    entry_id: str
    model_name: str
    display_name: str
    project: str
    requested_by: str
    reason: str = Field(max_length=500)
    status: ModelRequestStatus
    data_warning: str | None = None
    created_at: datetime
    decided_by: str | None = None
    decided_at: datetime | None = None
    decision_reason: str | None = None
    decision_scope: Literal["project", "organisation"] | None = None


class ModelRequestCreate(Dto):
    entry_id: str = Field(min_length=1, max_length=36)
    project: str = Field(min_length=1, max_length=100)
    reason: str = Field(min_length=1, max_length=500)


class ModelRequestApprove(Dto):
    scope: Literal["project", "organisation"]


class ModelRequestRefuse(Dto):
    reason: str = Field(min_length=1, max_length=500)


class ModelRequestPage(Dto):
    """One page of requests, the newest first (ADR 0206)."""

    items: list[ModelRequest]
    meta: PageMeta


class UsableModel(Dto):
    model_name: str
    display_name: str
    provider: str = ""
    provider_name: str | None = None
    #: The model the gateway routes this name to, and the provider's model behind it when the gateway's
    #: operator names it: what a person is told the model really is. Null when the gateway did not say.
    upstream_model: str | None = None
    provider_model: str | None = None
    input_cost_per_1k: float | None = None
    output_cost_per_1k: float | None = None
    priced_by: Literal["gateway", "override", "none"] = "none"
    tiers: list[str] = Field(default_factory=list)
    vendor: str | None = None
    description: str | None = None
    input_modalities: list[str] = Field(default_factory=list)
    output_modalities: list[str] = Field(default_factory=list)
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    supports_tool_calling: bool = True
    supports_vision: bool = False
    supports_reasoning: bool | None = None
    free: bool = False
    #: The effective facts (the provider's declaration under the administrator's override), or null.
    data_handling: ModelDataHandling | None = None
    tags: list[str] = Field(default_factory=list)
    #: The data classes the organisation's rules admit the model for, whatever the policy's mode.
    allowed_classes: list[Literal["public", "internal", "secret"]] = Field(default_factory=list)
    cached_input_cost_per_1k: float | None = None
    #: What the model is enabled for; answered with `usage=any`.
    usages: list[str] | None = Field(default=None, exclude_if=absent)
    #: With a `project`: whether the policy's rules admit the model for what it reaches. Null when no context
    #: was asked, or when the organisation's data policy is `off`.
    allowed: bool | None = None
    #: Why not, when `allowed` is false; null when no context was asked, or when the policy is `off`.
    refusal: str | None = None
    #: The state of the model for the context asked (ADR 0384), why it is not usable, whether it can be asked
    #: for, the request already waiting and whether a grant makes it usable. Left out until S106-41.
    availability: ModelAvailability | None = Field(default=None, exclude_if=absent)
    availability_reason: str | None = Field(default=None, exclude_if=absent)
    requestable: bool | None = Field(default=None, exclude_if=absent)
    pending_request_id: str | None = Field(default=None, exclude_if=absent)
    granted: bool | None = Field(default=None, exclude_if=absent)


class GatewayModelPage(Dto):
    """One page of the gateway's models, in the order it lists them (ADR 0206)."""

    items: list[GatewayModelDto]
    meta: PageMeta


class UsableModelPage(Dto):
    """One page of the models an agent may be given, by name (ADR 0206)."""

    items: list[UsableModel]
    meta: PageMeta


class StateActivity(Dto):
    """How many open work items of a workflow sit in one state, and since when the oldest one."""

    state: str
    open_items: int
    #: When the longest-waiting of them entered this state (its last `state_changed` event into it,
    #: else its filing).
    waiting_since: datetime | None = None


class StepActivity(Dto):
    """What one transition's runs did over the period: how many, how they ended, what they cost."""

    transition: str
    runs: int
    succeeded: int
    failed: int
    cost_usd: float
    #: The median wall time of the runs that ended, in minutes.
    median_minutes: float | None = None


class WorkflowActivity(Dto):
    """A workflow's live picture (S47-39): where its open work items wait, and what each step's runs
    did over the last `days` days. All versions of the workflow count."""

    workflow: str
    days: int
    states: list[StateActivity] = Field(default_factory=list)
    steps: list[StepActivity] = Field(default_factory=list)


class ReliabilityBin(Dto):
    """One bin of probability, `[lower, upper)` (the last one closed), over the observed decisions."""

    lower: float
    upper: float
    count: int
    #: The mean probability the decisions of the bin were given; `None` for an empty bin.
    mean_probability: float | None = None
    #: The share of them that were right; `None` for an empty bin.
    accuracy: float | None = None


class ThresholdPoint(Dto):
    """What a threshold keeps of the observed decisions: how many, which share, how many right."""

    threshold: float
    count: int
    coverage: float | None = None
    accuracy: float | None = None


class QuestionCalibration(Dto):
    """One question's calibration, for one source, model and model version (ADR 0121 §7)."""

    question: str
    #: `router`: the project's routing by a decision model (ADR 0123).
    source: Literal["decision_model", "agent", "router"]
    model: str
    model_version: str | None = None
    #: Every recorded decision, and those whose outcome is observed.
    count: int
    observed: int
    #: The share of observed decisions that were right: nobody contradicted them, the work item ended
    #: in success, and it did not come back.
    accuracy: float | None = None
    #: The expected calibration error over the ten bins.
    ece: float | None = None
    bins: list[ReliabilityBin] = Field(default_factory=list)
    thresholds: list[ThresholdPoint] = Field(default_factory=list)
    #: The lowest threshold whose accuracy reaches the target; `None` with the reason why not.
    suggested_threshold: float | None = None
    suggestion_reason: str | None = None


class StepCalibration(Dto):
    """A step's decisions, measured from the ledger (ADR 0121 §7): per question and model version."""

    workflow: str
    #: The state the step runs from.
    step: str
    target_accuracy: float
    #: The observed decisions below which no threshold is suggested.
    min_observed: int
    questions: list[QuestionCalibration] = Field(default_factory=list)


class RoutingCalibration(Dto):
    """A project's routing by a decision model, measured from the ledger (ADR 0123 §4): a routing is
    right when the workflow it answered is the one a person re-routed the work item to, or the one it
    ended in."""

    #: The probability below which the default workflow takes the work item, `None` when unset.
    min_confidence: float | None = None
    target_accuracy: float
    min_observed: int
    questions: list[QuestionCalibration] = Field(default_factory=list)
