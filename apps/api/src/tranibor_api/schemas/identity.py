# SPDX-License-Identifier: Apache-2.0
"""Who calls: members, organisations, API tokens."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field, model_validator
from tranibor_contracts import Role
from tranibor_contracts.outpost import FINGERPRINT_PATTERN
from tranibor_core.agent_completeness import OrgCompleteAgents
from tranibor_core.app_settings import AppPages
from tranibor_core.artifact_pages import ArtifactPages
from tranibor_core.artifact_records_setting import ArtifactRecords
from tranibor_core.artifact_sharing import ArtifactSharing
from tranibor_core.automations_setting import Automations
from tranibor_core.code_sessions_setting import CodeSessions
from tranibor_core.project_creation import ProjectCreation
from tranibor_core.project_subscriptions_switch import OrgProjectSubscriptions
from tranibor_core.start_workflows import StartWorkflows
from tranibor_core.tool_scripts_switch import OrgToolScripts

from .base import Dto, PageMeta


class MembershipDto(Dto):
    user_id: str | None = None
    email: str | None = None
    org: str
    project_slug: str | None = None
    role: Role
    #: Who the person is, as their identity provider last said (ADR 0162): on the members' list (OR-1204-14).
    display_name: str | None = None
    given_name: str | None = None
    family_name: str | None = None
    #: For a caller who manages the organisation's members only, as on a member's profile (ADR 0162):
    #: their last sign-in, and whether they ever signed in (`false`: an invitation not used yet). `None`
    #: for anyone else.
    last_login_at: datetime | None = None
    active: bool | None = None


class MembershipPage(Dto):
    """One page of memberships, ordered by e-mail then id (ADR 0206)."""

    items: list[MembershipDto]
    meta: PageMeta


class MeDto(Dto):
    id: str
    email: str
    display_name: str
    oidc_sub: str | None = None
    last_login_at: datetime | None = None
    #: What the identity provider says of the person, as of their last sign-in (ADR 0162).
    given_name: str | None = None
    family_name: str | None = None
    job_title: str | None = None
    department: str | None = None
    #: Their photo, same-origin (`GET /users/{id}/avatar`); `None` without one.
    avatar_url: str | None = None
    #: The Git identity the person declared (ADR TRANIBOR-3): what a `Signed-off-by` line carries when
    #: they approve a merge. Never the account's e-mail address: `None` until they declare it.
    git_name: str | None = None
    git_email: str | None = None
    git_identity_declared_at: datetime | None = None
    memberships: list[MembershipDto] = Field(default_factory=list)


class GitIdentityDto(Dto):
    """The Git identity a person declared (ADR TRANIBOR-3); all `None` when they declared none."""

    git_name: str | None = None
    git_email: str | None = None
    git_identity_declared_at: datetime | None = None


class GitIdentityPut(Dto):
    """`PUT /me/git-identity`: the name and e-mail address the caller certifies their approvals under, or both
    `null` to clear it. Validated by the service (400), so that the refusal names what is wrong."""

    git_name: str | None = None
    git_email: str | None = None


#: A token's scopes (ADR 0030). `*` opens the REST API and the CLI; `mcp:read` and `mcp:write`
#: open only the MCP door, and a token that carries them is refused by the REST API.
#: `a2a` opens only the A2A door (ADR 0078).
TokenScope = Literal["*", "mcp:read", "mcp:write", "mcp:admin", "a2a"]


def _whole_api() -> list[TokenScope]:
    return ["*"]


class ApiTokenCreate(Dto):
    name: str = Field(min_length=1, max_length=128)
    #: No expiry when absent, but saying "never" is a choice, not an oversight.
    expires_in_days: int | None = Field(default=90, ge=1, le=3650)
    scopes: list[TokenScope] = Field(default_factory=_whole_api, min_length=1)
    #: `org:slug`: bounds an MCP token to a single project.
    project: str | None = None


class ApiTokenDto(Dto):
    id: str
    name: str
    created_at: datetime
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    scopes: list[TokenScope] = Field(default_factory=_whole_api)
    project: str | None = None
    last_client: str | None = None


class MachineAccountCreate(Dto):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    display_name: str | None = Field(default=None, max_length=200)
    writes_per_day: int = Field(default=500, ge=1, le=10_000)


class MachineTokenCreate(Dto):
    name: str = Field(min_length=1, max_length=128)
    expires_in_days: int = Field(default=90, ge=1, le=365)


class MachineAccountDto(Dto):
    slug: str
    display_name: str
    address: str
    writes_per_day: int
    created_by: str | None = None
    created_at: datetime
    tokens: list[ApiTokenDto] = Field(default_factory=list)


class ApiTokenPage(Dto):
    """One page of the caller's API tokens, newest first (ADR 0206)."""

    items: list[ApiTokenDto]
    meta: PageMeta


