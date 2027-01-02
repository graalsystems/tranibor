# SPDX-License-Identifier: Apache-2.0
"""Domain models shared by the adapters, the orchestrator and the API.

These are the types that travel in the signatures of `packages/adapters/base.py` (§1.9).
They are serialisable (pydantic) because they cross the Temporal activity boundaries.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from tranibor_contracts import (
    MEMORY_KINDS,
    ExecutorKind,
    MemoryKind,
    Risk,
    RunStatus,
    Size,
    StageInput,
    StageResult,
)

from .admission_order import AdmissionClass, Slot

#: The document a fan-out child keeps of its parent, written when it is opened: whose initiator it acts for
#: (ADR 0097) and which interpreter it answers. No output is ever stored under it.
PARENT = "parent"


def utcnow() -> datetime:
    return datetime.now(UTC)


def aware(value: datetime | None) -> datetime | None:
    """Make a timestamp timezone-aware: SQLite returns naive `datetime` values."""
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def elapsed_seconds(start: datetime | None, end: datetime | None) -> float:
    """Duration in seconds between two timestamps, robust to naive or missing values."""
    start_aware, end_aware = aware(start), aware(end)
    if start_aware is None or end_aware is None:
        return 0.0
    return max(0.0, (end_aware - start_aware).total_seconds())


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ───────────────────────────── tracker ─────────────────────────────


#: The work item field the platform reserves for what the tracker knows about the ticket (S51-04): who
#: filed it, its labels, its form's answers. Written from the tracker only; a workflow input may not
#: take this name, and a person or an agent may not write it.
TRACKER_FIELD = "tracker"

#: The state of the work item an agent trial runs on: no interpreter ever runs on it (#1781).
TRIAL_STATE = "trial"

#: The work item field that names the repository it works on (ADR 0124): one of its project's
#: repository names, the primary when absent. The platform's, not the workflow's: a workflow input may
#: not take this name, and `metadata.inputs` does not validate it.
REPOSITORY_FIELD = "repository"
#: The work item document that records, for a scope of several repositories (ADR 0275 §5), what each
#: member's steps pushed: `{"<repository name>": {"branch": ..., "head": ...}}`, the lead member included.
#: A scope of one records nothing here: its branch stays the step result's `delivery.branch`, as before.
REPOSITORIES_DOCUMENT = "repositories"


#: The code forges whose people a member links to their account (ADR 0161 §1).
ForgeProvider = Literal["github", "gitlab", "forgejo"]
FORGE_PROVIDERS: tuple[str, ...] = get_args(ForgeProvider)


class ForgeInstance(Model):
    """A code forge and its instance (ADR 0161 §1): `github` at `https://github.com`, `gitlab` at a
    self-managed address (its relative URL root included), a `forgejo`. A person's numeric id is an
    account of one instance: the same id on another instance is another person."""

    provider: ForgeProvider
    #: `https://host[:port][/root]`, without a trailing slash: compared as a string.
    base_url: str


class WorkItemData(Model):
    """Canonical representation of a work item, whatever the tracker."""

    key: str
    title: str
    body: str = ""
    url: str | None = None
    state: str | None = None
    labels: list[str] = Field(default_factory=list)
    #: The item's type in its tracker (Jira: `issuetype`), read by workflow routing (ADR 0031).
    item_type: str | None = None
    size: Size | None = None
    risk: Risk | None = None
    #: The assignees as the tracker shows them (a login, a display name): shown, never matched.
    assignees: list[str] = Field(default_factory=list)
    #: The assignees' stable ids on their forge, in the tracker's order (ADR 0247 §8): GitHub's and GitLab's
    #: numeric user ids, a tracker plugin's (a Forgejo one). Only these are matched, against a member's
    #: VERIFIED linked account of `assignee_forge` (ADR 0161 §1-2); a login never is.
    assignee_ids: list[str] = Field(default_factory=list)
    #: The forge and instance the ids belong to; `None` for a tracker that is no forge (Jira, Azure Boards,
    #: the internal tracker): its assignees are offered nothing.
    assignee_forge: ForgeInstance | None = None
    #: Who filed the item in its tracker (Jira: the reporter, `Name <e-mail>` when the site shows it).
    author: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    closed_at: datetime | None = None
    #: When the tracker last brought the item back to work, when it says so (C1): GitHub's last
    #: `reopened` event of an open issue, Jira's move into a To Do or In Progress status. The tracker
    #: catch-up restarts an ended work item whose ticket came back after it ended.
    reopened_at: datetime | None = None
    fields: dict[str, Any] = Field(default_factory=dict)
    comments: list[Comment] = Field(default_factory=list)


class Comment(Model):
    id: str | None = None
    author: str = ""
    body: str = ""
    ts: datetime = Field(default_factory=utcnow)
    marker: str | None = None


class NewItem(Model):
    title: str
    body: str
    labels: list[str] = Field(default_factory=list)
    assignees: list[str] = Field(default_factory=list)
    fields: dict[str, Any] = Field(default_factory=dict)
    repo: str | None = None


class TrackerStateMapping(Model):
    """How a DSL state is reflected in the tracker."""

    status: str | None = None
    label: str | None = None
    remove_labels: list[str] = Field(default_factory=list)


# ───────────────────────────── SCM ─────────────────────────────


class PrRef(Model):
    repo: str
    number: int
    url: str | None = None
    head: str | None = None
    base: str | None = None
    #: What `open_pr` read on a pull request already open on the branch; `None` when the call opened it.
    found_body: str | None = None


class ReviewState(Model):
    reviewer: str
    state: Literal["approved", "changes_requested", "commented", "dismissed"]
    submitted_at: datetime = Field(default_factory=utcnow)
    body: str = ""


class CheckRun(Model):
    name: str
    status: Literal["queued", "in_progress", "completed"] = "completed"
    conclusion: Literal["success", "failure", "neutral", "cancelled", "timed_out", "skipped"] | None = None
    url: str | None = None
    details: str = ""


class PrState(Model):
    ref: PrRef
    title: str = ""
    body: str = ""
    draft: bool = False
    merged: bool = False
    mergeable: bool | None = None
    head_sha: str | None = None
    checks: list[CheckRun] = Field(default_factory=list)
    reviews: list[ReviewState] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)

    def checks_conclusion(self) -> str | None:
        """Aggregate of the check runs: `failure` wins, then `pending`, otherwise `success`."""
        if not self.checks:
            return None
        if any(c.status != "completed" for c in self.checks):
            return "pending"
        if any(c.conclusion in {"failure", "timed_out", "cancelled"} for c in self.checks):
            return "failure"
        return "success"

    def review_conclusion(self) -> str | None:
        if not self.reviews:
            return None
        latest: dict[str, ReviewState] = {}
        for review in sorted(self.reviews, key=lambda r: r.submitted_at):
            latest[review.reviewer] = review
        states = {r.state for r in latest.values()}
        if "changes_requested" in states:
            return "changes_requested"
        if "approved" in states:
            return "approved"
        return "commented"


class DiffFile(Model):
    path: str
    status: Literal["added", "modified", "removed", "renamed"] = "modified"
    additions: int = 0
    deletions: int = 0
    patch: str | None = None
    #: The path before a rename.
    old_path: str | None = None


class CodeFile(Model):
    """A file of a repository on its default branch (ADR 0300). `text` is `None` when it holds no
    text to read: a binary file, or one too large for the forge's read."""

    path: str
    text: str | None
    url: str


