# SPDX-License-Identifier: Apache-2.0
"""Projets, provisioning, connecteurs, templates."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, Field, StringConstraints, field_validator, model_validator
from tranibor_contracts import ProjectConfig
from tranibor_core.plugins.profiles import PROFILE_NAME
from tranibor_core.subscription_credentials import refuse_in_values as refuse_subscription_in_values

from .base import DataClassName, Dto, PageMeta
from .org_groups import GROUP_SLUG_PATTERN

#: The longest note for Ask a project's owners may write, in characters (S63-66).
#: A group's slug in a connector's lists (ADR 0279).
GroupSlug = Annotated[str, Field(pattern=GROUP_SLUG_PATTERN)]

ASSISTANT_NOTES_MAX = 4000


class ProjectStats(Dto):
    active_work_items: int = 0
    cost_month_eur: float = 0.0
    budget_month_eur: float | None = None
    #: The share of the work items accepted without a rework loop (ADR 0181 C1).
    first_pass_acceptance_rate: float | None = None
    cycle_time_p50_hours: float | None = None


class ProjectDto(Dto):
    id: str
    slug: str
    org: str
    name: str
    template_ref: str | None = None
    status: str
    config: dict[str, Any]
    #: An opaque digest of the name and configuration, to send back as `base_revision` (S47-06).
    config_revision: str | None = None
    workflow_name: str | None = None
    policy_name: str | None = None
    stats: ProjectStats = Field(default_factory=ProjectStats)
    #: Only the project's own members open it (ADR 0372).
    confidential: bool = False
    #: The owners' notes for Ask (S63-66): markdown, at most 4000 characters; null when there are none.
    assistant_notes: str | None = None
    created_at: datetime
    updated_at: datetime


class ProjectPage(Dto):
    items: list[ProjectDto]
    meta: PageMeta


class ProjectCreate(Dto):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    name: str
    template_ref: str | None = None
    #: The workflow tickets go to when no routing rule picks one. It must be one the project has
    #: published and active once its template (or `default-request`) is in: the rule of
    #: `PUT /workflow-routing`. Absent, the template's default (S80-21).
    default_workflow: str | None = None
    config: ProjectConfig
    inputs: dict[str, Any] = Field(default_factory=dict)


class ProjectEraseRequest(Dto):
    """`POST /projects/{id}/erase` (ADR 0313): the project's slug, repeated, so no call erases by mistake."""

    confirm: str


class ProjectErasure(Dto):
    """What erasing a project removed, in numbers, and what it left outside the platform (ADR 0313)."""

    slug: str
    work_items: int = 0
    runs: int = 0
    #: The work items' own output rows whose files went (the copies people made went too).
    artifacts: int = 0
    #: Cost lines kept as the organisation's own: a month's spend does not drop.
    cost_lines_kept: int = 0
    #: Sealed values named `project/<slug>/…`.
    secrets: int = 0
    knowledge_grants: int = 0
    artifact_shares: int = 0
    event_rules_disabled: int = 0
    #: The connector instances reserved to the project, removed with it (ADR 0393).
    connectors: list[str] = Field(default_factory=list)
    #: What provisioning created outside the database and nothing erases: for whoever runs the platform.
    left_in_place: list[str] = Field(default_factory=list)


class ProjectUpdate(Dto):
    name: str | None = None
    config: ProjectConfig | None = None
    #: The `config_revision` the client read. When it is no longer current, the PATCH answers 409
    #: `stale_base` and writes nothing; absent, the last write wins (S47-06).
    base_revision: str | None = None
    #: Keep the project to its own members, or open it again (ADR 0372). Absent leaves it as it is.
    confidential: bool | None = None
    #: The notes for Ask (S63-66). Absent leaves them as they are; an empty or blank text clears them.
    assistant_notes: str | None = Field(default=None, max_length=ASSISTANT_NOTES_MAX)


class ProvisionRequest(Dto):
    inputs: dict[str, Any] = Field(default_factory=dict)
    dry_run: bool = False
    resume: bool = True


class ProvisionStep(Dto):
    name: str
    status: Literal["pending", "running", "succeeded", "failed", "skipped"] = "pending"
    message: str | None = None
    remediation: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None


