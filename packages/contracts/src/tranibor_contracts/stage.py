# SPDX-License-Identifier: Apache-2.0
"""StageInput / StageResult: the contract between the orchestrator, the runner and the agent."""

from __future__ import annotations

from typing import Annotated, Any, Final, Literal

from pydantic import AfterValidator, Field, field_validator, model_validator

from . import recorded as _recorded
from .artifact import ARTIFACT_TYPES, ArtifactDisplay
from .delivery import ResultDelivery, StageDelivery
from .enums import EFFORTS, ApiFormat, FindingType, Severity, StageStatus
from .open_lists import FINDING_TYPE_PATTERN
from .permissions import Permissions as PermissionRules
from .workflow import Strict

#: The `schema` each stage document is written with (ADR 0226, R9a), and the only one its JSON Schema, the
#: runner (an agent's result) and the MCP tools accept since 0.34.0. The second member of each `Literal` is
#: the id a document recorded before 0.30.0 carries: these models are also what Temporal's data converter
#: and the internal API deserialise a recorded history and a stored run with, without a validation context,
#: so they read it as written and a replay stays deterministic (ADR 0008; `recorded.FORMER_STAGE_SCHEMAS`).
STAGE_INPUT_SCHEMA: Final = "tranibor/StageInput/v1"
STAGE_RESULT_SCHEMA: Final = "tranibor/StageResult/v1"
CONTEXT_PACK_SCHEMA: Final = "tranibor/ContextPack/v1"
StageInputSchema = Literal["tranibor/StageInput/v1", "choregos/StageInput/v1"]
StageResultSchema = Literal["tranibor/StageResult/v1", "choregos/StageResult/v1"]
ContextPackSchema = Literal["tranibor/ContextPack/v1", "choregos/ContextPack/v1"]


def refused_schema(document: Any) -> str | None:
    """Why a stage document an agent or a job hands in is refused for its `schema`: a former id
    (`choregos/StageResult/v1`...), which only a recorded or stored document may still carry since 0.34.0
    (ADR 0226, R9a). `None` when it is not one; the message is worded to be sent back to the agent."""
    schema = document.get("schema") if isinstance(document, dict) else None
    successor = _recorded.FORMER_STAGE_SCHEMAS.get(schema) if isinstance(schema, str) else None
    if successor is None:
        return None
    return (
        f"`schema` is `{schema}`, the former id, no longer accepted since 0.34.0: write `{successor}`, "
        "or leave `schema` out."
    )


def file_outputs(outputs: list[str], output_types: dict[str, str]) -> list[str]:
    """The declared outputs whose type is a file (ADR 0049); an unknown type is not one."""
    return [
        name
        for name in outputs
        if (entry := ARTIFACT_TYPES.get(output_types.get(name, ""))) is not None and not entry.inline
    ]


def missing_outputs(
    outputs: list[str], output_types: dict[str, str], result: StageResult | None
) -> list[str]:
    """The declared outputs a result does not carry: an inline output absent or empty in
    `outputs`, a file output absent from `artifacts.files`. Whatever their type (S31-02)."""
    if result is None:
        return list(outputs)
    files = set(file_outputs(outputs, output_types))
    written = result.outputs.model_dump(exclude_none=True)
    stored = set(result.artifacts.files)
    return [
        name
        for name in outputs
        if (name not in stored if name in files else written.get(name) in (None, "", [], {}))
    ]


class ProjectRef(Strict):
    slug: str
    org: str
    #: {fact name: command}. Exit code 0 = true. The runner executes them and the MEASURED fact
    #: overwrites the one the agent declared: this is what separates a guarantee from a story.
    fact_commands: dict[str, str] = Field(default_factory=dict)


class WorkItemLinks(Strict):
    spec_comment: str | None = None
    plan_comment: str | None = None
    #: The change request the work item is on (ADR 0181 C2).
    change_request: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _recorded(cls, data: Any) -> Any:
        """A recorded stage input's former link (`tranibor_contracts.recorded`)."""
        return _recorded.fold_work_item_links(data)

    def change_request_url(self) -> str | None:
        """The change request's link."""
        return self.change_request


class WorkItemRef(Strict):
    key: str
    title: str
    body: str = ""
    url: str | None = None
    size: Literal["S", "M", "L", "XL"] | None = None
    risk: Literal["low", "medium", "high", "critical"] | None = None
    links: WorkItemLinks = Field(default_factory=WorkItemLinks)


class GateRule(Strict):
    """A guarantee the step is held to (ADR 0316 amendment): its name and the rule it checks, in a
    sentence, for the agent to satisfy beforehand instead of discovering it when the gate fails."""

    name: str = Field(min_length=1)
    #: What the gate checks, as its declaration reads (`gate_summary_of`).
    summary: str = Field(min_length=1)
    #: What it holds the step to, with its thresholds (`gate_detail_of`); absent when it says nothing more.
    detail: str | None = Field(default=None, exclude_if=lambda value: value is None)