class MachineAccountPage(Dto):
    """One page of a project's machine accounts, by slug (ADR 0206)."""

    items: list[MachineAccountDto]
    meta: PageMeta


class BrowserSessionDto(Dto):
    """One of the caller's browser sessions that still holds (ADR 0130)."""

    id: str
    #: How it was opened: `oidc`, `saml`, `dev`...
    channel: str
    #: What holds it (ADR 0154 §6): the console's cookie, `tranibor login`, an editor extension, or a personal
    #: runner's daemon enrolling through the device flow (ADR 0248 §10).
    kind: Literal["browser", "cli", "editor", "runner"] = "browser"
    created_at: datetime
    expires_at: datetime
    last_seen_at: datetime | None = None
    #: What a developer surface called itself, the sign-in's authentication time and its inactivity limit.
    client_name: str | None = None
    auth_time: datetime | None = None
    idle_expires_at: datetime | None = None
    #: The `User-Agent` and the client address of its last request.
    user_agent: str | None = None
    ip: str | None = None
    #: The session this request came with.
    current: bool = False


class EndedSessionsDto(Dto):
    #: How many recorded sessions were ended.
    ended: int


class ApiTokenCreated(ApiTokenDto):
    #: The token in clear, returned ONCE. It is never stored.
    token: str


class MembershipUpsert(Dto):
    email: str
    role: Role
    project_slug: str | None = None


class BrowserSessionPage(Dto):
    """One page of the caller's sessions that still hold, the most recently active first (ADR 0206)."""

    items: list[BrowserSessionDto]
    meta: PageMeta


#: The languages the console's catalogue holds (ADR 0241).
ConsoleLanguage = Literal["en", "fr"]


