# SPDX-License-Identifier: Apache-2.0
"""Policy models (schemas/policy.schema.json)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field, ValidationInfo, field_validator, model_validator

from . import delivery as _delivery
from .approval import ApprovalRule
from .delivery import PolicyDelivery
from .enums import Risk, Severity, Size
from .open_lists import STORED
from .permissions import ContentPolicy, Permissions
from .recorded import read_api_version
from .stage import (
    MAX_CONCURRENT_TOOL_CALLS,
    Compression,
    HeadroomProfile,
    ShellFilter,
    StageContext,
    ToolScripts,
)
from .workflow import Strict

BySize = dict[str, float]


class Budgets(Strict):
    ticket_usd: dict[str, float] = Field(default_factory=dict)
    stage_usd: dict[str, BySize] = Field(default_factory=dict)
    max_turns: dict[str, int] = Field(default_factory=dict)
    max_minutes: dict[str, int] = Field(default_factory=dict)
    #: Catalogue tool calls allowed per run. `None` = no cap; a paid
    #: catalogue without a cap is an invoice without a cap.
    tool_calls_per_run: int | None = Field(default=None, ge=0)
    daily_project_usd: float | None = None
    alert_at_ratio: float = Field(default=0.8, ge=0, le=1)


class Approvals(Strict):
    spec: ApprovalRule | None = None
    prod: ApprovalRule | None = None
    scope_change: ApprovalRule | None = None


class Attempts(Strict):
    #: Accepted, NOT enforced (S27-08): a transition's attempts are its workflow's `max_attempts`.
    #: `policy_warnings` says so to whoever writes it; the presets no longer do.
    default_max: int = Field(default=2, ge=1)
    #: A ceiling on an agent transition's `max_attempts`, per role: the policy only lowers what the
    #: workflow declares (S27-08, ADR 0047).
    by_role: dict[str, int] = Field(default_factory=dict)
    dod_iterations: int = Field(default=3, ge=0, le=10)
    #: Agent stages a work item may run, retries included; the next is refused and the work item
    #: goes to a person (S27-08, ADR 0047).
    max_stages_per_ticket: int = Field(default=50, ge=1)


class ScopePolicy(Strict):
    auto_grant_max_files: int = Field(default=3, ge=0)
    #: The platform's directory, `.tranibor/`: a repository's workflow and policy, and the runner's files in
    #: the run workspace. The former `.choregos/` stays denied after 0.34.0, when the platform stopped
    #: reading and laying it down (ADR 0226, R9a): a repository that still holds the folder keeps it out of
    #: an agent's reach, and an agent built on an older SDK that writes its result there is refused at the
    #: write instead of committing it to the pull request.
    deny_paths: list[str] = Field(
        default_factory=lambda: [".tranibor/**", ".choregos/**", ".github/workflows/**", "charts/**"]
    )


class NetworkPolicy(Strict):
    """What a project lets its runs reach (ADR 0070). Egress is always closed: `deny_by_default` is
    kept for old files and read by nothing (`policy_warnings` says so)."""

    allow_domains: list[str] = Field(default_factory=list)
    deny_by_default: bool = True
    #: Hosts the project refuses whatever `allow_domains` says: a deny always wins.
    deny_domains: list[str] = Field(default_factory=list)
    #: New connections a run may open to one host per minute (`None`: the organisation's cap, if any).
    per_host_per_minute: int | None = Field(default=None, ge=1)
    #: New connections a run may open per minute, all hosts together.
    per_run_per_minute: int | None = Field(default=None, ge=1)
    #: The agent CLI's own web tools (`WebFetch`, `WebSearch`): `deny` switches them off.
    builtin_web_tools: Literal["allow", "deny"] = "allow"


#: Where a run executes: never on a personal runner, on its work owner's runner when present, or
#: only there (ADR 0262 §9).
PersonalRunnerPlacement = Literal["never", "preferred", "required"]
#: Where a run's model credential comes from (ADR 0264 §1).
CredentialSource = Literal["gateway", "subscription"]


def _gateway_only() -> list[CredentialSource]:
    """Everyone's default but the personal posture's: the platform's gateway (ADR 0264 §2)."""
    return ["gateway"]