class ProvisionStatus(Dto):
    project_id: str
    workflow_id: str | None = None
    status: Literal["pending", "running", "succeeded", "failed"] = "pending"
    current_step: str | None = None
    steps: list[ProvisionStep] = Field(default_factory=list)


class ConnectorSecretState(Dto):
    """What the console may know of one secret field: where it comes from and when it was last set,
    never its value (ADR 0058)."""

    field: str
    source: Literal["store", "reference"]
    #: only for `source == "reference"`: the reference itself (`env:NAME`) reveals nothing
    reference: str | None = None
    #: only for `source == "store"`: null when the sealed value is gone (a cleared secret)
    version: int | None = None
    rotated_at: datetime | None = None
    rotated_by: str | None = None


class SecretsRewrap(Dto):
    rewrapped: int


class SecretValue(Dto):
    """The body of a secret write: the value, typed once, never returned."""

    value: str = Field(min_length=1, max_length=16384, repr=False)


class ConnectorDto(Dto):
    id: str | None = None
    kind: str
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    secret_ref: str | None = None
    #: The secrets, field by field, as references (`env:NAME`), never their value (ADR 0034).
    secret_refs: dict[str, str] = Field(default_factory=dict)
    #: One entry per configured secret field: its source and last rotation (ADR 0058).
    secrets: list[ConnectorSecretState] = Field(default_factory=list)
    status: str = "unknown"
    last_check_at: datetime | None = None
    last_error: str | None = None

    @field_validator("secret_refs", mode="before")
    @classmethod
    def _without_references(cls, value: Any) -> Any:
        return value or {}


class ConnectorUpsert(Dto):
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    secret_ref: str | None = None
    secret_refs: dict[str, str] = Field(default_factory=dict)
    #: Secret values typed in the console, field -> value. Write-only: sealed in the database and
    #: replaced by a derived `store:` reference; never returned (ADR 0058).
    secret_values: dict[str, str] = Field(default_factory=dict, repr=False)

    @model_validator(mode="after")
    def _no_subscription_credential(self) -> Self:
        """A person's model subscription is never a connector's (ADR 0264), in a field or a secret."""
        refuse_subscription_in_values(
            [self.config, self.secret_refs, self.secret_values], where="this connector's configuration"
        )
        return self


class ConnectorCheck(Dto):
    name: str
    ok: bool
    detail: str | None = None


class ConnectorTestResult(Dto):
    ok: bool
    checks: list[ConnectorCheck] = Field(default_factory=list)


class ConnectorType(Dto):
    kind: str
    type: str
    display: str
    available: bool = True
    config_schema: dict[str, Any] = Field(default_factory=dict)
    #: What the type can do (ADR 0034): `tracker`, `scm`, `identity`, `mcp`...
    capabilities: list[str] = Field(default_factory=list)
    #: The configuration keys that are secrets: they are written in `secret_refs`.
    secret_fields: list[str] = Field(default_factory=list)
    #: The secret fields that take several keys, one per slot (`api_key.2` …, ADR 0089).
    pooled_fields: list[str] = Field(default_factory=list)


class ProjectRequirement(Dto):
    """A capability that the project's workflows require, and why (ADR 0034)."""

    capability: str
    reasons: list[str] = Field(default_factory=list)
    #: the configured connector that covers it
    connector: ConnectorDto | None = None
    #: otherwise, the type the platform takes by default
    default_type: str | None = None


class TemplateSummary(Dto):
    name: str
    version: str
    display: str
    description: str | None = None
    repo_url: str | None = None
    is_published: bool = False


class TemplateDetail(TemplateSummary):
    manifest: dict[str, Any] = Field(default_factory=dict)


class TemplateUpsert(Dto):
    manifest: dict[str, Any]
    repo_url: str | None = None
    is_published: bool = False


# ───────────── organisation connectors and policy per operation (ADR 0034) ─────────────

OperationPolicy = Literal["allowed", "approval", "forbidden"]
#: An argument the platform fills, never the agent: the list a plugin server's operation declares
#: (`plugin-server.schema.json`), and the one an organisation's rule states for a discovered tool.
PlatformArgument = Literal["action_key", "work_item_key"]