class OrgDto(Dto):
    slug: str
    name: str
    role: Role | None = None
    #: The currency the console shows spend in (S29-03, decision D4, ADR 0214): an organisation setting,
    #: EUR by default, any ISO 4217 code. The ledger stays in USD (and EUR); another code is USD converted
    #: at `fx_rate`, the organisation's own declaration.
    currency: str = Field(default="EUR", pattern=r"^[A-Z]{3}$")
    #: Units of `currency` per 1 USD, as declared; `None` for EUR and USD, which need none.
    fx_rate: float | None = Field(default=None, gt=0)
    #: The UTC date the rate was set.
    fx_rate_set_on: date | None = None
    #: The slugs the organisation had: they still resolve to it (ADR 0090).
    aliases: list[str] = Field(default_factory=list)
    #: Whether the organisation's runs may be offered tool scripts (S57-05b, ADR 0122 §6): `enabled`,
    #: `disabled`, or `None` to follow the deployment's default. Its administrator changes it.
    tool_scripts: OrgToolScripts | None = None
    #: Whether a new version of an internal agent must inherit nothing from its project (S60-05,
    #: ADR 0127 §8): `required`, or `None`. Its administrator changes it.
    complete_agents: OrgCompleteAgents | None = None
    #: Who a discussion may propose to start a workflow for (S63-60, ADR 0158 amended): `person` (the
    #: default) lets it propose any workflow its person may start; `bound` only through a bound need.
    start_workflows: StartWorkflows = "person"
    #: The language its console speaks to a person who chose none (ADR 0241): `en` or `fr`; `None`
    #: follows each person's browser. A person's own choice always wins.
    language: ConsoleLanguage | None = None
    #: How often its connectors are discovered again without a person, in seconds, when it chose longer than
    #: the deployment (ADR 0254 §4); `None` follows the deployment. Its administrator changes it.
    connector_discovery_interval_s: int | None = None
    #: The projects a person's own AI subscription may serve their runs in (ADR 0303 §3); `None`: none, their
    #: personal space only. Its administrator changes it.
    project_subscriptions: OrgProjectSubscriptions | None = None
    #: What its members may share of their artifacts (S95-05, ADR 0295 §10): `all` (the default),
    #: `not_restricted` (never a revision written after a restricted read) or `off`. Its administrator
    #: changes it.
    artifacts_sharing: ArtifactSharing = "all"
    #: Which pages and diagrams a model wrote run in the console, where the deployment declares a content
    #: origin (S95-15, ADR 0301 points 2 and 11): `not_sourced` (the default: those written from no source
    #: outside the discussion), `all` or `off`. Its administrator changes it.
    artifacts_pages: ArtifactPages = "not_sourced"
    #: Whether the people of its apps may open an app's own page (ADR 0391-0396): `on` (the default) or
    #: `off`. Its administrator changes it.
    app_pages: AppPages = "on"
    #: The model that writes down what a person of an app says; `None`: none. Its administrator changes it.
    apps_transcription_model: str | None = None
    #: Whether a page reaches the records its manifest declares, through the console (S97-09e, ADR 0314 §6):
    #: `off` (the default) or `on`. A page that runs can still send out what it holds by WebRTC, which no
    #: browser blocks (ADR 0301 finding 5). Its administrator changes it.
    artifacts_records: ArtifactRecords = "off"
    #: Whether its members' recipes may name tools, the operations their script calls through the tool bridge
    #: (S102-10, ADR 0334 §8): `off` (the default: a make, a run again or a schedule naming tools is refused,
    #: 403 `automations_off`) or `on`. Its administrator changes it.
    automations: Automations = "off"
    #: Whether a person may open a code session on its projects (ADR 0344, S104-01): `off` (the default) or
    #: `on`. Its administrator changes it; the router writes it (S104-02).
    code_sessions: CodeSessions = "off"
    #: The cap of the model key a code session mints, in USD (ADR 0344).
    code_session_budget_usd: float = Field(default=20, gt=0, le=500)
    #: How long a code session lasts at most, in hours (ADR 0344).
    code_session_max_hours: int = Field(default=8, ge=1, le=12)
    #: Who creates a project (ADR 0382): `admins` (the default) or `members`, every person of the
    #: organisation, who owns what they create. Its administrator changes it.
    project_creation: ProjectCreation = "admins"
    #: Whether a member installs an app with their own account (ADR 0401): `on` (the default) or `off`, which
    #: also stops the installed ones. Its administrator changes it.
    personal_apps: Literal["on", "off"] = "on"
    #: Who turns an organisation connector on for a project (ADR 0393): its owners and the administrators
    #: (`owners`, the default), or the administrators only. Its administrator changes it.
    connectors_enabling: Literal["owners", "administrators"] = "owners"
    #: How many writes a person may make a day through the MCP and A2A doors, all their clients together
    #: (ADR 0030). Its administrator changes it; a machine account has its own (ADR 0131).
    mcp_writes_per_day: int = Field(default=500, ge=1, le=10_000)


class OrgPage(Dto):
    """One page of the caller's organisations, by slug (ADR 0206)."""

    items: list[OrgDto]
    meta: PageMeta


class OrgCreate(Dto):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    name: str = Field(min_length=1, max_length=200)