class CodeEntry(Model):
    """One entry of a directory: a file, or a directory."""

    path: str
    directory: bool = False


class CodeMatch(Model):
    """A file a code search found, and the excerpts that matched."""

    path: str
    url: str
    excerpts: list[str] = []


class DiffSummary(Model):
    base: str | None = None
    head: str | None = None
    files: list[DiffFile] = Field(default_factory=list)

    @property
    def additions(self) -> int:
        return sum(f.additions for f in self.files)

    @property
    def deletions(self) -> int:
        return sum(f.deletions for f in self.files)

    def paths(self) -> list[str]:
        return [f.path for f in self.files]


# ───────────────────────────── CI / CD ─────────────────────────────


class CiStatus(Model):
    state: Literal["pending", "running", "success", "failure", "error", "unknown"] = "unknown"
    runs: list[CheckRun] = Field(default_factory=list)
    url: str | None = None
    sha: str | None = None


class Change(Model):
    """A change to promote: an image on an app."""

    app: str
    image: str | None = None
    tag: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)


class PromotionRef(Model):
    kind: Literal["pr", "commit"] = "pr"
    url: str | None = None
    ref: str | None = None
    merged: bool = False


class Health(Model):
    status: Literal["Healthy", "Progressing", "Degraded", "Suspended", "Missing", "Unknown"] = "Unknown"
    message: str = ""
    revision: str | None = None