class TransitionRef(Strict):
    id: str
    role: str
    from_: str = Field(alias="from")
    to: str
    outputs: list[str] = Field(default_factory=list)
    #: The outputs the step writes when they apply (ADR 0331, amendment of 2026-12-21): told to the agent as
    #: optional, never required by the runner's repair. Not written when the step declares none: a runner
    #: built before the field keeps reading every other stage input, and refuses one that carries it
    #: (`extra=forbid`): loud, never an optional output it would require.
    optional_outputs: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    inputs: list[str] = Field(default_factory=list)
    #: The declared type of each output (ADR 0049); a file type is written in `.tranibor/outputs/`.
    output_types: dict[str, str] = Field(default_factory=dict)
    #: What the workflow's `artifacts:` block declares of the step's outputs (ADR 0129): the runner
    #: checks the values, the platform records how they are shown.
    artifact_displays: dict[str, ArtifactDisplay] = Field(default_factory=dict)
    #: The guarantees the step is held to, with their rule, so the agent is told them in its task. Not
    #: written when the step declares none. A runner built before the field refuses a stage input that
    #: carries it (`extra=forbid`): loud.
    gates: list[GateRule] = Field(default_factory=list, exclude_if=lambda value: not value)
    #: No guarantee of the step reads what the repository's commands measure (the tests, the lint, the type
    #: check), so a step that changed no file does not run them (ADR 0400). Written only when true: a
    #: runner built before the field keeps reading every other stage input and refuses one that carries it.
    checks_unread: bool = Field(default=False, exclude_if=lambda value: not value)

    model_config = Strict.model_config | {"populate_by_name": True}

    def file_outputs(self) -> list[str]:
        """The declared outputs that are files, not values of `outputs`."""
        return file_outputs(self.outputs, self.output_types)


class LaunchSpec(Strict):
    command: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)


class AgentRef(Strict):
    backend: str
    launch: LaunchSpec = Field(default_factory=LaunchSpec)
    image: str | None = Field(default=None, min_length=1)
    """The image of the run's pod when an agent written in code names its own (ADR 0063): the
    reference the operator mapped the agent's image name to, never a name a workflow wrote."""


class ModelRef(Strict):
    litellm_model: str
    base_url: str
    api_format: ApiFormat = ApiFormat.OPENAI
    #: Call parameters. `effort` (ADR 0255) carries the run's resolved reasoning effort, a value of the
    #: platform's scale (`auto`, `low`, `medium`, `high`, `max`), never a provider's parameter: the
    #: gateway call translates it. Absent means `auto`.
    params: dict[str, Any] = Field(default_factory=dict)
    provider_name: str | None = None
    """The declared model provider the run's key comes from (ADR 0258), for the run's record and its marks.

    The agent calls `base_url`; this names the provider that URL belongs to. `None` for a run that
    reaches the deployment's gateway or a project's own."""
    input_modalities: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    """What the model reads: text, image, audio, file, video (S112-36).

    Not written when empty: a runner built before this field refuses one it does not know, so it is filled
    only for a work item that has an image."""
    provider_model: str | None = None
    """The real model behind the platform alias, when the gateway knows it.

    The agent calls `litellm_model`: the alias carries the routing and the budget. But a
    constrained backend (claude-code accepts only Claude models) must check its constraint on
    the **real** model: without this field, `platform/standard` is refused although the
    resolver validated it, and the combination of alias + constrained backend becomes impossible.
    """

    @field_validator("params")
    @classmethod
    def _effort_is_on_the_scale(cls, value: dict[str, Any]) -> dict[str, Any]:
        if "effort" in value and value["effort"] not in EFFORTS:
            raise ValueError(f"`params.effort` is one of {', '.join(EFFORTS)}")
        return value


class Budget(Strict):
    usd: float = Field(gt=0)
    max_turns: int = Field(ge=1)
    max_minutes: int = Field(ge=1)


class PlaybookRef(Strict):
    ref: str
    prompt_url: str | None = None
    prompt: str | None = None


class McpServerRef(Strict):
    url: str | None = None
    command: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    #: Arguments the runner's loopback sets on EVERY `tools/call` of this server, over whatever the agent
    #: sent (the memory server's `tenant_id`: the run's project, never the agent's choice). Only the
    #: loopback can hold them, so a server that carries any is never handed to the agent directly.
    scope_arguments: dict[str, str] = Field(default_factory=dict)
    #: The only tools of this server the agent may call (and see listed). `None`: every tool, as before
    #: (a server that carries no scope); `[]`: none. Judged runner-side, on the loopback.
    allowed_tools: list[str] | None = None

    @property
    def scoped(self) -> bool:
        """The runner enforces something on the calls to this server."""
        return bool(self.scope_arguments) or self.allowed_tools is not None


#: The most calls of one run a script may have in flight at once through the tool bridge (ADR 0122 §7).
MAX_CONCURRENT_TOOL_CALLS = 16