class HeldDefinition(Dto):
    """A tool's definition its server changed to, held until a person reopens the operation (ADR 0254 §3)."""

    #: what a reopening names in `definition_digest` to accept it
    definition_digest: str
    #: the held definition: `inputSchema`, `description`, `title`, `annotations`
    definition: dict[str, Any]
    #: what comes into force when it is accepted, unless a person set them (ADR 0253 §2)
    access: Literal["read", "write"]
    effects: list[str] = Field(default_factory=list)
    #: the parts that differ from the definition in force (`inputSchema`, `description`, `title`,
    #: `annotations`, `access`, `effects`)
    changed: list[str] = Field(default_factory=list)
    #: the arguments the operation's constraint names that the held schema no longer declares: reopening is
    #: refused until the constraint is changed
    orphaned_arguments: list[str] = Field(default_factory=list)


class OperationDto(Dto):
    name: str
    access: str
    policy: str
    #: the project groups entitled to it; none: every project of the organisation
    groups: list[str] = Field(default_factory=list)
    price_usd: float | None = None
    schema_digest: str | None = None
    input_schema: dict[str, Any] | None = None
    description: str | None = None
    #: the identity-provider group whose members approve the actions it proposes (ADR 0052)
    approver_group: str | None = None
    #: the most one result may weigh when it reaches the agent; none: the platform's default (S40-17)
    result_max_bytes: int | None = None
    #: a JSON Schema every call's arguments must also satisfy, whichever agent calls; `{project}` is the
    #: run's project slug (S60-06, ADR 0128)
    arguments: dict[str, Any] | None = None
    #: a JSON Schema a call's arguments are tested against: a call that matches needs a person (ADR 0250)
    approval_when: dict[str, Any] | None = None
    #: the arguments the organisation's rule says the platform fills, for a discovered tool; listing
    #: `action_key` for a write through an outpost says it takes the idempotency key (ADR 0149 §6)
    platform_arguments: list[PlatformArgument] = Field(default_factory=list)
    #: an in-doubt outcome is accepted for this write through an outpost, explicitly (ADR 0149 §6)
    in_doubt_accepted: bool = False
    #: what the write does beyond `access` (ADR 0253)
    effects: list[str] = Field(default_factory=list)
    #: what the server's annotations said at the last discovery: a suggestion, never a decision (ADR 0253 §3)
    hinted_access: str | None = None
    hinted_effects: list[str] = Field(default_factory=list)
    #: a person set `access` and `effects`; a discovery never overwrites them (ADR 0253 §2)
    access_set_by_person: bool = False
    #: the class of data this operation serves when it differs from its connector's, as the administrator
    #: set it (ADR 0351); null: its connector's applies
    data_class: DataClassName | None = None
    #: the class the server declares for this operation; read only, `data_class` wins
    data_class_declared: DataClassName | None = None
    #: the digest of the tool's whole definition in force (ADR 0254 §1); none until its next discovery
    definition_digest: str | None = None
    #: the definition in force: `inputSchema`, `description`, `title`, `annotations` (ADR 0254 §1)
    definition: dict[str, Any] | None = None
    #: what the server changed the tool to, held until a person reopens it (ADR 0254 §3)
    pending_definition: HeldDefinition | None = None
    #: the seconds a plugin server's operation declares one call may take (#2501); none: the platform's 30
    timeout_s: int | None = None

    @field_validator("platform_arguments", "effects", "hinted_effects", mode="before")
    @classmethod
    def _none_stated(cls, value: Any) -> Any:
        return value or []


class MemberSecretFieldSpec(Dto):
    """A secret a plugin server asks of each member (`member_secret_fields`, ADR 0278)."""

    name: str
    title: str
    description: str | None = None
    #: The server answers no call without it (ADR 0334 §10): the person's mode `member_secret`.
    required: bool = False


class OrgConnectorServer(Dto):
    """What the console needs to configure a plugin's server (ADR 0096, contract-change S43-08)."""

    plugin: str
    version: str
    server: str
    config_schema: dict[str, Any] = Field(default_factory=dict)
    secret_fields: list[str] = Field(default_factory=list)
    member_secret_fields: list[MemberSecretFieldSpec] = Field(default_factory=list)