class OrgUpdate(Dto):
    """What changes on an organisation: its name, its slug, its currency, its tool scripts."""

    slug: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    #: Units of `currency` per 1 USD; the server stamps the date. Only with a currency that is not EUR or USD.
    fx_rate: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    #: Absent: unchanged. `enabled` or `disabled`: the organisation's choice. `null`: back to the
    #: deployment's default (S57-05b) — unlike the other fields, where `null` changes nothing.
    tool_scripts: OrgToolScripts | None = None
    #: Absent: unchanged. `required`: new versions must be complete (ADR 0127). `null`: no longer required.
    complete_agents: OrgCompleteAgents | None = None
    #: Absent: unchanged. `person` or `bound`: the organisation's choice. `null`: back to the default
    #: (`person`), like `tool_scripts`.
    start_workflows: StartWorkflows | None = None
    #: Absent: unchanged. `en` or `fr`: the console's language for a person who chose none (ADR 0241).
    #: `null`: back to each person's browser, like `tool_scripts`.
    language: ConsoleLanguage | None = None
    #: Absent: unchanged. Seconds, at least 900: how often its connectors are discovered again (ADR 0254
    #: §4); shorter than the deployment's interval changes nothing, the deployment's holds. `null`: back to
    #: the deployment's.
    connector_discovery_interval_s: int | None = Field(default=None, ge=900)
    #: Absent: unchanged. `unmasked_projects` or `every_project`: the organisation's choice. `null`: none.
    project_subscriptions: OrgProjectSubscriptions | None = None
    #: Absent: unchanged. `all`, `not_restricted` or `off`: the organisation's choice (ADR 0295 §10).
    #: `null`: back to the default (`all`), like `tool_scripts`.
    artifacts_sharing: ArtifactSharing | None = None
    #: Absent: unchanged. `all`, `not_sourced` or `off`: which pages run (ADR 0301 point 11). `null`: back
    #: to the default (`not_sourced`), like `tool_scripts`.
    artifacts_pages: ArtifactPages | None = None
    #: Absent: unchanged. `on` or `off`: whether an app's own page opens. `null`: back to the default (`on`).
    app_pages: AppPages | None = None
    #: Absent: unchanged. The model that writes down what a person of an app says. `null`: none.
    apps_transcription_model: str | None = Field(default=None, min_length=1, max_length=200)
    #: Absent: unchanged. `on` or `off`: whether a page reaches its records (ADR 0314 §6). `null`: back to
    #: the default (`off`), like `tool_scripts`.
    artifacts_records: ArtifactRecords | None = None
    #: Absent: unchanged. `on` or `off`: whether a recipe may name tools (ADR 0334 §8). `null`: back to the
    #: default (`off`), like `tool_scripts`.
    automations: Automations | None = None
    #: Absent: unchanged. `on` or `off`: whether a person may open a code session (ADR 0344). `null`: back to
    #: the default (`off`).
    code_sessions: CodeSessions | None = None
    #: Absent: unchanged. `null`: back to the default (20).
    code_session_budget_usd: float | None = Field(default=None, gt=0, le=500)
    #: Absent: unchanged. `null`: back to the default (8).
    code_session_max_hours: int | None = Field(default=None, ge=1, le=12)
    #: Absent: unchanged. `admins` or `members`: who creates a project (ADR 0382). `null`: back to the
    #: default (`admins`).
    project_creation: ProjectCreation | None = None
    #: Absent: unchanged. `on` or `off`: whether members install apps with their own account (ADR 0401).
    #: `null`: back to the default (`on`).
    personal_apps: Literal["on", "off"] | None = None
    #: Absent: unchanged. `owners` or `administrators`: the organisation's choice (ADR 0393). `null`: back to
    #: the default (`owners`), like `tool_scripts`.
    connectors_enabling: Literal["owners", "administrators"] | None = None
    #: Absent: unchanged. `null`: back to the default (500).
    mcp_writes_per_day: int | None = Field(default=None, ge=1, le=10_000)