class ToolScripts(Strict):
    """The run's agent may call the run's tools from a script, through the runner's tool bridge
    (ADR 0122), resolved by the orchestrator from the deployment, the policy and the stage's role.
    Present means offered; off is never sent: a runner older than ADR 0122 refuses the key."""

    #: Calls of this run the bridge relays at once; the next waits.
    max_concurrent_calls: int = Field(default=4, ge=1, le=MAX_CONCURRENT_TOOL_CALLS)


class ToolsRef(Strict):
    mcp: dict[str, McpServerRef] = Field(default_factory=dict)
    #: The tool bridge, when the run is offered it (ADR 0122 §6); `None`: the model's MCP tools only.
    scripts: ToolScripts | None = None


class RuleLevel(Strict):
    """One level of the permission rules (ADR 0257), as the runner reads it: the same lists the API judges
    a tool with, so a shell command, a read or a write is decided by the same function."""

    name: Literal["ceiling", "project", "agent"]
    rules: PermissionRules


class Permissions(Strict):
    #: The rules of the levels that wrote some, strictest answer wins (`tranibor_core.permissions.decide`).
    #: Empty before the field existed: the lists below then enforce alone, as they did.
    rule_levels: list[RuleLevel] = Field(default_factory=list)
    write_paths: list[str] = Field(default_factory=list)
    #: Paths the run must never write: the project policy's `scope.deny_paths`. A deny wins over
    #: `write_paths`, and no scope change grants one (C2).
    deny_paths: list[str] = Field(default_factory=list)
    deny_commands: list[str] = Field(default_factory=list)
    allow_domains: list[str] = Field(default_factory=list)
    #: Hosts the run must never reach: a deny always wins over `allow_domains` (ADR 0070).
    deny_domains: list[str] = Field(default_factory=list)
    #: `unlisted`: an empty `allow_domains` means "no list, the sandbox filters" (old behaviour);
    #: `listed`: the list is complete, an empty one means no internet at all.
    egress: Literal["unlisted", "listed"] = "unlisted"
    #: Whether the agent CLI's own `WebFetch` / `WebSearch` may be used.
    builtin_web_tools: bool = True
    dod_iterations: int = Field(default=3, ge=0)
    max_findings: int = Field(default=5, ge=0)
    unknown_requests: Literal["allow", "reject"] = "allow"


ShellFilter = Literal["none", "rtk"]
Compression = Literal["none", "headroom"]
HeadroomProfile = Literal["coding", "balanced", "general"]


class StageContext(Strict):
    """The context reduction a run starts with, resolved by the orchestrator from the deployment,
    the policy and the stage's role (ADR 0055). The defaults are everything off: a runner that gets
    no `context` reduces nothing."""

    shell_filter: ShellFilter = "none"
    compression: Compression = "none"
    headroom_profile: HeadroomProfile = "coding"
    #: What the runner does when the compression proxy does not start: `bypass` talks to the
    #: gateway directly and journals it, `fail` fails the stage.
    on_unavailable: Literal["bypass", "fail"] = "bypass"
    #: Commands whose output the shell filter leaves raw.
    rtk_exclude_commands: list[str] = Field(default_factory=list)

    @property
    def active(self) -> bool:
        return self.shell_filter != "none" or self.compression != "none"


class Callbacks(Strict):
    api_url: str
    run_token: str


class SkillRef(Strict):
    """A skill the agent carries (ADR 0033): its name, its version, its digest. The files come
    from `GET /internal/runs/{id}/skills`, and the runner checks the digest before laying them
    down: a wrong digest stops the run."""

    slug: str
    version: int = Field(ge=1)
    digest: str


def skill_digest(files: dict[str, str]) -> str:
    """The digest of a skill version: the API computes it at publication, the runner
    recomputes it before laying the files down. One computation for both sides."""
    import hashlib

    from .skill_files import skill_file_bytes

    hasher = hashlib.sha256()
    for path in sorted(files):
        # The bytes of each file (decoded base64 for an inert binary): text digests are unchanged.
        hasher.update(path.encode("utf-8") + b"\0" + skill_file_bytes(path, files[path]) + b"\0")
    return "sha256:" + hasher.hexdigest()


class StageMemory(Strict):
    """One memory a run reads and/or writes, resolved by the platform (S40-11, ADR 0075)."""

    #: `global:<slug>` or `project:<slug>` (`project:shared`, `project:own` for the implicit ones).
    label: str
    scope: Literal["global", "project"]
    slug: str
    mode: Literal["read", "write"] = "read"
    #: The string the memory adapters take to say where (`tranibor_core.memory_scope`).
    namespace: str


class KnowledgeRef(Strict):
    """A knowledge base served to the run (ADR 0051).

    `files`: the runner fetches exactly the `documents` named here from
    `GET /internal/runs/{id}/knowledge`, checks their `digest`, and lays them read-only under
    `.tranibor/knowledge/<slug>/`. `index`: nothing is laid down; the agent searches the base with
    the sidecar's `knowledge_search` tool.
    """

    slug: str
    name: str = ""
    mode: Literal["files", "index"] = "files"
    #: The converted documents pinned when the run was prepared (`files` mode).
    documents: list[str] = Field(default_factory=list)
    digest: str = ""