class PersonalRunnerPolicy(Strict):
    """Whether a run may execute on its work owner's personal runner, and with what (ADR 0262 §9,
    ADR 0264 §2). These defaults are everyone's but the personal posture's, which defaults to
    `required` and `[subscription]` (ADR 0242 §8); placement reads the effective values."""

    placement: PersonalRunnerPlacement = "never"
    #: `preferred`: how long a run waits for the work owner's runner before the platform takes it.
    prefer_wait_minutes: int = Field(default=10, ge=1, le=120)
    #: The credential sources a run may use. `subscription` is used only by the vendor's CLI on the
    #: work owner's own runner, never by a platform executor (ADR 0264 §2).
    credential: list[CredentialSource] = Field(default_factory=_gateway_only, min_length=1, max_length=2)
    #: `accepted` is the organisation's named opt-out of ADR 0222 for a native run, never the
    #: deployment's (ADR 0262 §10).
    native: Literal["refused", "accepted"] = "refused"

    @field_validator("credential")
    @classmethod
    def _a_source_is_listed_once(cls, sources: list[CredentialSource]) -> list[CredentialSource]:
        if len(set(sources)) != len(sources):
            raise ValueError("a credential source is listed once")
        return sources


class SandboxPolicy(Strict):
    runtime: Literal["default", "gvisor", "kata"] = "default"
    deny_commands: list[str] = Field(
        default_factory=lambda: ["kubectl", "terraform apply", "git push --force", "curl | sh", "sudo"]
    )
    network: NetworkPolicy = Field(default_factory=NetworkPolicy)
    #: The gateway masks secrets in what a run's key sends the provider and in the answer (ADR 0084).
    #: On by default (S91-07); a gateway without the guard degrades to unmasked, with a warning,
    #: unless the policy wrote the key itself, in which case the run is refused.
    llm_security_analyzer: bool = True
    #: What the runner does with a permission request whose nature it does NOT recognise
    #: (no `kind`, no known verb, no path, no command, no URL): `allow` lets it through,
    #: logging it (the default: the guardrails are a safety net), `reject` refuses it with
    #: the message that names the legitimate tools (closed by default, preset `regulated`).
    unknown_requests: Literal["allow", "reject"] = "allow"
    #: What the orchestrator does when it spots a prompt injection in what the agent is about
    #: to read (ticket, documents, memory): `block` stops the stage before any run (the ticket is
    #: marked dead with the reason, a human reviews; the default since S91-07), `warn` logs a
    #: security event, `ignore` does not look.
    prompt_injection: Literal["ignore", "warn", "block"] = "block"
    #: How long a sandbox may stay suspended while a person answers its agent's question, with an
    #: executor that announces `suspend` and `resume` (ADR 0016). Beyond it the sandbox is
    #: destroyed and the stage replays from scratch, as with every other executor. 0: never.
    suspend_max_hours: float = Field(default=24, ge=0)
    #: Whether a run may execute on its work owner's personal runner (ADR 0262 §9).
    personal_runner: PersonalRunnerPolicy = Field(default_factory=PersonalRunnerPolicy)


class WebSearchPolicy(Strict):
    """What a project allows of the built-in `web_search` (ADR 0083). It can only narrow the
    organisation's ceiling, which opens the tool: without a `web_search` section there, it is not
    offered whatever this says."""

    #: `deny` takes the tool away from this project's runs.
    mode: Literal["allow", "deny"] = "allow"
    #: The longest a backend may keep a query (`None`: the ceiling's bound only).
    max_query_retention_days: int | None = Field(default=None, ge=0)
    #: Whether a backend may reuse queries (train, rank, re-index); never wider than the ceiling.
    allow_query_reuse: bool = False


class FindingsPolicy(Strict):
    max_per_run: int = Field(default=5, ge=0)
    dedupe_threshold: float = Field(default=0.86, ge=0, le=1)
    auto_agent_ready_sizes: list[Size] = Field(default_factory=list)
    notify_severities: list[Severity] = Field(default_factory=lambda: [Severity.CRITICAL])
    false_positive_alert_ratio: float = Field(default=0.3, ge=0, le=1)
    #: The project of the same organisation where a `platform` finding is filed (ADR 0342), by its slug;
    #: `None`: in the project where it was found, as any other finding.
    platform_project: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    #: The severities of a finding that is held rather than filed (ADR 0343): it stays `held`, with no work
    #: item, until `digest_size` are held, then one digest work item gathers them. Empty: every finding is
    #: filed, as before. A `security` or `platform` finding is never held, whatever this says.
    hold_severities: list[Severity] = Field(default_factory=list)
    #: The finding types a held severity applies to; empty: every type (but `security` and `platform`).
    hold_types: list[str] = Field(default_factory=list, max_length=32)
    #: How many held findings one digest work item gathers.
    digest_size: int = Field(default=5, ge=2, le=50)