class OAuthClientDto(Dto):
    client_id: str
    callback_port: int | None = None


class OAuthDto(Dto):
    enabled: bool
    authorization_server: str | None = None
    #: The clients pre-registered with the IdP, per client of the Integrations page.
    clients: dict[str, OAuthClientDto] = Field(default_factory=dict)


class IntegrationsDto(Dto):
    """Where to connect an MCP client (ADR 0030)."""

    mcp_url: str
    protocol_versions: list[str]
    oauth: OAuthDto
    version: str


#: What starts a device authorization: a developer surface, or a personal runner's daemon (ADR 0248 §10).
DeviceClientKind = Literal["cli", "editor", "runner"]
#: The kind of a personal runner's daemon: its session opens its runner's enrolment and approval only.
RUNNER_CLIENT = "runner"


class DeviceAuthorizationRequestDto(Dto):
    client_kind: DeviceClientKind
    client_name: str | None = Field(default=None, max_length=80)
    org: str | None = Field(default=None, max_length=120)
    #: A runner's: the fingerprint of the signing key its daemon made, which the person compares on `/device`.
    fingerprint: str | None = Field(default=None, pattern=FINGERPRINT_PATTERN)

    @model_validator(mode="after")
    def _a_runner_names_its_organisation_and_its_key(self) -> DeviceAuthorizationRequestDto:
        if self.client_kind == RUNNER_CLIENT and (self.fingerprint is None or not self.org):
            raise ValueError(
                "a runner's device authorization names its organisation (`org`) and the fingerprint of the "
                "instance key its daemon made (`fingerprint`)"
            )
        if self.client_kind != RUNNER_CLIENT and self.fingerprint is not None:
            raise ValueError("`fingerprint` is a runner's: a developer surface enrols no key")
        return self


class DeviceAuthorizationDto(Dto):
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str
    expires_in: int
    interval: int


#: A way to sign in (`AuthMethods.methods`): an organisation's identity provider, or one of a personal
#: installation's (ADR 0242 §4).
SignInMethod = Literal["identity_provider", "owner", "device_pairing", "passkey"]


class AuthMethodsDto(Dto):
    """How a person signs in on the door a request came through (ADR 0242 §4): `AuthMethods`."""

    posture: Literal["organisation", "personal"]
    #: The door the edge named (ADR 0242 §6); `None` outside the personal posture, which has no doors.
    door: Literal["loopback", "relay"] | None = None
    methods: list[SignInMethod]


class OwnerTicketExchangeDto(Dto):
    """The ticket `tranibor local open` signed, as the console read it from its URL's fragment."""

    ticket: str = Field(min_length=1, max_length=4096)


class DevicePairingDto(Dto):
    """A one-time link that pairs a phone (ADR 0242 §4): `DevicePairing`. Its code is shown this once."""

    #: `https://<relay host>/pair#<code>`: the code is in the fragment, which no server receives or logs.
    url: str
    expires_at: datetime


class DevicePairingExchangeDto(Dto):
    """The code a pairing link carried in its fragment, as the phone's `/pair` page read it."""

    code: str = Field(min_length=1, max_length=256)


class DeviceTokenRequestDto(Dto):
    grant_type: Literal["urn:ietf:params:oauth:grant-type:device_code"]
    device_code: str = Field(max_length=256)


class DeviceTokenDto(Dto):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"  # noqa: S105 - the scheme, not a secret
    session_id: str
    kind: DeviceClientKind
    expires_in: int
    auth_time: datetime | None = None


class DeviceRequestDto(Dto):
    user_code: str
    client_kind: DeviceClientKind
    client_name: str | None = None
    org: str | None = None
    #: A runner's: the fingerprint the person compares with what their machine printed.
    fingerprint: str | None = None
    expires_at: datetime


class DeviceDecisionDto(Dto):
    decision: Literal["approve", "deny"]