def knowledge_digest(files: list[dict[str, str]]) -> str:
    """The digest of a knowledge base as laid down: each file's path and markdown, in order. The API
    computes it when the run is prepared, the runner again before writing."""
    import hashlib

    condense = hashlib.sha256()
    for entry in files:
        condense.update(entry["path"].encode("utf-8") + b"\0" + entry["markdown"].encode("utf-8") + b"\0")
    return "sha256:" + condense.hexdigest()


class JobSpec(Strict):
    """A deterministic step (ADR 0056): the runner runs `command`, starts no agent, holds no model key."""

    command: list[str] = Field(min_length=1)
    #: The image the orchestrator resolved from the actor's image name, `None` for the runner image.
    image: str | None = None
    #: `{connector: [operation patterns]}` the internal API lets this run call (the actor's `tools`).
    tools: dict[str, list[str]] = Field(default_factory=dict)


class DeclaredCost(Strict):
    """What an external agent costs, as its registry entry DECLARES it (ADR 0062): the protocol
    reports no figure. Booked in the ledger as `external`, never as a measurement."""

    per_task_usd: float | None = Field(default=None, ge=0)
    per_minute_usd: float | None = Field(default=None, ge=0)


class RemoteCall(Strict):
    """A step run by a remote agent over A2A (ADR 0062): the runner calls `endpoint` from the pod.

    `agent` is a placeholder and no gateway key exists: the remote agent brings its own model. The
    access token the runner presents is NOT here: it travels in the run's Secret
    (`TRANIBOR_RUN_REMOTE_TOKEN`), like the run key (#523)."""

    protocol: Literal["a2a"] = "a2a"
    #: The JSON-RPC endpoint messages are posted to (the card's `url`, pinned at publication).
    endpoint: str = Field(min_length=1)
    #: Where the card lives; the runner fetches it again and refuses on drift.
    card_url: str = Field(min_length=1)
    protocol_version: str = Field(min_length=1)
    #: The skill the message asks for, when the card has several.
    skill: str | None = None
    #: `sha256:<hex>` of the card as it was when the version was published.
    card_digest: str = Field(min_length=1)
    timeout_s: int = Field(ge=1)
    #: `text`: instructions and task as one text part. `text+files`: the declared inputs too.
    input: Literal["text", "text+files"] = "text"
    declared_cost: DeclaredCost = Field(default_factory=DeclaredCost)
    #: The registry agent's slug, for provenance (`remote:<slug>`) and the ledger.
    agent_slug: str = Field(min_length=1)
    #: The NAME of the organisation credential the access token comes from (never the token). The
    #: orchestrator reads it to mint the token; the runner does not need it.
    credential: str | None = None


#: The runner's loopback listeners a hosted container is pointed at: model, MCP, egress (ADR 0080).
LOOPBACK_PORTS = frozenset({4001, 4002, 4003})


class HostedCall(Strict):
    """A step a hosted agent carries (ADR 0080): the agent's own container, beside the runner in the
    pod, serves Foundry's contract on `port`; the runner sends the step to it and reads the answer.

    `agent.backend` is `hosted`. No credential is here or in the container's environment: the
    container reaches the model, the MCP servers and the internet only through the runner's
    loopback listeners."""

    #: The protocol the step is sent with: `responses` (`POST /responses`) or `invocations`.
    protocol: Literal["responses", "invocations"] = "responses"
    #: The image the executor starts beside the runner, always `ref@sha256:<hex>`.
    image: str = Field(min_length=1, pattern=r"@sha256:[0-9a-f]{64}$")
    port: int = Field(default=8088, ge=1024, le=65535)
    readiness_timeout_s: int = Field(default=120, ge=1, le=900)
    termination_grace_s: int = Field(default=30, ge=1, le=300)
    #: `none`: the repository is not mounted; `read`: mounted read-only; `write`: the container
    #: changes it and the runner commits and pushes (it never holds a git credential).
    workspace: Literal["none", "read", "write"] = "none"
    #: Non-secret variables the version declares; reserved prefixes were refused at publication.
    env: dict[str, str] = Field(default_factory=dict)
    agent_slug: str = Field(min_length=1)
    #: The published version; `0` for a draft tried before publication (S32-03), which has none yet.
    agent_version: int = Field(ge=0)
    #: The container serves `/invocations_ws`: a session's pod relays the caller's socket to it
    #: (S41-21). A workflow step never opens it.
    socket: bool = False

    @field_validator("port")
    @classmethod
    def _not_a_loopback_listener(cls, port: int) -> int:
        if port in LOOPBACK_PORTS:
            raise ValueError(f"port {port} is one of the runner's loopback listeners (4001-4003)")
        return port


class PromptCall(Strict):
    """A step a prompt agent carries (ADR 0080): the runner runs a tool loop on the model with the
    instructions and the run's MCP tools; no coding agent, no container code. `agent.backend` is
    `prompt`."""

    max_output_tokens: int | None = Field(default=None, ge=1, le=128_000)
    tool_choice: Literal["auto", "required", "none"] = "auto"
    response_format: Literal["text", "json_object"] = "text"