class MemoryPolicy(Strict):
    enabled: bool = True
    context_budget_tokens: dict[str, int] = Field(default_factory=dict)
    auto_accept_after_runs: int = Field(default=2, ge=1)
    read_timeout_ms: int = Field(default=300, ge=50)


class ContextOverride(Strict):
    """What a role changes in the project's context reduction; an absent field keeps the
    project's value."""

    shell_filter: ShellFilter | None = None
    compression: Compression | None = None
    headroom_profile: HeadroomProfile | None = None


class ContextPolicy(Strict):
    """Fewer tokens per run (ADR 0055): rtk filters shell output, headroom compresses tool
    results. Everything is off unless the policy turns it on, and the deployment's kill switch
    (`TRANIBOR_CONTEXT_REDUCTION=off`) wins over the policy."""

    shell_filter: ShellFilter = "none"
    compression: Compression = "none"
    headroom_profile: HeadroomProfile = "coding"
    on_unavailable: Literal["bypass", "fail"] = "bypass"
    rtk_exclude_commands: list[str] = Field(default_factory=list)
    #: {stage role: override}, e.g. `{"review": {"compression": "none"}}` so a reviewer reads raw.
    per_role: dict[str, ContextOverride] = Field(default_factory=dict)

    def for_role(self, role: str) -> StageContext:
        """The policy's values for one role, before the deployment's kill switch."""
        override = self.per_role.get(role, ContextOverride())
        return StageContext(
            shell_filter=override.shell_filter or self.shell_filter,
            compression=override.compression or self.compression,
            headroom_profile=override.headroom_profile or self.headroom_profile,
            on_unavailable=self.on_unavailable,
            rtk_exclude_commands=list(self.rtk_exclude_commands),
        )


def off_from_yaml(value: Any) -> Any:
    """YAML 1.1 (PyYAML) reads an unquoted `off` as `false`: what the author wrote is `off`."""
    return "off" if value is False else value


#: Whether a run's agent may call its tools from a script (ADR 0122).
ToolScriptsMode = Annotated[Literal["off", "offer"], BeforeValidator(off_from_yaml)]


class ToolsOverride(Strict):
    """What a role changes in the project's tool scripts; an absent field keeps the project's value."""

    scripts: ToolScriptsMode | None = None
    max_concurrent_calls: int | None = Field(default=None, ge=1, le=MAX_CONCURRENT_TOOL_CALLS)


class ToolsPolicy(Strict):
    """How a run's agent may call its tools (ADR 0122): `offer` lets it call them from a script too,
    through the runner's tool bridge, under the same governance as the model's calls. What the policy
    says for a role wins over the run's agent's default (its catalogue entry's `spec.tools.scripts`, ADR
    0122 §9, S57-15); a policy that says nothing leaves that default, else off. The organisation's ceiling
    can forbid them, and the organisation's switch wins over all (S57-05b: its `tool_scripts` setting, else
    the deployment's default `TRANIBOR_TOOL_SCRIPTS`, off by default, never past the deployment's brake
    `TRANIBOR_TOOL_SCRIPTS_ALLOWED`)."""

    #: `off`, `offer`, or `None`: the policy says nothing (S57-15). `None` is never written out, so a policy
    #: that does not write `scripts` stores none. One stored by 0.23.0 to 0.24.0 holds the `off` that was
    #: then the default, written out whether or not its author wrote it: it still says `off`.
    scripts: ToolScriptsMode | None = None
    #: Calls of one run the bridge relays at once.
    max_concurrent_calls: int = Field(default=4, ge=1, le=MAX_CONCURRENT_TOOL_CALLS)
    #: {stage role: override}, e.g. `{"review": {"scripts": "off"}}` so a reviewer reads every result.
    per_role: dict[str, ToolsOverride] = Field(default_factory=dict)

    def said_for(self, role: str) -> ToolScriptsMode | None:
        """What the policy says of one role's tool scripts: the role's override, else the project's
        `scripts`; `None` when it says nothing of them."""
        override = self.per_role.get(role)
        if override is not None and override.scripts is not None:
            return override.scripts
        return self.scripts

    def for_role(self, role: str, *, default: ToolScriptsMode | None = None) -> ToolScripts | None:
        """The tool scripts of one role, before the organisation's switch and its ceiling: what the policy
        says, else `default` (the run's agent's, S57-15), else off. `None` when off."""
        if (self.said_for(role) or default) != "offer":
            return None
        override = self.per_role.get(role, ToolsOverride())
        return ToolScripts(max_concurrent_calls=override.max_concurrent_calls or self.max_concurrent_calls)