class RolloutState(Model):
    phase: Literal["Progressing", "Paused", "Healthy", "Degraded", "Aborted", "Unknown"] = "Unknown"
    current_step: int = 0
    total_steps: int = 0
    canary_weight: int = 0
    message: str = ""


class Window(Model):
    """Argo CD sync window (`kind=allow|deny`)."""

    kind: Literal["allow", "deny"] = "allow"
    schedule: str = "* * * * *"
    duration: str = "1h"
    applications: list[str] = Field(default_factory=list)
    timezone: str = "Europe/Paris"


# ───────────────────────────── execution ─────────────────────────────


#: The variable through which an executor gives the runner its run's gateway key (#523).
RUN_GATEWAY_KEY_ENV = "TRANIBOR_RUN_GATEWAY_KEY"
#: The variable through which an executor gives the runner the access token of its remote agent (ADR 0062).
RUN_REMOTE_TOKEN_ENV = "TRANIBOR_RUN_REMOTE_TOKEN"  # noqa: S105 - a variable name, not a secret
#: The variables that tell the runner where its run was placed and on which credential (ADR 0262 §7): the
#: platform's executor sets them for a run on a lent subscription (ADR 0297 §5), the outpost sets them for
#: its own. A run that carries neither runs through the gateway.
RUN_PLACE_ENV = "TRANIBOR_RUN_PLACE"
RUN_CREDENTIAL_ENV = "TRANIBOR_RUN_CREDENTIAL"
RUN_PROVIDER_ENV = "TRANIBOR_RUN_PROVIDER"
#: The variable through which the platform's executor gives the runner the subscription its work owner
#: lent, by provider (ADR 0297 §5): the name the vendor's own CLI reads.
LENT_SUBSCRIPTION_ENV = {"anthropic": "CLAUDE_CODE_OAUTH_TOKEN"}


class AgentContainer(Model):
    """A hosted agent's container (ADR 0080), started beside the runner in the run's pod and sharing
    its network namespace. Its environment is `tranibor_core.hosted.sidecar_env`: no secret, only
    loopback addresses. No Secret, no volume of the runner is ever given to it: with a `workspace`,
    it gets a volume of its own that the runner fills with a copy of the working tree (S41-18)."""

    image: str = Field(pattern=r"@sha256:[0-9a-f]{64}$")
    env: dict[str, str] = Field(default_factory=dict)
    port: int = 8088
    #: `read` mounts the copy read-only, `write` lets the container change it; `none`, no volume.
    workspace: Literal["none", "read", "write"] = "none"
    #: How long the container is given between SIGTERM and SIGKILL.
    termination_grace_s: int = 30
    cpu: str = "1"
    memory: str = "2Gi"


class SandboxService(Model):
    """A service started beside a step, as a sidecar of its pod (ADR 0312 §2): a name of the catalogue
    (`tranibor_core.sandbox_services`), the image the deployment offers it from, with the declared version as
    its tag, and its resources (requests equal limits). It holds nothing of the run."""

    name: str
    image: str
    cpu: str = "500m"
    memory: str = "512Mi"