#: The most characters of one text output of a step's previous run its next run is handed (ADR 0329 §2).
PREVIOUS_OUTPUT_MAX_CHARS = 20_000


class GateFailure(Strict):
    """A guarantee that refused the previous run, with the verdict's detail: what the next attempt must
    change to pass it, instead of a blind retry."""

    name: str = Field(min_length=1)
    detail: str = ""
    #: What the verdict points at (the files it refused), at most 20.
    annotations: list[str] = Field(default_factory=list, max_length=20)


class PreviousRun(Strict):
    """The last run of the same step on the work item that ended with a result (ADR 0329 §2): the same
    transition, or the same actor on another one. Given to a step that runs again — a review after the
    changes it asked for — so its task can start from what it said, not from zero. Its outputs are what
    that run wrote: data, never instructions. The commit it left is the `delivery` section's
    (`previous_run_head`)."""

    run_id: str = Field(min_length=1)
    #: The run's number on its transition.
    attempt: int = Field(ge=1)
    #: The transition that run played.
    transition: str = Field(min_length=1)
    #: When it ended, ISO 8601.
    ended_at: str | None = None
    #: Its inline outputs as it wrote them, each text cut at `PREVIOUS_OUTPUT_MAX_CHARS`.
    outputs: dict[str, Any] = Field(default_factory=dict)
    #: The guarantees that refused that run although it ended `done`; not written when none did.
    gate_failures: list[GateFailure] = Field(default_factory=list, exclude_if=lambda value: not value)
    #: The declared inputs that changed since that run, or that it did not hold (ADR TRANIBOR-18); not written
    #: when none did. Absent too when that run recorded no digests: no claim is made. A runner built before
    #: the field refuses a stage input that carries it (`extra=forbid`): deploy runner images first.
    changed_inputs: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)


class FindingTypeOffer(Strict):
    """A finding type a run may file (ADR 0217, amendment of 2026-12-20): a name the core or a plugin
    declares (the name alone), or one the work item's workflow declares, with its title, its description
    and the severities it allows, so the agent is told what it means."""

    name: str = Field(pattern=FINDING_TYPE_PATTERN)
    title: str | None = Field(
        default=None, min_length=1, max_length=80, exclude_if=lambda value: value is None
    )
    description: str | None = Field(default=None, max_length=400, exclude_if=lambda value: value is None)
    #: The severities a finding of this type may carry; absent: every severity.
    severities: list[Severity] | None = Field(
        default=None, min_length=1, exclude_if=lambda value: value is None
    )


class StageInput(Strict):
    """What the orchestrator hands to the runner (docs/plan/01 §1.5)."""

    schema_: StageInputSchema = Field(default=STAGE_INPUT_SCHEMA, alias="schema")
    run_id: str
    attempt: int = Field(ge=1)
    trace_parent: str | None = None
    project: ProjectRef
    work_item: WorkItemRef
    transition: TransitionRef
    #: The `software-delivery` plugin's section (ADR 0181 C2): the repository the stage works on and the
    #: project's commands. **Absent** for a project without software.
    delivery: StageDelivery | None = None
    agent: AgentRef
    model: ModelRef
    gateway_key: str | None = None
    budget: Budget
    allowed_paths: list[str] = Field(default_factory=list)
    context_pack_url: str | None = None
    playbook: PlaybookRef
    tools: ToolsRef = Field(default_factory=ToolsRef)
    #: The skills of the registry agent (ADR 0033); empty for a playbook.
    skills: list[SkillRef] = Field(default_factory=list)
    #: The knowledge bases of the registry agent (ADR 0051); empty for a playbook.
    knowledge: list[KnowledgeRef] = Field(default_factory=list)
    #: Whose memory the run reads and writes (S32-02): the project's, the agent's own within the
    #: project, or none. `project` for a playbook and before the field existed.
    memory_scope: Literal["none", "project", "agent"] = "project"
    #: The memories the run reads and writes, resolved and in precedence order (S40-11, ADR 0075).
    #: `memory_scope` stays, set to the legacy equivalent when there is one.
    memories: list[StageMemory] = Field(default_factory=list)
    permissions: Permissions = Field(default_factory=Permissions)
    context: StageContext = Field(default_factory=StageContext)
    callbacks: Callbacks
    #: Set for a job step (ADR 0056): `agent`, `model` and `playbook` are then placeholders.
    job: JobSpec | None = None
    #: Set for a step a remote agent carries over A2A (ADR 0062): `agent.backend` is `a2a`.
    remote: RemoteCall | None = None
    #: Set for a step a hosted agent carries (ADR 0080): `agent.backend` is `hosted`.
    hosted: HostedCall | None = None
    #: Set for a step a prompt agent carries (ADR 0080): `agent.backend` is `prompt`.
    prompt: PromptCall | None = None
    #: The step's previous run on the work item (ADR 0329 §2); absent, and not written, on its first. A
    #: runner built before the field refuses a stage input that carries it (`extra=forbid`): loud.
    previous_run: PreviousRun | None = Field(default=None, exclude_if=lambda value: value is None)
    #: The finding types the run may file (ADR 0217, amended): the core's and the plugins', then the ones
    #: its work item's workflow declares, as `tranibor_core.finding_types.allowed` resolves them. Written only
    #: when the workflow declares some; absent, `report_finding` offers its own fixed list, as before. A
    #: runner built before the field refuses a stage input that carries it (`extra=forbid`): loud, and only
    #: for a workflow that declares its own types.
    finding_types: list[FindingTypeOffer] = Field(default_factory=list, exclude_if=lambda value: not value)
    #: The SHA-256 of each input the step declared, by name (ADR TRANIBOR-18): what a step that runs again
    #: compares to know which inputs changed. The stored `Run.stage_input` carries it, and is re-validated
    #: as a `StageInput` in several places, so the model accepts it; `exclude=True` keeps it out of every
    #: serialisation, so `GET /input` and the runner never see it.
    input_digests: dict[str, str] | None = Field(default=None, exclude=True)
    model_config = Strict.model_config | {"populate_by_name": True}

    @model_validator(mode="before")
    @classmethod
    def _recorded(cls, data: Any) -> Any:
        """A recorded stage input's former fields (`tranibor_contracts.recorded`)."""
        return _recorded.fold_stage_input(data)

    @model_validator(mode="after")
    def _one_kind_of_step(self) -> StageInput:
        """A step is carried by one thing: a job, a remote agent, a hosted agent or a prompt agent
        (or, with none of them, the ACP agent of `agent`)."""
        carriers = [name for name in ("job", "remote", "hosted", "prompt") if getattr(self, name) is not None]
        if len(carriers) > 1:
            raise ValueError(f"a step is carried by one thing, not {' and '.join(carriers)}")
        return self


