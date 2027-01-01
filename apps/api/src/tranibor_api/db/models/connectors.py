# SPDX-License-Identifier: Apache-2.0
"""Organisation connectors, operations and policies, the GitHub App and its installations, egress rules."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..base import Base, Json, PkMixin, TimestampMixin, utcnow


class OrgConnector(Base, PkMixin, TimestampMixin):
    """A connector instance of the ORGANISATION (ADR 0034): an Entra directory, an MCP server,
    a device manager. Declared once by the administrator, named, and each of its
    operations carries its policy. Projects use it; they do not declare it."""

    __tablename__ = "org_connectors"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_org_connectors_org_name"),
        UniqueConstraint("exclusive_project_id", "serves_as", name="uq_org_connectors_exclusive_serves_as"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))
    type: Mapped[str] = mapped_column(String(64))
    config: Mapped[dict[str, Any]] = mapped_column(Json, default=dict)
    #: REFERENCES (`env:NAME`), never values.
    secret_refs: Mapped[dict[str, str] | None] = mapped_column(Json, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="unknown")
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The last discovery its server answered, a person's or the schedule's (ADR 0254 §4); the schedule
    #: discovers it again once the organisation's interval has passed. `last_check_at` moves on a test too.
    discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: `<id>@<catalogue_version>` when installed from the MCP catalogue (ADR 0065); `NULL` otherwise.
    catalogue_entry: Mapped[str | None] = mapped_column(String(128), nullable=True)
    #: `all_projects` (before ADR 0074: every project whose groups match) or `selected_projects`
    #: (only the projects with a row in `org_connector_projects`).
    availability: Mapped[str] = mapped_column(
        String(24), default="all_projects", server_default="all_projects"
    )
    #: The server a plugin brings, when the connector is one (ADR 0096): its declaration as the
    #: installer wrote it (image, port, paths, `config_schema`, `secret_fields`, `egress`, the declared
    #: `operations`, the Service URL). Written by the installer only, never by the connector routes:
    #: the broker reads its operations as the governance floor. `NULL` for any other connector.
    plugin_server: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The profiles an administrator says this remote `mcp` connector implements (ADR 0387):
    #: `{<plugin>/<name>@<version>: {floor, problems}}`. `floor` is what the profile holds each of its tools
    #: to, and it stands as long as the claim does; a claim with `problems` is not implemented. A plugin's
    #: server says its own in `plugin_server`, and this stays empty.
    profile_claims: Mapped[dict[str, Any]] = mapped_column(Json, default=dict, server_default="{}")
    #: The outpost an `mcp-outpost` connector routes to (ADR 0149 §1): how the platform's own paths
    #: learn which outpost to name before they touch its rows (ADR 0148 §6), and why an outpost that
    #: still has connectors is not deleted. `NULL` for any other connector.
    outpost_id: Mapped[str | None] = mapped_column(
        ForeignKey("outposts.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    #: One sentence of what the connector is for, as the organisation's administrator wrote it, or the
    #: catalogue entry's when it was installed from the MCP catalogue (OR-1204-22). `NULL`: the console
    #: shows the plugin's or the server's own description, when there is one.
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: What the MCP server said of itself at its last discovery (`serverInfo`: `name`, `title`, `version`,
    #: SEP-973's `description`), kept for its version and its description. `NULL` before a discovery.
    server_info: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The name people read, as the organisation's administrator wrote it (ADR 0292): an alias, never an
    #: identifier (`name` is, in tool names, URLs and audits). `NULL`: the server's own title, else `name`.
    title: Mapped[str | None] = mapped_column(String(80), nullable=True)
    #: Where people open the application behind the connector (ADR 0292), as the administrator wrote it.
    #: `NULL`: the server's own `websiteUrl`, when it announces one.
    website_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: Opened to the house assistant by an organisation administrator (ADR 0277): Ask offers the connector's
    #: read operations to every member's discussion, each calling as themselves.
    offered_to_ask: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: Whether members' scheduled automations may read it in their owner's name (ADR 0356 §2). It counts only
    #: while the connector is opened to Ask; an administrator keeps one off schedules by turning it off.
    scheduled_reads: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    #: Slugs of the groups whose members may configure THIS connector (ADR 0279): its settings, secrets,
    #: description and discovery. Empty: the organisation's administrator only. Names, not rows, so a
    #: group from the identity provider's claim counts as one of the organisation's table.
    manager_groups: Mapped[list[str]] = mapped_column(Json, default=list, server_default="[]")
    #: Slugs of the groups whose members may use its tools (ADR 0279). Empty: everyone, as before.
    #: Non-empty: a run or a discussion acting for none of them is not offered the connector.
    user_groups: Mapped[list[str]] = mapped_column(Json, default=list, server_default="[]")
    #: The class of data it serves, as the organisation's administrator set it (ADR 0351 §3): the value
    #: that wins, in either direction. `NULL`: not set; the declared class, else the default, applies.
    data_class: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: The class its plugin's server declares, refreshed by every install and upgrade; never written by a
    #: person. `NULL`: the server declares none.
    data_class_declared: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: Whether its members' spaces reach it (ADR 0348 §6): their discussions, tasks and automations. It
    #: replaces turning a `selected_projects` connector on for a space's hidden project; an `all_projects`
    #: connector reaches every space whatever it says (`catalogue_rights.connector_enabled_for`).
    available_in_spaces: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: The only project this instance serves (ADR 0393): no other project, assistant or person reaches it,
    #: whatever `availability` says (`catalogue_rights.serves`). `NULL`: not reserved. Erasing the project
    #: removes the instance (`project_erasure`). No foreign key: a row that outlives its project stays
    #: reserved to it, so closed to every project and person, and only an administrator deletes it.
    exclusive_project_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    #: The connector name the reserved project's workflows use for it (`mailbox`): the instance's own name
    #: is unique in the organisation, and two customers run one workflow.
    serves_as: Mapped[str | None] = mapped_column(String(64), nullable=True)

    @property
    def implemented_profiles(self) -> list[str]:
        """The profiles it implements now: its plugin server's (ADR 0224), else the claims that are proven
        (ADR 0387)."""
        if self.plugin_server is not None:
            return [str(p) for p in self.plugin_server.get("implements") or []]
        claims = self.profile_claims or {}
        return sorted(name for name, claim in claims.items() if not claim["problems"])


class OrgConnectorProject(Base, PkMixin, TimestampMixin):
    """A project an organisation connector is turned on for (ADR 0074): the project's own lock,
    read only when the connector's availability is `selected_projects`."""

    __tablename__ = "org_connector_projects"
    __table_args__ = (UniqueConstraint("connector_id", "project_id", name="uq_org_connector_projects"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    connector_id: Mapped[str] = mapped_column(ForeignKey("org_connectors.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    enabled_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class ConnectorOperation(Base, PkMixin, TimestampMixin):
    """An operation of an instance, and its policy in the organisation: `allowed`, `approval`
    (a governed action, ADR 0035) or `forbidden`; the project groups entitled to it
    (none: all); its price; the digest of its schema (a drift closes it again, S19-03)."""

    __tablename__ = "connector_operations"
    __table_args__ = (
        UniqueConstraint("connector_id", "name", name="uq_connector_operations_connector_name"),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    connector_id: Mapped[str] = mapped_column(ForeignKey("org_connectors.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    access: Mapped[str] = mapped_column(String(8), default="read")
    policy: Mapped[str] = mapped_column(String(16), default="forbidden")
    groups: Mapped[list[str]] = mapped_column(Json, default=list)
    price_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    schema_digest: Mapped[str | None] = mapped_column(String(80), nullable=True)
    #: What the broker announces to the agent, and checks before reaching the server.
    input_schema: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The `outputSchema` the server declares: a successful result that does not match it is refused
    #: before the agent reads it (#755).
    output_schema: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: The identity-provider group whose members approve the actions it proposes (ADR 0052).
    approver_group: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: The most one of its results may weigh when it reaches the agent; none: the platform's default
    #: (S40-17). Never above the platform's ceiling.
    result_max_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: A JSON Schema every call's arguments must also satisfy, whichever agent calls (S60-06, ADR 0128);
    #: `{project}` is the run's project slug. None: the operation's input schema alone.
    arguments: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: A JSON Schema a call's arguments are tested against: a call that matches needs a person, whichever
    #: agent calls (ADR 0250). None: every call follows `policy`.
    approval_when: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The arguments the organisation's rule says the platform fills on a governed call (`action_key`,
    #: `work_item_key`), for a discovered tool, which declares nothing; an operation its type or its
    #: plugin's server declares takes them from there. Listing `action_key` for a write through an
    #: outpost says the operation takes the platform's idempotency key (S65-14, ADR 0149 §5-6).
    platform_arguments: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    #: The administrator's explicit statement that an in-doubt outcome is accepted for this write
    #: through an outpost (ADR 0149 §6).
    in_doubt_accepted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: What a write does beyond `access` (ADR 0253): `destructive`, `external`, `exports_data`. None: none.
    effects: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    #: What the server's annotations said at the last discovery (`readOnlyHint` as `read`/`write`;
    #: `destructiveHint`, `openWorldHint` as effects). A suggestion: it decides nothing once a person
    #: opened the operation, and a drift is judged against it, never against the person's choice.
    hinted_access: Mapped[str | None] = mapped_column(String(8), nullable=True)
    hinted_effects: Mapped[list[str] | None] = mapped_column(Json, nullable=True)
    #: A person set `access` and `effects` (ADR 0253 §2): a discovery never overwrites them.
    access_set_by_person: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    #: The tool's whole definition in force (input schema, description, title, the four MCP hints) and
    #: its digest (ADR 0254 §1). None on a row pinned before: its next discovery learns them.
    definition_digest: Mapped[str | None] = mapped_column(String(80), nullable=True)
    definition: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The definition the server changed to, held until a person reopens the operation naming its digest
    #: (ADR 0254 §3): `{definition_digest, definition, access, effects}`. None: nothing waits.
    pending_definition: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: The class of data this operation serves, as the administrator set it (ADR 0351 §3), and the one its
    #: plugin's server declares (refreshed by an upgrade, never by a person). `NULL`: its connector's applies.
    data_class: Mapped[str | None] = mapped_column(String(16), nullable=True)
    data_class_declared: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: The tool's interface as the server announced it at the last discovery (MCP Apps, ADR 0353):
    #: `{resource_uri, visibility}`, either absent. `NULL`: the tool has none and is the model's to call.
    interface: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)


class ProjectOperationPolicy(Base, PkMixin, TimestampMixin):
    """What a project NARROWS of an organisation operation, never what it widens."""

    __tablename__ = "project_operation_policies"
    __table_args__ = (UniqueConstraint("project_id", "operation_id", name="uq_project_operation_policies"),)

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    operation_id: Mapped[str] = mapped_column(
        ForeignKey("connector_operations.id", ondelete="CASCADE"), index=True
    )
    policy: Mapped[str] = mapped_column(String(16))
    #: What the project narrows of the arguments, on top of the organisation's (S60-06, ADR 0128).
    arguments: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)
    #: When a call of this project needs a person, on top of the organisation's condition (ADR 0250).
    approval_when: Mapped[dict[str, Any] | None] = mapped_column(Json, nullable=True)


class GitHubInstallation(Base, TimestampMixin):
    """An installation of the deployment's GitHub App on a GitHub account (ADR 0073).

    The primary key is GitHub's installation id, which nobody types: it is discovered by polling
    `GET /app/installations`, by the Setup URL redirect after an install, and by webhooks. `org_id`
    is the Tranibor organisation that CLAIMED it; a token for `owner/repo` is only minted through an
    installation claimed by the project's organisation. Unclaimed rows are visible to the platform
    scope only."""

    __tablename__ = "github_installations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    account_login: Mapped[str] = mapped_column(String(200))
    #: `account_login` lower-cased: GitHub logins are case-insensitive, the lookups use this one.
    account_key: Mapped[str] = mapped_column(String(200), index=True)
    account_id: Mapped[int] = mapped_column(BigInteger)
    #: `Organization` or `User`
    account_type: Mapped[str] = mapped_column(String(32))
    app_id: Mapped[str] = mapped_column(String(32), default="")
    #: `all` or `selected`
    repository_selection: Mapped[str] = mapped_column(String(16), default="selected")
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    org_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    claimed_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class GitHubAppRegistration(Base, PkMixin, TimestampMixin):
    """The deployment's GitHub App, registered from a manifest by a platform administrator (ADR 0167).

    At most one row: the instance's App when the deployment's settings name none
    (`TRANIBOR_GITHUB_APP_ID` wins over it). What GitHub publishes about the App is kept in clear; its
    private key, webhook secret and OAuth client secret are ONE envelope sealed under the deployment's
    key (ADR 0058), its additional data bound to the platform and to `github-app/<app_id>`, so it opens
    nowhere else. Platform scope only: no organisation reads it."""

    __tablename__ = "github_app_registrations"

    app_id: Mapped[str] = mapped_column(String(32), unique=True)
    slug: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    owner_login: Mapped[str] = mapped_column(String(200))
    #: `Organization` or `User`
    owner_type: Mapped[str] = mapped_column(String(32))
    html_url: Mapped[str] = mapped_column(String(300))
    #: Installable by any account (`true`) or by its owner's account only.
    public: Mapped[bool] = mapped_column(Boolean)
    webhook_active: Mapped[bool] = mapped_column(Boolean, default=True)
    client_id: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    wrapped_dek: Mapped[bytes] = mapped_column(LargeBinary)
    dek_nonce: Mapped[bytes] = mapped_column(LargeBinary)
    kek_id: Mapped[str] = mapped_column(String(32))
    algorithm: Mapped[str] = mapped_column(String(16), default="A256GCM")


class OrgEgressRule(Base, PkMixin, TimestampMixin):
    """One host an organisation lets the platform call for it (S39-22, ADR 0066).

    `status` is `requested` (a member asked, nobody decided), `allowed`, `refused` or `revoked`;
    only `allowed` opens anything. At most one live (`requested` or `allowed`) row per host."""

    __tablename__ = "org_egress_rules"
    __table_args__ = (
        Index(
            "uq_org_egress_rules_live_host",
            "org_id",
            "host",
            unique=True,
            postgresql_where=text("status IN ('requested', 'allowed')"),
            sqlite_where=text("status IN ('requested', 'allowed')"),
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    #: exact, or `*.` as the leftmost label only; lowercased and IDNA-encoded
    host: Mapped[str] = mapped_column(String(255))
    ports: Mapped[list[int]] = mapped_column(Json, default=lambda: [443])
    #: the pod families that make the call: a subset of `api`, `workers`, `runners`
    used_by: Mapped[list[str]] = mapped_column(Json, default=lambda: ["api"])
    status: Mapped[str] = mapped_column(String(16), default="requested")
    reason: Mapped[str] = mapped_column(String(500), default="")
    #: `mcp-catalogue:<id>@<version>`, `org-connector:<name>`, `skill-import:<repo>`, `manual`, `migration`...
    origin: Mapped[str] = mapped_column(String(200), default="manual")
    requested_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: when the API or a worker last called this host under this rule, to a few minutes (`egress_calls`)
    last_called_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: since when that is written down: "never called" means nothing before it. NULL: not known.
    calls_recorded_since: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, default=utcnow
    )


class McpServerRequest(Base, PkMixin, TimestampMixin):
    """A member's request that an administrator install an MCP server or a plugin (ADR 0267).

    `target` is `entry:<id>` for a server of the library, `url:<address>` for one that is not listed and
    `plugin:<name>` for a plugin (S100-12); `status` is `requested`, `approved` or `refused`. At most one
    `requested` row per target in an organisation: asking again for the same one is the same request."""

    __tablename__ = "mcp_server_requests"
    __table_args__ = (
        Index(
            "uq_mcp_server_requests_open_target",
            "org_id",
            "target",
            unique=True,
            postgresql_where=text("status = 'requested'"),
            sqlite_where=text("status = 'requested'"),
        ),
    )

    org_id: Mapped[str] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    target: Mapped[str] = mapped_column(String(600))
    #: the library's id, when the server is one of its entries
    entry_id: Mapped[str | None] = mapped_column(String(63), nullable=True)
    #: the address, when it is not (https, without credentials, query or fragment)
    url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: the entry's title, or the address's host: what the inbox says
    title: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="requested")
    reason: Mapped[str] = mapped_column(String(500), default="")
    requested_by: Mapped[str] = mapped_column(String(320))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: the connector the administrator made of it, when they approved and installed
    connector: Mapped[str | None] = mapped_column(String(63), nullable=True)

    @property
    def plugin(self) -> str | None:
        """The plugin asked for, when the request is for one."""
        kind, _, name = self.target.partition(":")
        return name if kind == "plugin" else None