class StageJobSpec(Model):
    """What an `Executor` must launch for a stage."""

    run_id: str
    project_slug: str
    namespace: str
    runner_image: str
    api_url: str
    run_token: str
    #: The run's gateway key, for the run's Secret only, next to its token (#523): the executor
    #: hands it to the runner as `TRANIBOR_RUN_GATEWAY_KEY`. Never stored on the `runs` row, never
    #: in a Temporal payload; `stage_input.gateway_key` stays empty.
    gateway_key: str | None = None
    #: The access token of the run's remote agent (ADR 0062), for the run's Secret only, like the
    #: gateway key: short-lived, exchanged by `start_run`, never in a payload or on the `runs` row.
    remote_token: str | None = None
    #: The subscription the run's work owner lent to the platform's executors (ADR 0297 §5), for the run's
    #: Secret only: opened by `start_run` inside its activity, handed to the runner under the name its
    #: vendor's CLI reads (`LENT_SUBSCRIPTION_ENV`). Never serialised and never printed: it is in no dump of
    #: the specification, in no payload, on no row, and never in `env`.
    subscription_token: str | None = Field(default=None, exclude=True, repr=False)
    stage_input: StageInput | None = None
    timeout_minutes: int = 120
    runtime_class: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    cpu: str = "1"
    memory: str = "2Gi"
    #: Set for a step a hosted agent carries (ADR 0080): the agent's container beside the runner.
    agent_container: AgentContainer | None = None
    #: The services the project's steps need, started beside the runner (ADR 0312 §2): only an executor that
    #: builds the pod per run can (`k8s_job`); a warm pool's sandbox refuses them.
    services: list[SandboxService] = Field(default_factory=list)
    #: The runner's arguments: `run` for a step, `serve-session` for a hosted session's pod (S41-11).
    runner_command: list[str] = Field(default_factory=lambda: ["run"])
    #: Where the step's agent runs (ADR 0146, `tranibor_core.agent_isolation`): `container` asks the
    #: executor for the agent's own container, and one that cannot start it refuses the run.
    agent_isolation: Literal["process", "container"] = "process"
    #: The deployment's `TRANIBOR_ENV`, set by every step run (ADR 0222): in `staging` and `prod` an executor
    #: refuses `process` unless `agent_isolation_accepted`. Empty (a hosted session's pod, which starts no
    #: agent of its own) is not judged.
    environment: str = ""
    #: The operator named the opt-out (`TRANIBOR_AGENT_ISOLATION=none-accepted`, ADR 0222); every run logs it.
    agent_isolation_accepted: bool = False
    #: The image of the agent's own container under `container` (ADR 0146 §10): the operator's, for an
    #: agent written in code (ADR 0063), whose runner is then the platform's image. None: the runner's.
    agent_image: str | None = None
    #: Whose run this is (ADR 0262 §8): the person whose own runner may run it, never its initiator. The
    #: owner of the personal space the run belongs to or, in any other project, the work item's accepted
    #: responsible person (ADR 0248 §1); None for a run nobody owns, which no runner takes. Only the outpost
    #: executor reads it.
    work_owner_user_id: str | None = None
    #: How long the run may wait to start, in minutes: the orchestrator's queue bound (`QUEUE_MAX_MINUTES`,
    #: or the run's `queue_timeout_minutes`). An offer to a person's runner expires at it (ADR 0262 §6).
    #: None: the executor's own bound.
    queue_timeout_minutes: int | None = None
    #: The run was placed natively on a person's runner under the organisation's
    #: `sandbox.personal_runner.native: accepted` (ADR 0262 §10, S89-51), still the policy's at its start.
    #: Only the outpost executor reads it; the deployment's `TRANIBOR_AGENT_ISOLATION` never stands for it.
    native_accepted: bool = False
    #: The run was placed on its work owner's own runner, on their subscription (ADR 0262 §7), as its row
    #: records it (`runs.executed_at`, `runs.credential`). On a hosted deployment that serves personal runners
    #: the platform's executor and the outpost's stand side by side, and this is what sends the run to the
    #: second (`tranibor_adapters.executor.placed.PlacedRunExecutor`): never guessed from another field.
    placed_on_a_runner: bool = False
    #: The vendor whose sign-in a run placed on a person's runner uses (ADR 0264 §2), as placement chose it
    #: from the run's backend (`tranibor_core.placement.provider_of`). None: no subscription, or a run
    #: placed before placement named it. The outpost executor reads it, and the platform's for a run on a
    #: lent subscription (ADR 0297), to name the variable its token goes under.
    subscription_provider: str | None = None
    #: What the project's policy asks of the place that runs the agent (`sandbox.runtime`: `default`, `gvisor`
    #: or `kata`), apart from the deployment's class (`runtime_class`), which is what the platform's pods run
    #: under. Only the outpost executor reads it: a person's machine has no runtime class, and a run whose
    #: policy requires one is offered nowhere (ADR 0262 §10).
    sandbox_runtime: str = "default"
    #: The class the executor admits the run by when it has to wait for a slot (ADR 0332,
    #: `tranibor_core.admission_order`): set by `start_run` from the work item's current pass.
    admission: AdmissionClass = AdmissionClass.OTHER
    #: Which cap the run counts against (ADR 0332): `job` for a `job` step (ADR 0056), which never takes an
    #: agent's slot, `agent` for every other run.
    slot: Slot = Slot.AGENT

    @property
    def lent_subscription(self) -> tuple[str, str] | None:
        """The variable the runner's vendor CLI reads and the token its work owner lent, for a run on a lent
        subscription (ADR 0297 §5); None for every other run, and for a provider no variable is known for."""
        variable = LENT_SUBSCRIPTION_ENV.get(self.subscription_provider or "")
        if not self.subscription_token or variable is None:
            return None
        return variable, self.subscription_token