class ReviewPolicy(Strict):
    cross_backend: bool = False
    require_human_for_risk: list[Risk] = Field(default_factory=lambda: [Risk.HIGH])


class PolicyMetadata(Strict):
    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    version: int = Field(ge=1)
    preset: Literal["solo", "team", "regulated"] | None = None
    description: str | None = None


class Policy(Strict):
    #: `tranibor/v1`. The former `choregos/v1` is refused on a policy sent to the platform since 0.34.0
    #: (ADR 0226, R7), and read as `tranibor/v1` from storage (`_recorded_api_version`).
    apiVersion: Literal["tranibor/v1"] = "tranibor/v1"  # noqa: N815
    kind: Literal["Policy"] = "Policy"
    metadata: PolicyMetadata
    budgets: Budgets = Field(default_factory=Budgets)
    approvals: Approvals = Field(default_factory=Approvals)
    attempts: Attempts = Field(default_factory=Attempts)
    scope: ScopePolicy = Field(default_factory=ScopePolicy)
    sandbox: SandboxPolicy = Field(default_factory=SandboxPolicy)
    findings: FindingsPolicy = Field(default_factory=FindingsPolicy)
    memory: MemoryPolicy = Field(default_factory=MemoryPolicy)
    context: ContextPolicy = Field(default_factory=ContextPolicy)
    tools: ToolsPolicy = Field(default_factory=ToolsPolicy)
    review: ReviewPolicy = Field(default_factory=ReviewPolicy)
    web_search: WebSearchPolicy = Field(default_factory=WebSearchPolicy)
    #: The `software-delivery` plugin's section (ADR 0181 C2): the bounds on a diff and the approval of a
    #: merge.
    delivery: PolicyDelivery = Field(default_factory=PolicyDelivery)
    #: Rules a person can read (ADR 0257): `deny`, `ask`, `allow` patterns the project adds to its
    #: organisation's and its agents'. `None`: the project writes none, and none is stored.
    permissions: Permissions | None = None
    #: Content guardrails the project raises above its organisation's floor (ADR 0257 §7). `None`: none
    #: written.
    content: ContentPolicy | None = None

    @model_validator(mode="after")
    def _one_name_per_guardrail(self) -> Policy:
        """`content.injection` and `content.secrets` are the readable names of two `sandbox` fields: a policy
        that writes both differently says two things (ADR 0257 §7)."""
        if self.content is None:
            return self
        written = self.sandbox.model_fields_set
        differ = "are one setting and differ: write one"
        injection, secrets = self.content.injection, self.content.secrets
        if (
            injection is not None
            and "prompt_injection" in written
            and injection != self.sandbox.prompt_injection
        ):
            raise ValueError(f"`content.injection` and `sandbox.prompt_injection` {differ}")
        if (
            secrets is not None
            and "llm_security_analyzer" in written
            and (secrets == "mask") != self.sandbox.llm_security_analyzer
        ):
            raise ValueError(f"`content.secrets` and `sandbox.llm_security_analyzer` {differ}")
        return self

    @field_validator("apiVersion", mode="before")
    @classmethod
    def _recorded_api_version(cls, value: Any, info: ValidationInfo) -> Any:
        """A policy the platform stored may carry the former `choregos/v1` (`tranibor_contracts.recorded`):
        read in the context `{"stored": True}` as `tranibor/v1`. Anywhere else the former name is refused."""
        if (info.context or {}).get(STORED):
            return read_api_version(value)
        return value

    @model_validator(mode="before")
    @classmethod
    def _sections_only(cls, data: Any) -> Any:
        """A former field is refused, naming the section that holds it."""
        return _delivery.refuse_former_policy(data)