#: How the platform signs in to a connector (OR-1204-22): `none`; a `token` it holds (Bearer or a named
#: header); `basic`; `oauth_client_credentials` (a short-lived token it fetches as a service);
#: `oauth_per_person` (each person's own sign-in, ADR 0261); `identity_exchange` (each person's identity,
#: exchanged at the identity provider, ADR 0135); `gateway` (the organisation's MCP gateway holds the
#: credential, ADR 0105); `outpost` (the outpost does, ADR 0149); `platform` (a plugin's server, which the
#: platform runs and signs in to itself, ADR 0096).
ConnectorAuthMode = Literal[
    "none",
    "token",
    "basic",
    "oauth_client_credentials",
    "oauth_per_person",
    "identity_exchange",
    "gateway",
    "outpost",
    "platform",
]

#: The longest description of an installed connector: one or two sentences.
DESCRIPTION_MAX = 500
#: The longest name people read of a connector (ADR 0292).
TITLE_MAX = 80


def _web_address(value: str | None) -> str | None:
    """A link people follow: `http` or `https` with a host; an empty text stays empty (it clears the link)."""
    text = (value or "").strip()
    if not text:
        return value if value is None else ""
    parsed = urlsplit(text)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(
            "a web address starts with `https://` (or `http://`), names a host and no credential"
        )
    return text


WebAddress = Annotated[str, Field(max_length=500), AfterValidator(_web_address)]


#: `<plugin>/<name>@<version>`, as a plugin's server writes what it `implements`.
ProfileRef = Annotated[str, StringConstraints(pattern=PROFILE_NAME.pattern)]


class ConnectorProfile(Dto):
    """A profile a remote MCP connector is said to implement (ADR 0387)."""

    profile: str
    #: why it is not implemented; empty when it is
    problems: list[str] = Field(default_factory=list)


class OrgConnectorDto(Dto):
    name: str
    kind: str
    type: str
    config: dict[str, Any] = Field(default_factory=dict)
    secret_refs: dict[str, str] = Field(default_factory=dict)
    secrets: list[ConnectorSecretState] = Field(default_factory=list)
    status: str = "unknown"
    last_check_at: datetime | None = None
    last_error: str | None = None
    created_by: str | None = None
    catalogue_entry: str | None = None
    operations: list[OperationDto] = Field(default_factory=list)
    availability: Literal["all_projects", "selected_projects"] = "all_projects"
    #: the projects it is on for, among those the caller sees; empty with `all_projects`
    enabled_projects: list[str] = Field(default_factory=list)
    #: the id of the only project it serves (ADR 0393), and the name that project's workflows use for it
    exclusive_project: str | None = None
    serves_as: str | None = None
    #: whether its members' spaces reach it (ADR 0348 §6): `available_in_spaces`, or on for all projects
    available_in_spaces: bool = False
    #: the plugin server it runs: its configuration is the server's schema, not the `mcp` type's
    server: OrgConnectorServer | None = None
    #: the profiles a remote `mcp` connector is said to implement, each proven or not (ADR 0387)
    profiles: list[ConnectorProfile] = Field(default_factory=list)
    #: what it is for, in one sentence (OR-1204-22): the organisation's own, else the plugin's or the server's
    description: str | None = None
    #: where `description` comes from; `None` when there is none
    description_source: Literal["organisation", "plugin", "server"] | None = None
    #: the name people read (ADR 0292): the organisation's own, else its server's title, else `name`
    title: str = ""
    title_source: Literal["organisation", "server", "name"] = "name"
    #: where people open the application behind it (ADR 0292): the organisation's own, else its server's
    website_url: str | None = None
    website_url_source: Literal["organisation", "server"] | None = None
    #: when it was declared or installed (`created_by` says by whom)
    created_at: datetime | None = None
    #: its operations (an MCP server's tools), counted even when the list leaves them out (`summary`)
    operation_count: int = 0
    #: the version its server announced at its last discovery, else its plugin's version
    version: str | None = None
    #: the address the platform calls it at, when it has one (an MCP server's endpoint)
    url: str | None = None
    #: how the platform signs in to it, read from its declaration (OR-1204-22)
    auth_mode: ConnectorAuthMode = "none"
    #: the groups whose members may configure it besides the administrator (ADR 0279)
    manager_groups: list[str] = Field(default_factory=list)
    #: the groups whose members may use its tools; empty: everyone (ADR 0279)
    user_groups: list[str] = Field(default_factory=list)
    #: the class of data it serves, as the administrator set it (ADR 0351); null: not set
    data_class: DataClassName | None = None
    #: the class its plugin's server declares; read only, the administrator's value wins
    data_class_declared: DataClassName | None = None

    @field_validator("secret_refs", mode="before")
    @classmethod
    def _without_references(cls, value: Any) -> Any:
        return value or {}

    @field_validator("title", mode="before")
    @classmethod
    def _without_title(cls, value: Any) -> Any:
        return value or ""