#: The reason of a run that waited past its queue bound and never started (`ExecStatus.reason`, and the
#: `StageResult` the orchestrator closes it with): the same word whichever bound passed first.
QUEUE_TIMEOUT = "queue_timeout"

#: The reason of a run that has its slot but no pod that can start (`ExecStatus.reason`): the namespace's
#: quota refused the pod or its volume, no node fits it, or its volume is not bound. The message says
#: which; the run waits, as a queued run does, and nothing of its step budget is spent.
WAITING_CAPACITY = "waiting_capacity"
#: An `ExecStatus.reason`: the machine under a run went away (its pod is gone, being evicted or replaced).
#: A platform failure, not the agent's.
NODE_LOST = "node_lost"


class ExecRef(Model):
    kind: ExecutorKind
    name: str
    namespace: str | None = None
    url: str | None = None
    run_id: str | None = None


class ExecStatus(Model):
    state: Literal["pending", "running", "succeeded", "failed", "cancelled", "unknown"] = "unknown"
    exit_code: int | None = None
    message: str = ""
    #: Why the runner container ended or never started, as the runtime names it: `OOMKilled`,
    #: `Error`, `ErrImagePull`, `ImagePullBackOff`, `DeadlineExceeded`… `None` when unknown.
    reason: str | None = None
    result_url: str | None = None
    #: When the executor gave the run a slot (ADR 0326): its claim or Job was created, or its suspended Job
    #: woken. `None` when the executor does not say it; one without a queue never does (admitted at once).
    admitted_at: datetime | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None

    @property
    def finished(self) -> bool:
        return self.state in {"succeeded", "failed", "cancelled"}


class RunLogArchive(Model):
    """What is kept of a run's pod once it is gone (S36-02): how it ended, and its last lines.

    Written once per run by the orchestrator at the end of the run, success or failure, through
    the `Executor` protocol only (`status` and `logs`). Every line and the message are redacted.
    """

    state: str = "unknown"
    exit_code: int | None = None
    reason: str | None = None
    message: str = ""
    #: The last lines of the runner's log, oldest first, each one redacted and capped in length.
    lines: list[str] = Field(default_factory=list)
    #: More lines existed than were kept.
    truncated: bool = False
    #: Why the logs could not be read, when they could not (the run still gets its archive).
    error: str | None = None
    #: `False` for a live snapshot taken while the pod runs (S36-03), replaced at each poll and
    #: then by the final archive; `True` once the run has ended — and then never rewritten.
    final: bool = True
    archived_at: datetime = Field(default_factory=utcnow)


# ───────────────────────────── gateway ─────────────────────────────


