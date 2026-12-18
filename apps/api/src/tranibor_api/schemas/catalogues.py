# SPDX-License-Identifier: Apache-2.0
"""The shipped catalogues as the API shows them (ADR 0065)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field

from .base import Dto


class CatalogueMetaDto(Dto):
    """Which file, built when, from what: shared by every catalogue."""

    catalogue_version: str
    generated_at: datetime
    sources: dict[str, str] = Field(default_factory=dict)
    #: The image's file (`bundled`), or the project's signed feed (`feed`, ADR 0263).
    origin: Literal["bundled", "feed"] = "bundled"
    #: When the feed's bundle was downloaded; absent for the bundled file.
    fetched_at: datetime | None = None


class McpCatalogueRemoteDto(Dto):
    url: str
    protocol: Literal["streamable-http", "sse"]


class McpCatalogueRemoteTemplateDto(Dto):
    """The address of a server the organisation runs or rents: `{name}` placeholders its settings fill."""

    url: str
    protocol: Literal["streamable-http", "sse"]
    #: Domains the address may never be on, nor under (a vendor's cloud the platform refuses).
    refused_domains: list[str] = Field(default_factory=list)


class McpCatalogueSettingDto(Dto):
    """A value the install asks for (finding #953), put in the address at its `{name}` placeholder."""

    name: str
    title: str
    description: str | None = None
    #: `url`: a base address, https; `string`: one host label or path segment.
    kind: Literal["url", "string"]


Availability = Literal["all_projects", "selected_projects"]


class CataloguePermissions(Dto):
    """What the caller may do with an entry, decided by the server (ADR 0074)."""

    #: declare it in the organisation
    install: bool
    #: project-scope types: the projects whose settings the caller may set
    configure_projects: list[str] = Field(default_factory=list)
    #: the projects where the caller may turn an installed organisation connector on or off
    enable_projects: list[str] = Field(default_factory=list)


class ConnectorEnablement(Dto):
    """One installed organisation connector and where it is on, among the projects the caller sees."""

    connector: str
    availability: Availability
    enabled_projects: list[str] = Field(default_factory=list)


class McpCatalogueDataHandlingDto(Dto):
    """What the provider does with the queries sent to the server (ADR 0324); `None` is unknown."""

    query_retention_days: int | None = None
    query_reuse: bool | None = None
    region: str | None = None
    terms_ref: str | None = None


class McpCatalogueEntryDto(Dto):
    id: str
    title: str
    description: str
    publisher: str
    official: bool
    reference: bool
    origin: Literal["catalogue", "site"] = "catalogue"
    registry_name: str | None = None
    registry_version: str | None = None
    repo: str | None = None
    licence: str | None = None
    terms_url: str | None = None
    transport: Literal["remote", "stdio"]
    remote: McpCatalogueRemoteDto | None = None
    #: A server whose address each organisation gives at install (`remote` is then null), and what it asks.
    remote_template: McpCatalogueRemoteTemplateDto | None = None
    required_settings: list[McpCatalogueSettingDto] = Field(default_factory=list)
    auth: str
    egress_hosts: list[str] = Field(default_factory=list)
    #: Set on a search provider: what it keeps of the queries. An unknown value fails the organisation's
    #: `web_search` ceiling at install (ADR 0324).
    data_handling: McpCatalogueDataHandlingDto | None = None
    categories: list[str]
    stars: int | None = None
    stars_as_of: date | None = None
    #: The vendor's logo, a path under the API (`/orgs/{org}/mcp-catalogue/{id}/icon?v=…`), or `None`.
    icon_url: str | None = None
    #: The last day the catalogue's recorder saw the hosted server answer an unauthenticated MCP
    #: `initialize` (a 200 or a 401); absent for a stdio entry and for one never probed.
    probed_at: date | None = None
    install: Literal["installable", "needs_oauth", "needs_hosting"]
    #: How this organisation can install the entry: `direct` (Tranibor alone) and/or `gateway`.
    install_routes: list[Literal["direct", "gateway"]] = Field(default_factory=list)
    hosting: dict[str, Any] | None = None
    state: Literal["available", "installed", "update"]
    installed_as: list[str] = Field(default_factory=list)
    egress: Literal["open", "undeclared", "unknown"]
    can: CataloguePermissions
    cannot_reason: str | None = None
    enablement: list[ConnectorEnablement] = Field(default_factory=list)
    #: The setup procedure (`GET /procedures/{id}`) its install shows: its own, else the generic MCP one.
    procedure: str | None = None


class McpCatalogueDto(Dto):
    meta: CatalogueMetaDto
    entries: list[McpCatalogueEntryDto]


class McpCatalogueUserConsent(Dto):
    """The source's OAuth settings, to install an `oauth` entry for `user_consent` (ADR 0135 point 6): the
    server is then called with each person's own token, so the catalogue's `needs_oauth` no longer applies."""

    authorization_endpoint: str = Field(min_length=1, max_length=500)
    token_endpoint: str = Field(min_length=1, max_length=500)
    client_id: str = Field(min_length=1, max_length=300)
    #: The OAuth client secret typed once: sealed at rest, never returned (ADR 0058).
    client_secret: str | None = Field(default=None, repr=False)
    scopes: list[str] = Field(default_factory=list)
    revocation_endpoint: str | None = Field(default=None, max_length=500)
    #: The resource the person's token is for (RFC 8707), sent with the authorization and token requests:
    #: the MCP server's URL as its protected-resource metadata names it (ADR 0261).
    resource: str | None = Field(default=None, max_length=500)


class McpServerProbeRequest(Dto):
    """A remote MCP server to ask what it is, before it is declared (ADR 0261)."""

    url: str = Field(min_length=1, max_length=500)
    #: Open the hosts the probe reaches (the server, its authorization server) in the organisation's egress
    #: allowlist in the same call (S39-22); without it a missing host is a 409 `egress_required`.
    allow_egress: bool = False


class McpServerIconDto(Dto):
    src: str
    mime_type: str | None = None
    sizes: list[str] = Field(default_factory=list)


class McpServerInfoDto(Dto):
    """What `initialize` said of the server (`serverInfo`, with SEP-973's title, description, icons)."""

    name: str
    title: str | None = None
    version: str | None = None
    description: str | None = None
    website_url: str | None = None
    #: `https` addresses or small `data:image/…` values only; anything else the server sent is left out.
    icons: list[McpServerIconDto] = Field(default_factory=list)


class McpServerToolDto(Dto):
    name: str
    title: str | None = None
    description: str = ""
    #: The tool declares itself read-only (`readOnlyHint`); without it, a write (ADR 0034).
    read_only: bool = False


class McpOAuthDiscoveryDto(Dto):
    """How a person signs in to the server, discovered from its 401 (MCP authorization, ADR 0261)."""

    resource: str
    authorization_server: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str | None = None
    revocation_endpoint: str | None = None
    resource_metadata_url: str | None = None
    scopes: list[str] = Field(default_factory=list)
    #: PKCE `S256` is advertised; without it the platform does not sign anyone in.
    pkce: bool
    #: The platform can register itself (RFC 7591); without it a client is registered by hand.
    dynamic_registration: bool
    #: The callback a client registered by hand must allow.
    redirect_uri: str
    #: Why a person cannot sign in through this platform; `None` when they can.
    problem: str | None = None


class McpServerProbeDto(Dto):
    url: str
    host: str
    #: A connector name to propose, from the server's name or its host.
    suggested_name: str
    #: `none`: it answered unauthenticated; `oauth`: each person signs in (`oauth` below); `bearer`: a key.
    auth: Literal["none", "bearer", "oauth"]
    server: McpServerInfoDto | None = None
    protocol_version: str | None = None
    instructions: str | None = None
    #: The tools, when the server lists them without a credential (at most 200); `None` otherwise.
    tools: list[McpServerToolDto] | None = None
    tool_count: int | None = None
    oauth: McpOAuthDiscoveryDto | None = None
    #: Whether the deployment declares the server's host reachable from the API (ADR 0065 §8).
    egress: Literal["open", "undeclared", "unknown"]
    #: Whether this deployment can carry a person's own sign-in (an address a provider redirects back to).
    per_person_sign_in: bool
    per_person_sign_in_reason: str | None = None


class McpOAuthClientRequest(Dto):
    """The server whose authorization server the platform registers itself at (RFC 7591, ADR 0261)."""

    url: str = Field(min_length=1, max_length=500)
    allow_egress: bool = False


class McpCatalogueInstall(Dto):
    name: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{1,62}$")
    secret_refs: dict[str, str] = Field(default_factory=dict)
    #: The credential typed once: sealed at rest, never returned (ADR 0058).
    secret_values: dict[str, str] = Field(default_factory=dict, repr=False)
    auth_header: str | None = Field(default=None, pattern=r"^[A-Za-z0-9-]{1,64}$")
    #: `all_projects` (the API default) or `selected_projects`: only the projects it is enabled for
    availability: Availability = "all_projects"
    #: Open the server's host in the organisation's egress allowlist in the same call (S39-22);
    #: without it a missing host is a 409 `egress_required`. Needs `tools:grant`.
    allow_egress: bool = False
    #: `direct` or `gateway`; unset, the API picks from the organisation's gateway mode.
    route: Literal["direct", "gateway"] | None = None
    #: Through the gateway: the server's name there (default: the entry id).
    gateway_server: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
    #: An `oauth` entry installed for each person's own consent (`user_consent`); needs the direct route.
    user_consent: McpCatalogueUserConsent | None = None
    #: The entry's `required_settings`, by name (finding #953); the direct route only.
    settings: dict[str, str] = Field(default_factory=dict, max_length=8)


class SkillCatalogueInstall(Dto):
    #: Open the repository's hosts in the organisation's egress allowlist in the same call (S39-22),
    #: for an entry delivered from git; without it a missing host is a 409 `egress_required`.
    allow_egress: bool = False


class SkillCatalogueSignalsDto(Dto):
    stars: int | None = None
    stars_as_of: date | None = None


class SkillCatalogueEntryDto(Dto):
    id: str
    title: str
    description: str
    publisher: str
    repo: str
    sha: str
    path: str
    licence: str
    licence_class: Literal["permissive", "copyleft"]
    files: int
    bytes: int
    digest: str
    risk: Literal["low", "medium", "high"]
    findings_count: int
    categories: list[str]
    signals: SkillCatalogueSignalsDto
    delivery: Literal["bundled", "git"]
    state: Literal["available", "installed", "update", "pending_review", "blocked"]
    installed_version: int | None = None
    blocked_reason: str | None = None
    egress: Literal["open", "undeclared", "unknown"]


class SkillCatalogueDto(Dto):
    meta: CatalogueMetaDto
    entries: list[SkillCatalogueEntryDto]


class ConnectorCatalogueEntryDto(Dto):
    """One connector type of the registry, and what it means in this organisation (ADR 0074)."""

    kind: str
    type: str
    display: str
    family: str
    scope: Literal["organisation", "project"]
    capabilities: list[str]
    secret_fields: list[str]
    #: the secret fields that take several keys, one per slot (ADR 0089)
    pooled_fields: list[str] = Field(default_factory=list)
    #: operations the type declares; an MCP server discovers its own (0)
    operations: int
    installed_as: list[str] = Field(default_factory=list)
    configured_in: list[str] = Field(default_factory=list)
    enablement: list[ConnectorEnablement] = Field(default_factory=list)
    can: CataloguePermissions
    cannot_reason: str | None = None


class ConnectorCatalogueDto(Dto):
    entries: list[ConnectorCatalogueEntryDto]