class OrgConnectorCreate(Dto):
    name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,62}$")
    type: str
    #: the capability; by default the type's, if it declares only one kind
    kind: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    secret_refs: dict[str, str] = Field(default_factory=dict)
    #: Secret values typed in the console, field -> value: write-only (ADR 0058).
    secret_values: dict[str, str] = Field(default_factory=dict, repr=False)
    availability: Literal["all_projects", "selected_projects"] = "all_projects"
    #: what it is for, in one sentence (OR-1204-22)
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    #: the name people read (ADR 0292); without it, its server's title or `name`
    title: str | None = Field(default=None, max_length=TITLE_MAX)
    #: where people open the application behind it (ADR 0292); without it, its server's `websiteUrl`
    website_url: WebAddress | None = None
    #: Open the connector's hosts in the organisation's egress allowlist in the same call (S39-22):
    #: without it a missing host is a 409 `egress_required`. Needs `tools:grant`.
    allow_egress: bool = False

    @model_validator(mode="after")
    def _no_subscription_credential(self) -> Self:
        """A person's model subscription is never a connector's (ADR 0264), in a field or a secret."""
        refuse_subscription_in_values(
            [self.config, self.secret_refs, self.secret_values], where="this connector's configuration"
        )
        return self


class OrgConnectorUpdate(Dto):
    """Edit a declared connector. Absent: unchanged. `secret_refs` and `secret_values` MERGE into
    what is there; a stored secret is cleared with its own DELETE."""

    config: dict[str, Any] | None = None
    secret_refs: dict[str, str] | None = None
    secret_values: dict[str, str] | None = Field(default=None, repr=False)
    #: the organisation's administrator only (ADR 0074)
    availability: Literal["all_projects", "selected_projects"] | None = None
    #: what it is for, in one sentence (OR-1204-22); an empty text clears it
    description: str | None = Field(default=None, max_length=DESCRIPTION_MAX)
    #: the name people read (ADR 0292); an empty text clears it, and its server's title or `name` shows
    title: str | None = Field(default=None, max_length=TITLE_MAX)
    #: where people open the application behind it (ADR 0292); an empty text clears it
    website_url: WebAddress | None = None
    allow_egress: bool = False
    #: the groups whose members may configure it; the organisation's administrator only (ADR 0279)
    manager_groups: list[GroupSlug] | None = None
    #: the groups whose members may use its tools, `[]` for everyone; administrator only (ADR 0279)
    user_groups: list[GroupSlug] | None = None
    #: the class of data it serves; the organisation's administrator only; null clears it (ADR 0351)
    data_class: DataClassName | None = None
    #: whether its members' spaces reach it (ADR 0348 §6); administrator only; null: unchanged
    available_in_spaces: bool | None = None
    #: the profiles this remote MCP server implements, replacing the list; administrator only (ADR 0387)
    implements: list[ProfileRef] | None = Field(default=None, max_length=16)

    @model_validator(mode="after")
    def _no_subscription_credential(self) -> Self:
        """A person's model subscription is never a connector's (ADR 0264), in a field or a secret."""
        refuse_subscription_in_values(
            [self.config, self.secret_refs, self.secret_values], where="this connector's configuration"
        )
        return self


class OrgConnectorPage(Dto):
    """One page of the organisation's connectors, by name (ADR 0206)."""

    items: list[OrgConnectorDto]
    meta: PageMeta


class ProjectOrgConnectorDto(Dto):
    """An organisation connector, as a project sees it: is it on here, may the caller switch it."""

    name: str
    kind: str
    type: str
    availability: Literal["all_projects", "selected_projects"]
    enabled: bool
    can_toggle: bool
    cannot_reason: str | None = None