class VirtualKey(Model):
    key: str
    key_id: str
    budget_usd: float
    expires_at: datetime | None = None
    models: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Spend(Model):
    tokens_in: int = 0
    tokens_out: int = 0
    #: The input tokens read from the provider's cache, part of `tokens_in`.
    tokens_cached: int = 0
    #: The input tokens written to the provider's cache (Anthropic cache creation), part of
    #: `tokens_in`; dearer than a fresh token, where a read is far cheaper (S4-07, ADR 0188).
    tokens_cache_write: int = 0
    #: The part of `tokens_cache_write` written with the 1-hour TTL (2x the input price, where the
    #: 5-minute write is 1.25x); 0 when the provider does not say (S4-12, ADR 0200).
    tokens_cache_write_1h: int = 0
    cost_usd: float = 0.0
    requests: int = 0
    models_used: list[str] = Field(default_factory=list)

    def __add__(self, other: Spend) -> Spend:
        return Spend(
            tokens_in=self.tokens_in + other.tokens_in,
            tokens_out=self.tokens_out + other.tokens_out,
            tokens_cached=self.tokens_cached + other.tokens_cached,
            tokens_cache_write=self.tokens_cache_write + other.tokens_cache_write,
            tokens_cache_write_1h=self.tokens_cache_write_1h + other.tokens_cache_write_1h,
            cost_usd=self.cost_usd + other.cost_usd,
            requests=self.requests + other.requests,
            models_used=sorted(set(self.models_used) | set(other.models_used)),
        )


class ModelDataHandling(Model):
    """What happens to the data a model receives (ADR 0350). `None` is unknown, and an unknown fact
    satisfies no condition of a data policy (ADR 0351)."""

    #: Days the provider keeps what it receives; 0: nothing is kept after the call.
    retention_days: int | None = None
    #: The provider may train on what it receives.
    training_use: bool | None = None
    #: Who runs the model: `on_premise`, `vendor` or `aggregator`.
    hosting: str | None = None
    #: Where the data is processed, as the provider names it.
    region: str | None = None
    #: Who stands behind the other fields: `contract` or `declared`.
    assurance: str | None = None
    #: Where those terms are written down.
    terms_ref: str | None = None


class GatewayModel(Model):
    model_name: str
    litellm_model: str
    #: The provider's model behind the deployment when the gateway's operator names it in the deployment's
    #: `model_info.provider_model`: `litellm_model` may itself be an alias at another gateway (OR-1204-03).
    #: Not LiteLLM's `base_model`, which also changes how LiteLLM prices the call.
    provider_model: str = ""
    provider: str = ""
    input_cost_per_1k: float | None = None
    output_cost_per_1k: float | None = None
    #: What a realtime model charges for audio, and any model for a cached input token (S41-15).
    input_audio_cost_per_1k: float | None = None
    output_audio_cost_per_1k: float | None = None
    cached_input_cost_per_1k: float | None = None
    max_input_tokens: int | None = None
    supports_tool_calling: bool = True
    supports_vision: bool = False
    #: Whether the model reasons before it answers, as the gateway says; `None` when it does not say.
    supports_reasoning: bool | None = None
    #: What the gateway says the model does (`chat`, `embedding`, ...); LiteLLM lists a decision model
    #: (Jev, Laya) as `evaluation` (ADR 0121).
    mode: str = "chat"
    internal_price: bool = False
    #: Where the entry comes from: what the gateway lists, or what an admin added by hand.
    source: Literal["gateway", "manual"] = "gateway"
    owned_by: str = ""
    #: What the provider says a model is (ADR 0350); every field is "unknown" by default.
    vendor: str = ""
    description: str = ""
    input_modalities: list[str] = Field(default_factory=list)
    output_modalities: list[str] = Field(default_factory=list)
    max_output_tokens: int | None = None
    #: The provider lists it at no price (both prices read as zero); an unknown price is not free.
    free: bool = False
    expires_at: datetime | None = None
    tags: list[str] = Field(default_factory=list)
    data_handling: ModelDataHandling | None = None


# ───────────────────────────── memory ─────────────────────────────