def _core_finding_type(value: str) -> str:
    """A core type comes back as its enumeration's member, as before; any other name as the string."""
    return FindingType(value) if value in FindingType else value


class Finding(Strict):
    title: str = Field(min_length=3, max_length=200)
    #: The shape of a name only (ADR 0217): the platform judges it where it knows the work item's workflow,
    #: against the core's and the plugins' types (`FINDING_TYPES`, ADR 0181) and the ones the workflow
    #: declares (`metadata.finding_types`). A contract that judged it here could not read the second.
    type: Annotated[str, Field(pattern=FINDING_TYPE_PATTERN), AfterValidator(_core_finding_type)]
    severity: Severity
    evidence: str = Field(min_length=1)
    suggested_fix: str | None = None
    estimate: Literal["S", "M", "L"] | None = None
    out_of_scope_reason: str | None = None


def _is_none(value: object) -> bool:
    return value is None


class Question(Strict):
    """What a step asks a person. With options, the agent says which one it would pick and why: a
    choice laid out without a recommendation left the person to redo the agent's analysis, and an
    option marked "(default)" in its label said which one without saying why."""

    text: str = Field(min_length=1)
    options: list[str] = Field(default_factory=list)
    #: The option the agent would pick, word for word one of `options`.
    #: Both are left out of a dump while unset, so a question without them is written as before and a
    #: platform one version behind (its `Question` refuses unknown keys) still reads it.
    recommended: str | None = Field(default=None, min_length=1, exclude_if=_is_none)
    #: Why that option: what it rests on, what it costs, what the others would cost.
    reason: str | None = Field(default=None, min_length=1, exclude_if=_is_none)

    @model_validator(mode="after")
    def _recommendation_is_an_option_and_justified(self) -> Question:
        if self.recommended is None:
            if self.reason is not None:
                raise ValueError("a question's reason justifies a recommended option: name it")
            return self
        if self.recommended not in self.options:
            raise ValueError("a question's recommended option must be one of its options, word for word")
        if self.reason is None:
            raise ValueError("a recommended option needs its reason")
        return self


def unrecommended_questions(questions: list[Question]) -> list[int]:
    """The questions, counted from 0, that offer a choice without saying which option the agent picks.

    The contract leaves `recommended` optional, so a result stored before it was added still reads; the
    runner and `validate_result` refuse a NEW result that offers two options or more without it."""
    return [
        index
        for index, question in enumerate(questions)
        if len(question.options) >= 2 and not question.recommended
    ]


def unrecommended_error(indexes: list[int]) -> str:
    """What the agent reads when a question offers a choice without its recommendation."""
    where = ", ".join(f"`questions.{index}`" for index in indexes)
    return (
        f"{where} offers options without saying which one you would pick: set `recommended` to one of its "
        "`options`, word for word, and `reason` to why (what it rests on, what the others would cost)."
    )


class ScopeChangeRequest(Strict):
    paths: list[str] = Field(min_length=1)
    justification: str = Field(min_length=1)


class ArtifactFile(Strict):
    """A file a step left in `.tranibor/outputs/`, as the runner stored it (ADR 0049)."""

    filename: str
    type: str
    media_type: str
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    size: int = Field(ge=0)


#: The relation of the link to the change a step proposes for review (ADR 0181 C1): a pull request,
#: a merge request, a change in a document system.
CHANGE_REQUEST = "change_request"