class ProjectOrgConnectorPage(Dto):
    """One page of the organisation's connectors as a project sees them, by name (ADR 0206)."""

    items: list[ProjectOrgConnectorDto]
    meta: PageMeta


#: What a write does beyond `access` (ADR 0253).
OperationEffect = Literal["destructive", "external", "exports_data"]


def _not_after_person(value: Any) -> Any:
    """The contract declares `after_person` before anything honours it: refused until S112-66 serves it."""
    if value == "after_person":
        raise ValueError("the policy `after_person` is not served yet (S112-66)")
    return value


class OperationPatch(Dto):
    policy: OperationPolicy | None = None
    #: The organisation's classification of what the operation does (ADR 0253 §2): a plugin's or a type's
    #: declaration is a floor; a write turned into a read asks for a fresh authentication. Absent leaves it.
    access: Literal["read", "write"] | None = None
    #: null or empty (sent) clears the effects the organisation added; a declared effect stays
    effects: list[OperationEffect] | None = None
    #: the held definition a reopening accepts, by its digest (ADR 0254 §3); required to reopen an operation
    #: whose server changed the tool, refused (409) when it names another
    definition_digest: str | None = Field(default=None, max_length=80)
    groups: list[str] | None = None
    price_usd: float | None = Field(default=None, ge=0)
    #: null (sent) clears it; absent leaves it
    approver_group: str | None = Field(default=None, min_length=1, max_length=200)
    #: null (sent) clears it; absent leaves it; above the platform's ceiling is refused (S40-17)
    result_max_bytes: int | None = Field(default=None, ge=1024)
    #: null (sent) clears it; absent leaves it; refused when it is not a schema the platform reads or
    #: names an argument the operation does not have (S60-06, ADR 0128)
    arguments: dict[str, Any] | None = None
    #: null (sent) clears it; absent leaves it; refused when it is not a schema the platform reads, names an
    #: argument the operation does not have, or the operation's policy already needs a person (ADR 0250 §6)
    approval_when: dict[str, Any] | None = None
    #: null or empty (sent) clears them; absent leaves them (S65-14, ADR 0149 §6)
    platform_arguments: list[PlatformArgument] | None = None
    #: null or false (sent) withdraws it; absent leaves it (S65-14, ADR 0149 §6)
    in_doubt_accepted: bool | None = None
    #: the class of data this operation serves; null (sent) clears it and its connector's applies (ADR 0351)
    data_class: DataClassName | None = None

    _policy_served = field_validator("policy", mode="before")(_not_after_person)

    @field_validator("platform_arguments")
    @classmethod
    def _each_once(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and len(set(value)) != len(value):
            raise ValueError("a platform argument is listed once")
        return value


class ProjectOperationDto(Dto):
    connector: str
    operation: str
    access: str
    org_policy: str
    project_policy: str | None = None
    effective_policy: str
    description: str | None = None
    #: what the organisation binds of the call's arguments, and what this project binds on top (S60-06)
    org_arguments: dict[str, Any] | None = None
    project_arguments: dict[str, Any] | None = None
    #: when a call needs a person: the organisation's condition, and what this project adds (ADR 0250)
    org_approval_when: dict[str, Any] | None = None
    project_approval_when: dict[str, Any] | None = None


class ProjectOperationPage(Dto):
    """One page of the operations open to a project, by connector then operation (ADR 0206)."""

    items: list[ProjectOperationDto]
    meta: PageMeta


class ProjectOperationPut(Dto):
    policy: OperationPolicy
    #: binds the call's arguments on top of the organisation's; absent clears (S60-06, ADR 0128)
    arguments: dict[str, Any] | None = None
    #: when a call of this project needs a person, on top of the organisation's condition; absent clears
    #: (ADR 0250). Refused with a policy that already needs a person or refuses the call.
    approval_when: dict[str, Any] | None = None

    _policy_served = field_validator("policy", mode="before")(_not_after_person)


class ConnectorDiscovery(Dto):
    """What discovery changed (ADR 0034): a new tool is born closed, a schema that drifts
    closes the operation again, a tool the server removed is removed here too."""

    added: list[str] = Field(default_factory=list)
    changed: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    unchanged: int = 0