class Provenance(Model):
    source: str
    ref: str | None = None
    run_id: str | None = None
    work_item_key: str | None = None
    author: str | None = None
    ts: datetime = Field(default_factory=utcnow)


#: A memory kind: one of the core's `MemoryKind` (returned as the member) or one an extension declared
#: (`tranibor_contracts.MEMORY_KINDS`, ADR 0181); a stored one is read back with the `stored` context.
MemoryKindName = Annotated[str, AfterValidator(MEMORY_KINDS.validate)]


def _kind_read_back(value: Any) -> Any:
    """A memory read back from the store keeps its kind, declared or not any more (ADR 0098 §4)."""
    text = str(value)
    if text in MEMORY_KINDS.core:
        return MemoryKind(text)
    if re.fullmatch(MEMORY_KINDS.pattern, text):
        return text
    raise ValueError(f"not a memory kind: {text!r}")


#: The kind of a memory read back: any that matches the list's pattern.
StoredMemoryKind = Annotated[str, AfterValidator(_kind_read_back)]


class Fact(Model):
    kind: MemoryKindName
    subject: str
    content: str
    external_id: str | None = None
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    provenance: Provenance | None = None
    paths: list[str] = Field(default_factory=list)


class Memory(Model):
    id: str
    kind: StoredMemoryKind
    subject: str
    content: str
    score: float | None = None
    status: Literal["active", "pending", "superseded", "rejected"] = "active"
    valid_from: datetime | None = None
    valid_to: datetime | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    proposed_by: str | None = None


# ───────────────────────────── notifications ─────────────────────────────


class MessageAction(Model):
    id: str
    label: str
    style: Literal["primary", "danger", "default"] = "default"
    value: str = ""


class NoticeReference(Model):
    """What a machine reads of a notice (ADR 0294 §5): its identity and references, never an evidence."""

    id: str
    event: str
    organisation: str
    project: str | None = None
    finding_severity: Literal["low", "medium", "high", "critical"] | None = None
    refs: dict[str, str] = Field(default_factory=dict)
    created_at: datetime


class Message(Model):
    title: str
    body: str = ""
    url: str | None = None
    severity: Literal["info", "warning", "error", "success"] = "info"
    actions: list[MessageAction] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    #: The whole subject of a mail, for a reader who does not know the platform; none: `[Tranibor] <title>`.
    subject: str | None = None
    #: Set for a notice; a notifier that writes for people leaves it out.
    notice: NoticeReference | None = None


# ───────────────────────────── enregistrements ─────────────────────────────


class RunRecord(Model):
    """What the orchestrator records for a run (a mirror of the `runs` table)."""

    id: str
    work_item_key: str
    project_slug: str
    transition_id: str
    stage_role: str
    attempt: int = 1
    actor: str | None = None
    backend: str | None = None
    model: str | None = None
    executor_kind: ExecutorKind | None = None
    executor_ref: str | None = None
    status: RunStatus = RunStatus.QUEUED
    started_at: datetime | None = None
    ended_at: datetime | None = None
    spend: Spend = Field(default_factory=Spend)
    cost_usd: float = 0.0
    gateway_key_id: str | None = None
    result: StageResult | None = None
    transcript_url: str | None = None
    context_pack_url: str | None = None
    playbook_checksum: str | None = None
    allowed_paths: list[str] = Field(default_factory=list)


class FindingRecord(Model):
    id: str
    project_slug: str
    title: str
    type: str
    severity: str
    evidence: str
    suggested_fix: str | None = None
    estimate: str | None = None
    status: str = "pending"
    origin_work_item_key: str | None = None
    origin_run_id: str | None = None
    created_work_item_key: str | None = None
    duplicate_of: str | None = None
    occurrences: int = 1
    relevant: bool | None = None
    created_at: datetime = Field(default_factory=utcnow)


class LaunchContext(Model):
    """What a backend needs to write its configuration into the workspace."""

    workspace: str
    stage_input: StageInput
    agents_md: str | None = None
    playbook_prompt: str = ""
    mcp_servers: dict[str, dict[str, Any]] = Field(default_factory=dict)


class LaunchSpec(Model):
    command: list[str]
    env: dict[str, str] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = None