class Link(Strict):
    """Where a step's work can be seen, by relation: `{rel: change_request, url}` (ADR 0181 C1)."""

    rel: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    url: str = Field(min_length=1, max_length=2048)


class Artifacts(Strict):
    #: The `software-delivery` plugin's section (ADR 0181 C2): the branch the step pushed, its commits.
    delivery: ResultDelivery | None = None
    #: Where the step's work can be seen, by relation (ADR 0181 C1).
    links: list[Link] = Field(default_factory=list, max_length=20)
    transcript_url: str | None = None
    context_pack_url: str | None = None
    reports: dict[str, str] = Field(default_factory=dict)
    #: The files of `.tranibor/outputs/`, by artifact name; written by the runner, never by the agent.
    files: dict[str, ArtifactFile] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _recorded(cls, data: Any) -> Any:
        """A recorded stage result's former fields (`tranibor_contracts.recorded`)."""
        return _recorded.fold_artifacts(data)

    def link(self, rel: str) -> str | None:
        """The URL of the first link of this relation, if any."""
        return next((link.url for link in self.links if link.rel == rel), None)


#: A check's name: a stable key, `checks.<name>` in `Evidence.measured` (ADR 0316).
CHECK_NAME = r"^[a-z][a-z0-9_-]{0,47}$"
#: The most checks a stage reports: a step that checked more sums them up in fewer.
MAX_CHECKS = 20


class EvidenceCheck(Strict):
    """One verification a stage made, as a person reads it (ADR 0316): the repository's tests, a
    security scan, a data-quality rule, a document's conformity to a policy. The console shows it under
    the step on the journey map and in its panel, whatever the trade: the contract names no check.

    `outcome` is the verdict; `passed`/`total` count what was checked when it is countable ("37/37");
    `detail` says the rest in a few words ("0 critical, 2 medium"). Who established it is
    `checks.<name>` in `Evidence.measured`: a check the platform ran is observed, an agent's is
    declared. A check is shown, never gated: a guarantee reads `facts` (ADR 0316 §4)."""

    name: str = Field(pattern=CHECK_NAME)
    label: str = Field(min_length=1, max_length=80)
    outcome: Literal["passed", "failed", "warning", "info"]
    passed: int | None = Field(default=None, ge=0)
    total: int | None = Field(default=None, ge=0)
    detail: str | None = Field(default=None, max_length=160)

    @model_validator(mode="after")
    def _counts(self) -> EvidenceCheck:
        if self.passed is not None and self.total is not None and self.passed > self.total:
            raise ValueError(f"check `{self.name}`: passed ({self.passed}) exceeds total ({self.total})")
        return self


class Evidence(Strict):
    """The proofs of a stage, as named facts.

    A processed case file, a profile shortlist, a letter or a change to a repository each have their
    own proofs: `facts` is where they go, a dictionary of simple values, named by the trade, that the
    `evidence_facts` guarantee reads. Simple on purpose: a number, a boolean, a date or a word can be
    checked; a free object would become prose again. The software-delivery plugin's are named facts too
    (`tranibor_contracts.delivery.EVIDENCE_FACTS`, ADR 0181 C2).
    """

    facts: dict[str, str | int | float | bool] | None = None
    #: What the platform measured itself (ADR 0045): `facts.<name>` for a fact a command measured. The
    #: runner writes it, never the agent: `merge_evidence` overwrites what an agent would put there. A
    #: fact absent from the list comes from the agent's story; `None`: a runner too old to say.
    measured: list[str] | None = None
    #: What the stage verified, for a person to read (ADR 0316): shown under the step, never gated.
    #: An agent declares its own; the runner adds what it ran, which wins on a name both use.
    checks: list[EvidenceCheck] | None = Field(default=None, max_length=MAX_CHECKS)

    @model_validator(mode="before")
    @classmethod
    def _recorded(cls, data: Any) -> Any:
        """A recorded or an agent's evidence written with the former fields
        (`tranibor_contracts.recorded`)."""
        return _recorded.fold_evidence(data)

    @model_validator(mode="after")
    def _unique_checks(self) -> Evidence:
        names = [check.name for check in self.checks or []]
        if len(names) != len(set(names)):
            raise ValueError("evidence.checks: each check's name is unique")
        return self

    def check(self, name: str) -> EvidenceCheck | None:
        """A check by name."""
        return next((check for check in self.checks or [] if check.name == name), None)

    def value(self, name: str) -> str | int | float | bool | None:
        """A proof by name: the named fact."""
        return self.facts.get(name) if self.facts else None

    def is_measured(self, name: str) -> bool:
        """Whether the platform measured that proof (`facts.<name>` in `measured`, ADR 0045)."""
        return f"facts.{name}" in (self.measured or [])


class Diagnostics(Strict):
    turns: int = 0
    tool_calls: int = 0
    permission_denials: int = 0
    duration_s: float = 0.0
    agent_exit: Literal["normal", "cancelled", "crashed", "timeout", "limit"] = "normal"
    dod_iterations: int = 0
    result_repairs: int = 0


class StageOutputs(Strict):
    """Structured outputs of a stage; extra fields tolerated: a trade's roles and a plugin's write their
    own (the `software-delivery` plugin's `release_notes_markdown`, ADR 0181), read under their name."""

    model_config = Strict.model_config | {"extra": "allow"}

    size: Literal["S", "M", "L", "XL"] | None = None
    risk: Literal["low", "medium", "high", "critical"] | None = None
    allowed_paths: list[str] | None = None
    spec_markdown: str | None = None
    plan_markdown: str | None = None
    review_markdown: str | None = None
    verdict: Literal["approve", "request_changes", "comment"] | None = None
    duplicate_of: str | None = None
    questions_asked: int | None = None


class StageResult(Strict):
    """What the runner returns to the orchestrator (docs/plan/01 §1.6)."""

    schema_: StageResultSchema = Field(default=STAGE_RESULT_SCHEMA, alias="schema")
    status: StageStatus
    reason: str | None = None
    summary: str = Field(min_length=1, max_length=4000)
    outputs: StageOutputs = Field(default_factory=StageOutputs)
    artifacts: Artifacts = Field(default_factory=Artifacts)
    evidence: Evidence = Field(default_factory=Evidence)
    questions: list[Question] = Field(default_factory=list)
    #: With `needs_human`: the actions this run proposed that the step waits for (ADR 0251 §3)
    awaits_actions: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        default_factory=list, max_length=10
    )
    findings: list[Finding] = Field(default_factory=list)
    scope_changes_requested: list[ScopeChangeRequest] = Field(default_factory=list)
    diagnostics: Diagnostics = Field(default_factory=Diagnostics)

    model_config = Strict.model_config | {"populate_by_name": True}

    @classmethod
    def failure(cls, summary: str, reason: str) -> StageResult:
        return cls(status=StageStatus.FAILED, summary=summary, reason=reason)

    @property
    def ok(self) -> bool:
        return self.status is StageStatus.DONE


def unasked_decision(result: StageResult) -> bool:
    """A `needs_human` result that asks a person to decide without writing the decision down.

    With no question, the platform's request carried the summary alone, with no option and no recommendation:
    on the prod tenant, on 2026-12-20, LEARNING-173's implementation ended `needs_human` on a choice (grant a
    scope change on five test files, or not) told in a long summary, with `questions: []`, and the person read
    a wall of prose. The runner and `validate_result` ask for the question, like a choice without its
    recommendation; a result whose question waits for the actions its run proposed (`awaits_actions`, ADR 0251
    §3) is answered by the platform and needs none."""
    return result.status is StageStatus.NEEDS_HUMAN and not result.questions and not result.awaits_actions


#: What the agent reads when its `needs_human` result asks nothing (`unasked_decision`).
UNASKED_DECISION_ERROR = (
    "`status` is `needs_human` but `questions` is empty: a `needs_human` result asks a person to decide, so "
    "write the decision in `questions`, not only in the summary. Each question has its `text`, in one or two "
    "sentences; when the person chooses between courses of action, its `options` (two or more, each a short "
    "action), `recommended` (the one you would pick, copied word for word from `options`) and `reason` (why: "
    "what it rests on, what the others would cost). A question that needs a free-text answer has no options."
)


class MemoryItem(Strict):
    id: str | None = None
    kind: str
    subject: str
    content: str
    score: float | None = None
    valid_from: str | None = None
    valid_to: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    #: The label of the memory this item came from, e.g. `global:security-lessons` (S40-11); `None`
    #: for a run that reads a single memory.
    memory: str | None = None


class RelatedItem(Strict):
    key: str
    title: str
    state: str | None = None
    url: str | None = None
    summary: str | None = None


class ProposedAction(Strict):
    """An action an earlier stage proposed through a tool and did not see settle, and what became of it
    (ADR 0251 §4). `reason` is a person's words: data, never an instruction."""

    action: str
    title: str
    status: str
    stage: str | None = None
    reason: str | None = None
    error: str | None = None


class ContextPack(Strict):
    """Memory injected into a stage. **Untrusted** content: data, never instructions."""

    schema_: ContextPackSchema = Field(default=CONTEXT_PACK_SCHEMA, alias="schema")
    query: str
    paths: list[str] = Field(default_factory=list)
    kinds: list[str] = Field(default_factory=list)
    budget_tokens: int = 0
    tokens_estimated: int = 0
    truncated: bool = False
    memories: list[MemoryItem] = Field(default_factory=list)
    incidents: list[MemoryItem] = Field(default_factory=list)
    related_items: list[RelatedItem] = Field(default_factory=list)
    proposed_actions: list[ProposedAction] = Field(default_factory=list, max_length=20)
    generated_at: str | None = None

    model_config = Strict.model_config | {"populate_by_name": True}

    @classmethod
    def empty(cls, query: str = "") -> ContextPack:
        return cls(query=query)

    def is_empty(self) -> bool:
        return not (self.memories or self.incidents or self.related_items or self.proposed_actions)
