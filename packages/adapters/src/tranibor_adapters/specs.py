# SPDX-License-Identifier: Apache-2.0
"""What each shipped connector type declares (ADR 0034): the specs the registry serves.

A spec holds a type's display name, its capabilities, the schema of its configuration (the one the
console draws its form from), its SECRET fields (only ever written as a reference), and the checks
and egress hooks it declares. The factories that build the adapters are in `builtins.py`.
"""

from __future__ import annotations

import re
from typing import Any

from tranibor_contracts.outpost import ENDPOINT_ALIAS_PATTERN, OUTPOST_SLUG_PATTERN

from .azure_devops import azure_boards_egress as _azure_boards_egress
from .azure_devops import check_azure_boards as _check_azure_boards
from .chat.connector import KIND as _CHAT_DOOR_KIND
from .chat.connector import check_config as _chat_door_check
from .chat.connector import connector_type as _chat_door_type
from .chat.connector import egress_of as _chat_door_egress
from .chat_accounts import KIND as _CHAT_KIND
from .chat_accounts import check_config as _chat_check_config
from .chat_accounts import connector_type as _chat_type
from .chat_accounts import egress_of as _chat_egress_of
from .errors import AdapterError, ConfigurationError
from .families import FAMILIES as _FAMILIES
from .forge_accounts import DEFAULT_BASE_URL as _FORGE_DEFAULTS
from .forge_accounts import KIND as _FORGE_KIND
from .forge_accounts import check_config as _forge_check_config
from .forge_accounts import connector_type as _forge_type
from .forge_accounts import egress_of as _forge_egress_of
from .identity.entra import OPERATIONS_ENTRA as _OPERATIONS_ENTRA
from .netops.cilium import CiliumNetwork as _CiliumNetwork
from .netops.nginx import NginxConfig as _NginxConfig
from .netops.pfsense import PfSenseFirewall as _PfSenseFirewall
from .notices import ADDRESSES as _ADDRESSES
from .notices import CHANNEL as _CHANNEL
from .notices import EMAIL as _EMAIL
from .notices import NOTHING as _NOTHING
from .notices import NoticeSpec
from .notify.slack import direct_messages as _slack_sender
from .notify.slack import instance_of_config as _slack_instance
from .notify.teams_bot import CHANNEL_TARGET as _TEAMS_CHANNEL
from .notify.teams_bot import EGRESS as _TEAMS_BOT_EGRESS
from .notify.teams_bot import KIND as _TEAMS_BOT_KIND
from .notify.teams_bot import TYPE as _TEAMS_BOT_TYPE
from .notify.teams_bot import channel_address as _teams_channel_address
from .notify.teams_bot import check_config as _check_teams_bot
from .notify.teams_bot import instance_of_config as _teams_instance
from .notify.teams_package import teams_package as _teams_package
from .registry import ConnectorTypeSpec, OperationSpec


def _atlassian_egress(config: dict[str, Any]) -> list[tuple[str, int]]:
    """The site, plus `api.atlassian.com` when a scoped token is called through it (Jira, Confluence)."""
    from tranibor_core.egress import hosts_of_config

    hosts = hosts_of_config(config)
    if config.get("auth") == "scoped" and ("api.atlassian.com", 443) not in hosts:
        hosts.append(("api.atlassian.com", 443))
    return hosts


def _check_servicenow(cfg: dict[str, Any]) -> None:
    """The instance, the credential that fits it, the queue polled and the tables served (ADR 0228)."""
    from .tracker.servicenow_api import check_servicenow

    check_servicenow(cfg)


def _servicenow_egress(cfg: dict[str, Any]) -> list[tuple[str, int]]:
    from .tracker.servicenow_api import servicenow_egress

    return servicenow_egress(cfg)


def _check_tracker_profile(cfg: dict[str, Any]) -> None:
    """The MCP address of one project of the tool, and nothing else (ADR 0378)."""
    from .tracker.tracker_profile import check_tracker_profile

    check_tracker_profile(cfg)


def _tracker_profile_egress(cfg: dict[str, Any]) -> list[tuple[str, int]]:
    from .tracker.tracker_profile import tracker_profile_egress

    return tracker_profile_egress(cfg)


def _firecrawl_egress(config: dict[str, Any]) -> list[tuple[str, int]]:
    """The self-hosted instance's host and port, and nothing else (S40-01k): the organisation's network
    ceiling is checked against what the connector really calls. No `base_url`: no host, and the
    adapter refuses to be built."""
    from tranibor_core.egress import host_port_of

    found = host_port_of(config.get("base_url"))
    return [found] if found else []


#: The `auth_scheme` of a direct `mcp` connector whose token the platform fetches with the client
#: credentials grant (RFC 6749 §4.4), from `token_url`, with `client_id` and the sealed `client_secret`.
OAUTH_CLIENT_CREDENTIALS = "oauth_client_credentials"
MCP_AUTH_SCHEMES = ("bearer", "basic", OAUTH_CLIENT_CREDENTIALS)
#: The configuration of `oauth_client_credentials`; none of it means anything to another scheme.
_OAUTH_FIELDS = ("token_url", "client_id", "scope", "audience")


def _check_token_url(url: Any) -> None:
    """The token endpoint receives the client secret: an https address with a host, no user-info and no
    fragment (plain http only under TRANIBOR_FAKES, as for every other token endpoint the platform calls)."""
    from urllib.parse import urlsplit

    from .registry import fakes_enabled

    if not isinstance(url, str) or not url.strip():
        raise ConfigurationError("`oauth_client_credentials` needs `token_url`: the OAuth token endpoint")
    try:
        parts = urlsplit(url.strip())
        parts.port  # noqa: B018 - raises ValueError on a port out of range
    except ValueError as invalid:
        raise ConfigurationError("`token_url` is not a valid address") from invalid
    schemes = {"https", "http"} if fakes_enabled() else {"https"}
    if parts.scheme not in schemes or not parts.hostname:
        raise ConfigurationError(
            "`token_url` must be an https address with a host: it receives the client secret"
        )
    if parts.username is not None or parts.password is not None or parts.fragment:
        raise ConfigurationError("`token_url` must carry neither credentials nor a fragment")


#: A tool argument's name: an identifier of at most 64 characters (S63-129, ADR 0284).
CONFIRM_ARGUMENT_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"


def _check_confirm_argument(name: Any) -> None:
    """`confirm_argument`, when set: the name of the boolean argument the server's writes preview while it is
    false and apply once it is true. The platform sets it, never the model (ADR 0284)."""
    if name in (None, ""):
        return
    if not isinstance(name, str) or re.fullmatch(CONFIRM_ARGUMENT_PATTERN, name) is None:
        raise ConfigurationError(
            "`confirm_argument` is the name of a tool argument: an identifier of at most 64 characters"
        )


#: The most domains one connector's interfaces may name (ADR 0353): each is written in a policy header.
MAX_INTERFACE_DOMAINS = 32
#: `https://host` or `https://*.host`: an https origin a policy can name, with no path and no port.
INTERFACE_DOMAIN_PATTERN = (
    r"^https://(?:\*\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?$"
)


def _check_interfaces(config: dict[str, Any]) -> None:
    """`interfaces` and `interface_domains` (ADR 0353): whether the server's own interfaces are shown in
    discussions, and the domains the administrator lets them load from and call."""
    if config.get("interfaces") is not None and not isinstance(config["interfaces"], bool):
        raise ConfigurationError("`interfaces` is true or false")
    domains = config.get("interface_domains")
    if domains is None:
        return
    if not isinstance(domains, list) or len(domains) > MAX_INTERFACE_DOMAINS:
        raise ConfigurationError(f"`interface_domains` is a list of at most {MAX_INTERFACE_DOMAINS} domains")
    for domain in domains:
        if not isinstance(domain, str) or re.fullmatch(INTERFACE_DOMAIN_PATTERN, domain) is None:
            raise ConfigurationError(
                f"`interface_domains`: `{domain}` is not `https://host` or `https://*.host`, in lower case, "
                "with no path"
            )


def _mcp_check(config: dict[str, Any]) -> None:
    """A direct MCP server's authentication: a known scheme, and for `oauth_client_credentials` a token
    endpoint and a client id (the secret is sealed, never in the configuration)."""
    _check_confirm_argument(config.get("confirm_argument"))
    _check_interfaces(config)
    if config.get("lists_per_person") is not None and not isinstance(config["lists_per_person"], bool):
        raise ConfigurationError("`lists_per_person` is true or false")
    scheme = config.get("auth_scheme", "bearer")
    if scheme not in MCP_AUTH_SCHEMES:
        raise ConfigurationError(f"unknown MCP auth scheme `{scheme}`: one of {', '.join(MCP_AUTH_SCHEMES)}")
    if scheme != OAUTH_CLIENT_CREDENTIALS:
        stray = [name for name in _OAUTH_FIELDS if config.get(name) not in (None, "")]
        if stray:
            raise ConfigurationError(
                f"{', '.join(f'`{name}`' for name in stray)} belong to the `{OAUTH_CLIENT_CREDENTIALS}` "
                "auth scheme"
            )
        return
    _check_token_url(config.get("token_url"))
    client_id = config.get("client_id")
    if not isinstance(client_id, str) or not client_id.strip():
        raise ConfigurationError(
            "`oauth_client_credentials` needs `client_id`: the OAuth client's identifier"
        )
    for name in ("scope", "audience"):
        if config.get(name) is not None and not isinstance(config.get(name), str):
            raise ConfigurationError(f"`{name}` is a string")


def _mcp_egress(config: dict[str, Any]) -> list[tuple[str, int]]:
    """The server's host and, with `oauth_client_credentials`, the token endpoint's: the platform calls
    both, so the organisation opens both (ADR 0066)."""
    from tranibor_core.egress import host_port_of, hosts_of_config

    hosts = hosts_of_config(config)
    if config.get("auth_scheme") == OAUTH_CLIENT_CREDENTIALS:
        found = host_port_of(config.get("token_url"))
        if found and found not in hosts:
            hosts.append(found)
    return hosts


#: The `mcp-gateway` connector type: a server the organisation's MCP gateway names (ADR 0105).
MCP_GATEWAY_TYPE = "mcp-gateway"
GATEWAY_SERVER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
#: The only keys a stored `mcp-gateway` configuration may hold; every other key is the platform's.
_GATEWAY_STORED_KEYS = ("server", "timeout_s")
_GATEWAY_ONLY_PLATFORM = (
    "an `mcp-gateway` connector is reached through its organisation's MCP gateway, which only the "
    "platform supplies: it cannot be built from its configuration alone"
)


def _gateway_server_check(server: Any) -> None:
    if not isinstance(server, str) or not re.fullmatch(GATEWAY_SERVER_PATTERN, server):
        raise AdapterError(
            "`server` is the server's name at the organisation's MCP gateway: letters, digits, "
            "'.', '_' or '-', 128 at most"
        )


def _mcp_gateway_check(config: dict[str, Any]) -> None:
    """A stored configuration: the server's name and a timeout, nothing else."""
    _gateway_server_check(config.get("server"))
    extra = sorted(str(key) for key in config if key not in _GATEWAY_STORED_KEYS)
    if extra:
        raise AdapterError(
            f"{', '.join(f'`{key}`' for key in extra)} has no place in an `mcp-gateway` connector: "
            "it stores only `server` and `timeout_s`; the organisation's MCP gateway holds the "
            "server's address and credential, and the platform supplies the rest"
        )


#: The `mcp-outpost` connector type: a tool server that lives at an outpost (ADR 0149 §1).
MCP_OUTPOST_TYPE = "mcp-outpost"
#: The only keys a stored `mcp-outpost` configuration may hold; every other key is the platform's.
_OUTPOST_STORED_KEYS = ("outpost", "endpoint", "timeout_s")
_OUTPOST_TIMEOUT_S = (1, 120)
_OUTPOST_ONLY_PLATFORM = (
    "an `mcp-outpost` connector is reached through its outpost's rendezvous, which only the platform "
    "supplies: it cannot be built from its configuration alone"
)
#: The declared schema is the contract's `McpOutpostConnectorConfig`, closed: an outpost's name and an
#: endpoint alias, no URL and no secret field (ADR 0147 §7).
_OUTPOST_CONFIGURATION: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["outpost", "endpoint"],
    "properties": {
        "outpost": {
            "type": "string",
            "pattern": OUTPOST_SLUG_PATTERN,
            "description": "an outpost of the same organisation",
        },
        "endpoint": {
            "type": "string",
            "pattern": ENDPOINT_ALIAS_PATTERN,
            "description": "the alias of an endpoint in that outpost's policy file",
        },
        "timeout_s": {
            "type": "number",
            "minimum": _OUTPOST_TIMEOUT_S[0],
            "maximum": _OUTPOST_TIMEOUT_S[1],
            "default": 30,
            "description": "seconds before a call is abandoned, the wait for an instance to claim it "
            "included",
        },
    },
}


def _check_webhook(config: dict[str, Any]) -> None:
    from .notify.webhook import check_config

    check_config(config)


def _mcp_outpost_check(config: dict[str, Any]) -> None:
    """A stored configuration: an outpost's name, an endpoint alias and a timeout, nothing else. The
    address and the credential are the outpost's and exist in its policy file only (ADR 0147 §7)."""
    extra = sorted(str(key) for key in config if key not in _OUTPOST_STORED_KEYS)
    if extra:
        raise AdapterError(
            f"{', '.join(f'`{key}`' for key in extra)} has no place in an `mcp-outpost` connector: it "
            "stores only `outpost`, `endpoint` and `timeout_s`; the server's address and its credential "
            "are the outpost's and live in its policy file, and the platform supplies the rest"
        )
    outpost, endpoint = config.get("outpost"), config.get("endpoint")
    if not isinstance(outpost, str) or not re.fullmatch(OUTPOST_SLUG_PATTERN, outpost):
        raise AdapterError(
            "`outpost` is the name of an outpost of the organisation: lowercase letters, digits or '-', "
            "63 at most"
        )
    if not isinstance(endpoint, str) or not re.fullmatch(ENDPOINT_ALIAS_PATTERN, endpoint):
        raise AdapterError(
            "`endpoint` is the alias of an endpoint in the outpost's policy file, never an address: a "
            "lowercase letter, then lowercase letters, digits or '-', 63 at most"
        )
    timeout = config.get("timeout_s")
    low, high = _OUTPOST_TIMEOUT_S
    if timeout is not None and (
        isinstance(timeout, bool) or not isinstance(timeout, int | float) or not low <= timeout <= high
    ):
        raise AdapterError(f"`timeout_s` is a number of seconds between {low} and {high}")


def _firecrawl_check(config: dict[str, Any]) -> None:
    from .web_search.firecrawl import checked_base_url

    checked_base_url(config.get("base_url"))


def _http_engine_check(config: dict[str, Any]) -> None:
    from .web_search.http_engine import engine_of

    engine_of(config)


def _http_engine_egress(config: dict[str, Any]) -> list[tuple[str, int]]:
    """The declared engine's host and port, and nothing else."""
    from tranibor_core.egress import host_port_of

    found = host_port_of(config.get("url"))
    return [found] if found else []


def _web_documents_check(config: dict[str, Any]) -> None:
    from .documents.base import SourceRefusedError
    from .documents.web import check_connector_config

    try:
        check_connector_config(config)
    except SourceRefusedError as refused:
        raise ConfigurationError(str(refused)) from refused


def _object_schema(proprietes: dict[str, Any], requis: tuple[str, ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": proprietes}
    if requis:
        schema["required"] = list(requis)
    return schema


def _forge_egress(provider: str) -> Any:
    return lambda config: _forge_egress_of(provider, config)


def _forge_check(provider: str) -> Any:
    return lambda config: _forge_check_config(provider, config)


def _chat_egress(provider: str) -> Any:
    return lambda config: _chat_egress_of(provider, config)


def _chat_check(provider: str) -> Any:
    return lambda config: _chat_check_config(provider, config)


def _chat_door_egress_of(source: str) -> Any:
    return lambda config: _chat_door_egress(source, config)


def _chat_door_check_of(source: str) -> Any:
    return lambda config: _chat_door_check(source, config)


_TEXT: dict[str, Any] = {"type": "string"}
_INTEGER: dict[str, Any] = {"type": "integer"}

#: What every `web_search` type configures beside its key (ADR 0083).
#: The setting of a type that pools a secret field (ADR 0089): how its keys are used in turn.
_KEY_ROTATION: dict[str, Any] = {
    "key_rotation": {
        "enum": ["failover", "round_robin"],
        "default": "failover",
        "description": "with several keys (`api_key.2` …): `failover` uses the first that answers, "
        "`round_robin` spreads the calls",
    }
}
_WEB_SEARCH_CONFIG: dict[str, Any] = {
    "priority": {
        "type": "integer",
        "minimum": 1,
        "maximum": 1000,
        "default": 100,
        "description": "which engine is asked first: the lowest number, then by name. The next one is asked "
        "when it fails",
    },
    "timeout_s": {"type": "number", "default": 20},
    "price_usd_per_query": {
        "type": "number",
        "minimum": 0,
        "default": 0,
        "description": "what one query costs under the organisation's plan, written to the ledger",
    },
    "requests_per_minute": {
        "type": "integer",
        "minimum": 1,
        "default": 30,
        "description": "the organisation's queries to this backend per minute; beyond, a 429",
    },
    "data_handling": {
        "type": "object",
        "additionalProperties": False,
        "description": "a stricter declaration than the backend's, from the organisation's contract "
        "(`terms_ref` required)",
        "properties": {
            "query_retention_days": {"type": "integer", "minimum": 0},
            "query_reuse": {"type": "boolean"},
            "region": _TEXT,
            "terms_ref": _TEXT,
        },
    },
}


_PLUGIN_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


def _check_plugin_tracker(cfg: dict[str, Any]) -> None:
    """A project's `tracker/plugin` names a plugin and its server, nothing else: where the server
    answers and its token are the platform's, injected when the adapter is built, never typed."""
    extra = sorted(set(cfg) - {"plugin", "server"})
    if extra:
        raise ConfigurationError(f"a plugin tracker is configured by `plugin` and `server` only, not {extra}")
    for field in ("plugin", "server"):
        if not _PLUGIN_NAME.match(str(cfg.get(field) or "")):
            raise ConfigurationError(f"a plugin tracker needs `{field}`, a plugin or server name")


def _check_jira(cfg: dict[str, Any]) -> None:
    """Cloud needs the email of the token's account; Data Center does not (a bearer token), and
    refuses the Cloud-only settings."""
    flavor = str(cfg.get("flavor") or "cloud")
    if flavor not in {"cloud", "datacenter"}:
        raise ConfigurationError(f"`flavor` is `cloud` or `datacenter`, not `{flavor}`")
    if flavor == "cloud" and not str(cfg.get("email") or "").strip():
        raise ConfigurationError("a Jira Cloud connector needs `email`, the account of the API token")
    if flavor == "datacenter" and (cfg.get("auth") == "scoped" or cfg.get("cloud_id")):
        raise ConfigurationError("`auth: scoped` and `cloud_id` are Jira Cloud settings, not Data Center's")


#: The configuration of a `demo` type: nothing, or the address of the process that serves the fakes.
_DEMO_CONFIGURATION = _object_schema(
    {
        "url": {
            "type": "string",
            "description": "the MCP endpoint of the single process serving the fakes "
            "(`tranibor_adapters.fakes.server`); empty: in this process",
        }
    }
)

#: What each shipped type declares (ADR 0034): its name, its capabilities, the schema of its
#: configuration (the one the console draws its form from) and its SECRET fields, which are only
#: written as a reference. These schemas used to live in the API's router, duplicating the
#: registry and disagreeing with it (jira was "unavailable" there while it is registered).
_AZURE_CONNECTION: dict[str, Any] = {
    "base_url": {
        "type": "string",
        "description": "https://dev.azure.com/<organisation> (Azure DevOps Services), or the collection of "
        "an Azure DevOps Server 2022: https://<server>/<path>/<collection>",
    },
    "project": {"type": "string", "description": "the Azure DevOps team project"},
    "auth": {
        "type": "string",
        "enum": ["pat", "entra"],
        "default": "pat",
        "description": "`pat`: a personal access token; `entra`: a Microsoft Entra service principal "
        "(client credentials), Azure DevOps Services only",
    },
    "tenant_id": {"type": "string", "description": "`entra` only: the Entra tenant (directory) id"},
    "client_id": {
        "type": "string",
        "description": "`entra` only: the service principal's application (client) id",
    },
    "partially_succeeded": {
        "type": "string",
        "enum": ["failure", "neutral"],
        "default": "failure",
        "description": "how a build that `partiallySucceeded` (a task that continues on error failed) is "
        "read by the gates: `failure` (the default, a warning is not a pass) or `neutral`",
    },
}


_SHIPPED_SPECS: dict[tuple[str, str], ConnectorTypeSpec] = {
    ("tracker", "github-issues"): ConnectorTypeSpec(
        "GitHub Issues + Projects v2",
        ("tracker",),
        _object_schema(
            {
                "repo": {
                    "type": "string",
                    "format": "github-repo",
                    "description": "owner/repo, picked among the repositories the App can see; blank: the "
                    "project's",
                    "x-from-project": "delivery.repo.url",
                },
                "project_number": _INTEGER,
                "org": _TEXT,
            },
        ),
        ("webhook_secret",),
        github_repository="repo",
    ),
    ("tracker", "internal"): ConnectorTypeSpec("internal (Tranibor holds the work items)", ("tracker",)),
    ("tracker", "jira"): ConnectorTypeSpec(
        "Jira (Cloud, Data Center / Server)",
        ("tracker",),
        _object_schema(
            {
                "flavor": {
                    "type": "string",
                    "enum": ["cloud", "datacenter"],
                    "default": "cloud",
                    "description": "`datacenter` for Jira Data Center / Server 9.x or 10.x: REST API v2, "
                    "wiki-markup bodies, `api_token` is a personal access token sent as Bearer",
                },
                "ca_bundle": {
                    "type": "string",
                    "description": "Data Center only: the PEM file of the internal CA that signed the "
                    "site's certificate",
                },
                "base_url": {
                    "type": "string",
                    "description": "Cloud: the site, https://<site>.atlassian.net, even with a scoped "
                    "token. Data Center: its base URL, with the context path if any "
                    "(https://jira.example.org/jira)",
                },
                "email": {
                    "type": "string",
                    "description": "Cloud only: the account the API token belongs to",
                },
                "project_key": _TEXT,
                "auth": {
                    "type": "string",
                    "enum": ["basic", "scoped"],
                    "default": "basic",
                    "description": "`scoped` for a scoped API token (a service account's): it is called "
                    "through api.atlassian.com",
                },
                "cloud_id": {
                    "type": "string",
                    "description": "scoped tokens only, read from the site if empty",
                },
                "candidates_jql": {
                    "type": "string",
                    "description": "JQL of the issues to take on without a webhook (polled every minute, "
                    "within the project); empty: the issues labelled agent-ready",
                },
                "field_names": {"type": "object", "additionalProperties": {"type": "string"}},
                "match_labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "when several projects share this Jira project, the labels that send "
                    "an issue here; a project without them takes the issues no other claims",
                },
            },
            ("base_url", "project_key"),
        ),
        ("api_token", "webhook_secret"),
        egress=_atlassian_egress,
        check_config=_check_jira,
    ),
    ("tracker", "azure-boards"): ConnectorTypeSpec(
        "Azure DevOps Boards",
        ("tracker",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "description": "https://dev.azure.com/<organisation> (Azure DevOps Services), or the "
                    "collection of an Azure DevOps Server 2022: https://<server>/<path>/<collection>",
                },
                "project": {"type": "string", "description": "the Azure DevOps team project"},
                "area_path": {
                    "type": "string",
                    "description": "optional: only the work items under this area path (Project\\Team)",
                },
                "auth": {
                    "type": "string",
                    "enum": ["pat", "entra"],
                    "default": "pat",
                    "description": "`pat`: a personal access token; `entra`: a Microsoft Entra service "
                    "principal (client credentials), Azure DevOps Services only",
                },
                "tenant_id": {
                    "type": "string",
                    "description": "`entra` only: the Entra tenant (directory) id",
                },
                "client_id": {
                    "type": "string",
                    "description": "`entra` only: the service principal's application (client) id",
                },
                "candidates_wiql": {
                    "type": "string",
                    "description": "the WIQL conditions of the work items to take on without a service hook "
                    "(polled every minute, within the project); empty: the items tagged agent-ready",
                },
                "field_names": {"type": "object", "additionalProperties": {"type": "string"}},
                "match_labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "when several projects share this team project, the tags that send "
                    "a work item here; a project without them takes the items no other claims",
                },
            },
            ("base_url", "project"),
        ),
        ("pat", "client_secret", "webhook_secret"),
        egress=_azure_boards_egress,
        check_config=_check_azure_boards,
    ),
    ("tracker", "servicenow"): ConnectorTypeSpec(
        "ServiceNow",
        ("tracker",),
        _object_schema(
            {
                "instance_url": {
                    "type": "string",
                    "description": "the instance's address: https://<name>.service-now.com",
                },
                "auth": {
                    "type": "string",
                    "enum": ["oauth", "basic"],
                    "default": "oauth",
                    "description": "`oauth`: an OAuth client of the instance (client credentials); "
                    "`basic`: a dedicated integration user",
                },
                "client_id": {"type": "string", "description": "`oauth` only: the OAuth client's id"},
                "username": {"type": "string", "description": "`basic` only: the integration user's user ID"},
                "assignment_groups": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "the assignment groups whose open items Tranibor takes on "
                    "(names or sys_ids)",
                },
                "tables": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["incident", "sc_req_item", "change_request"]},
                    "description": "optional: the tables polled and listened to; empty: incidents, request "
                    "items and changes",
                },
            },
            ("instance_url", "assignment_groups"),
        ),
        ("password", "client_secret", "webhook_secret"),
        egress=_servicenow_egress,
        check_config=_check_servicenow,
    ),
    ("tracker", "plugin"): ConnectorTypeSpec(
        "a plugin's server (tracker profile, S43-07)",
        ("tracker",),
        _object_schema(
            {
                "plugin": {"type": "string", "description": "the installed plugin"},
                "server": {"type": "string", "description": "its server that `implements: [tracker]`"},
            },
            ("plugin", "server"),
        ),
        check_config=_check_plugin_tracker,
    ),
    ("tracker", "tracker-profile"): ConnectorTypeSpec(
        "Custom tracker (tracker profile)",
        ("tracker",),
        _object_schema(
            {
                "url": {
                    "type": "string",
                    "description": "the MCP address of ONE project of the tool: "
                    "https://tracker.example.com/api/projects/ACME/tracker/mcp",
                },
            },
            ("url",),
        ),
        ("token",),
        egress=_tracker_profile_egress,
        check_config=_check_tracker_profile,
    ),
    ("tracker", "gitlab-issues"): ConnectorTypeSpec(
        "GitLab Issues",
        ("tracker",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "default": "https://gitlab.com",
                    "description": "self-managed: its URL, with the path prefix if any "
                    "(https://tools.example.org/gitlab); GitLab 15.0 or later",
                },
                "ca_bundle": {
                    "type": "string",
                    "description": "self-managed only: the PEM file of the internal CA that signed the "
                    "instance's certificate (verification is never switched off)",
                },
                "project": _TEXT,
            },
            ("project",),
        ),
        ("token", "webhook_secret"),
    ),
    ("runtime", "tekton"): ConnectorTypeSpec(
        "Tekton PipelineRun",
        ("runtime",),
        # No field: the PipelineRun carries its Pipeline inline (S87-05), so there is none to name.
        _object_schema({}),
    ),
    ("runtime", "k8s_job"): ConnectorTypeSpec(
        "Kubernetes Job",
        ("runtime",),
        _object_schema(
            {
                "cpu_limit": _TEXT,
                "memory_limit": _TEXT,
                "max_active": _INTEGER,
            }
        ),
    ),
    ("runtime", "agent_sandbox"): ConnectorTypeSpec(
        "kubernetes-sigs/agent-sandbox (warm pool, opt-in)",
        ("runtime",),
        _object_schema(
            {
                "warm_pool": {"type": "string", "default": "tranibor-runner"},
                "assignment_port": _INTEGER,
                "runtime_class": _TEXT,
                "pool_image": _TEXT,
                "ttl_seconds": _INTEGER,
                "max_active": _INTEGER,
            }
        ),
    ),
    ("runtime", "aca"): ConnectorTypeSpec(
        "Azure Container Apps jobs",
        ("runtime",),
        _object_schema(
            {
                "subscription_id": _TEXT,
                "resource_group": _TEXT,
                "tenant_id": _TEXT,
                "client_id": _TEXT,
                "environment_id": _TEXT,
                "location": {"type": "string", "default": "westeurope"},
                "identity_id": _TEXT,
                "registry_server": _TEXT,
                "log_analytics_workspace_id": _TEXT,
            },
            ("subscription_id", "resource_group", "environment_id"),
        ),
        ("client_secret", "token"),
    ),
    ("runtime", "local_docker"): ConnectorTypeSpec(
        "local Docker (development)", ("runtime",), _object_schema({"network": _TEXT})
    ),
    ("memory", "ecphoria"): ConnectorTypeSpec(
        "Ecphoria (memory and knowledge base)",
        ("memory",),
        _object_schema(
            {
                "base_url": _TEXT,
                "tenant": _TEXT,
                "read_timeout_ms": _INTEGER,
                "scoped_by_id": {"type": "boolean", "default": False},
            }
        ),
        ("token",),
    ),
    # An external index of documents that another system fills (ADR 0291): read with a `service` key, which
    # may assert the principals of the person it reads for.
    ("knowledge-index", "ecphoria"): ConnectorTypeSpec(
        "Ecphoria (external knowledge index)",
        ("knowledge-index",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "format": "uri",
                    "description": "the address of the index's HTTP API, reachable from the platform's API "
                    "(for example http://index.<namespace>.svc:8432); with https behind a private CA, the CA "
                    "must be in the API's trust store",
                },
                "tenant": {
                    **_TEXT,
                    "description": "the index's tenant that holds the documents; empty: the key's own. The "
                    "token below must be a key of role `service` of that tenant: it may read as any person, "
                    "so it is a high-value secret, given to this connector alone",
                },
            },
            ("base_url",),
        ),
        ("token",),
    ),
    ("memory", "lexical"): ConnectorTypeSpec("lexical (fallback, no service)", ("memory",)),
    ("memory", "pgvector"): ConnectorTypeSpec(
        "pgvector (deprecated alias of lexical)", ("memory",), deprecated=True
    ),
    ("gateway", "direct"): ConnectorTypeSpec(
        "direct (development only: no cost measured, no cap)",
        ("gateway",),
        _object_schema({"models": {"type": "array", "items": _TEXT}}),
        ("key",),
    ),
    ("gateway", "litellm"): ConnectorTypeSpec(
        "LiteLLM",
        ("gateway",),
        _object_schema(
            {
                "base_url": _TEXT,
                "team_id": _TEXT,
                "internal_prices": {"type": "object", "additionalProperties": {"type": "string"}},
                "enterprise_tags": {"type": "boolean", "default": False},
            }
        ),
        ("master_key",),
    ),
    ("gateway", "openai-compatible"): ConnectorTypeSpec(
        "OpenAI-compatible gateway (discovery only: no virtual keys, no cap, no measured cost)",
        ("gateway",),
        _object_schema(
            {
                "base_url": _TEXT,
                "headers": {"type": "object", "additionalProperties": {"type": "string"}},
                "timeout_s": _INTEGER,
            }
        ),
        ("api_key", "run_key"),
    ),
    # Knowledge base sources (S33-04, ADR 0051): one Entra application holding `Sites.Selected`,
    # granted `read` on the chosen sites only — never the application `Files.Read.All` nor
    # `Sites.Read.All`. With `username`, it signs in as a read-only service account (ADR 0132).
    ("documents", "sharepoint"): ConnectorTypeSpec(
        "Microsoft SharePoint and OneDrive (Graph)",
        ("documents",),
        _object_schema(
            {
                "tenant_id": _TEXT,
                "client_id": _TEXT,
                "username": {
                    "type": "string",
                    "description": "optional: a read-only service account signs in instead of the "
                    "application, with its `password`; leave empty to sign in as the application",
                },
                "graph_url": {"type": "string", "default": "https://graph.microsoft.com/v1.0"},
                "login_url": {"type": "string", "default": "https://login.microsoftonline.com"},
            },
            ("tenant_id", "client_id"),
        ),
        ("client_secret", "password"),
    ),
    ("documents", "confluence"): ConnectorTypeSpec(
        "Atlassian Confluence Cloud (read)",
        ("documents",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "pattern": r"^https://[a-z0-9-]+\.atlassian\.net/?$",
                    "description": "the Atlassian Cloud site, https://<site>.atlassian.net",
                },
                "email": {"type": "string", "description": "the service account the API token belongs to"},
                "auth": {
                    "type": "string",
                    "enum": ["basic", "scoped"],
                    "default": "basic",
                    "description": "`scoped` for a scoped API token: it is called through api.atlassian.com",
                },
                "cloud_id": {"type": "string", "description": "scoped tokens only; `test` reports it"},
            },
            ("base_url", "email"),
        ),
        ("api_token",),
        egress=_atlassian_egress,
    ),
    # A private git repository as a knowledge source (S39-18b): a token, or a GitHub App's short-lived
    # installation token. The credential is pinned to `host`.
    ("documents", "git"): ConnectorTypeSpec(
        "Git over https (token or GitHub App)",
        ("documents",),
        _object_schema(
            {
                "host": {"type": "string", "default": "github.com"},
                "auth": {"type": "string", "enum": ["token", "github_app"], "default": "token"},
                "app_id": _TEXT,
                "installation_id": {"type": "integer"},
                "api_url": {"type": "string", "default": "https://api.github.com"},
            }
        ),
        ("token", "private_key"),
    ),
    # A web site behind a login as a knowledge source (S47-48): a bearer token, HTTP Basic or one named
    # header, pinned to `host`.
    ("documents", "web"): ConnectorTypeSpec(
        "Web site behind a login (bearer, basic or header)",
        ("documents",),
        _object_schema(
            {
                "host": {
                    "type": "string",
                    "description": "the site's host; the credential is sent nowhere else",
                },
                "auth": {"type": "string", "enum": ["bearer", "basic", "header"], "default": "bearer"},
                "username": {"type": "string", "description": "auth basic: the user name"},
                "header_name": {
                    "type": "string",
                    "description": "auth header: the header the secret goes in (X-API-Key, Cookie)",
                },
                "headers": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "plain headers sent with every request, e.g. Accept-Language",
                },
            },
            ("host",),
        ),
        ("secret",),
        egress=lambda config: [(str(config.get("host") or ""), 443)] if config.get("host") else [],
        check_config=_web_documents_check,
    ),
    ("identity", "entra"): ConnectorTypeSpec(
        "Microsoft Entra ID (Graph)",
        ("identity",),
        _object_schema(
            {
                "tenant_id": _TEXT,
                "client_id": _TEXT,
                "administrative_unit_id": {
                    "type": "string",
                    "description": "every account the platform creates enters it; any other is refused",
                },
                "graph_url": {"type": "string", "default": "https://graph.microsoft.com/v1.0"},
                "login_url": {"type": "string", "default": "https://login.microsoftonline.com"},
            },
            ("tenant_id", "client_id"),
        ),
        ("client_secret",),
        operations=tuple(
            OperationSpec(name, access, description, schema)
            for name, access, description, schema in _OPERATIONS_ENTRA
        ),
    ),
    # A forge's OAuth application, through which a member proves their own account (ADR 0161). No
    # operation: an agent calls nothing through it; the platform reads the signed-in person's user once.
    # `lookup_token`, optional: a read-only token (`read:user` / `read_user`) the platform sends when an
    # administrator declares an account by login on an instance that hides its profiles (#2709).
    **{
        (_FORGE_KIND, _forge_type(provider)): ConnectorTypeSpec(
            display,
            (_FORGE_KIND,),
            _object_schema(
                {
                    "base_url": (
                        {"type": "string", "default": _FORGE_DEFAULTS[provider]}
                        if provider in _FORGE_DEFAULTS
                        else {
                            "type": "string",
                            "description": "the instance's address, https://forge.example",
                        }
                    ),
                    "client_id": {"type": "string", "description": "the OAuth application's client id"},
                },
                ("client_id",) if provider in _FORGE_DEFAULTS else ("base_url", "client_id"),
            ),
            ("client_secret", "lookup_token"),
            egress=_forge_egress(provider),
            check_config=_forge_check(provider),
        )
        for provider, display in (
            ("github", "GitHub sign-in (members link their account)"),
            ("gitlab", "GitLab sign-in (members link their account)"),
            ("forgejo", "Forgejo sign-in (members link their account)"),
        )
    },
    # A chat tool's OAuth client, through which a member proves their own account there (ADR 0245 §4).
    # No operation: an agent calls nothing through it. `allowed_tenants` is required and never empty.
    **{
        (_CHAT_KIND, _chat_type(provider)): ConnectorTypeSpec(
            display,
            (_CHAT_KIND,),
            _object_schema(
                {
                    "client_id": {"type": "string", "description": client},
                    "allowed_tenants": {
                        "type": "array",
                        "items": _TEXT,
                        "minItems": 1,
                        "description": tenants,
                    },
                },
                ("client_id", "allowed_tenants"),
            ),
            ("client_secret",),
            egress=_chat_egress(provider),
            check_config=_chat_check(provider),
        )
        for provider, display, client, tenants in (
            (
                "slack",
                "Sign in with Slack (members link their account)",
                "the application's client id",
                "the team ids whose accounts may be linked (T0123...)",
            ),
            (
                "entra",
                "Sign in with Microsoft Entra ID (members link their account)",
                "the application's (client) id",
                "the directory (tenant) ids whose accounts may be linked (GUIDs)",
            ),
            (
                "notion",
                "Connect with Notion (members link their account)",
                "the integration's OAuth client id",
                "the workspace ids whose accounts may be linked (GUIDs)",
            ),
        )
    },
    # What receives a chat tool's deliveries (ADR 0273 §4, §5): bound to one instance, no operation for an
    # agent. The signing secret is sealed; the bot and app-level tokens are the notices' and Socket Mode's.
    **{
        (_CHAT_DOOR_KIND, _chat_door_type(source)): ConnectorTypeSpec(
            display,
            (_CHAT_DOOR_KIND,),
            _object_schema(
                {
                    "team_id": {
                        "type": "string",
                        "description": "the Slack team id this connector is bound to (T0123...)",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["events", "socket"],
                        "description": "`events`: Slack posts here; `socket`: the platform opens the socket",
                    },
                },
                ("team_id",),
            ),
            ("signing_secret", "bot_token", "app_token"),
            egress=_chat_door_egress_of(source),
            check_config=_chat_door_check_of(source),
            notifies=NoticeSpec(
                "Slack",
                "account:slack",
                instance=_slack_instance,
                needs="bot_token",
                elsewhere=("mode", "signing_secret", "app_token"),
                sender=_slack_sender,
                place=_CHANNEL,
                address=lambda target: str(target["channel"]),
            ),
        )
        for source, display in (("slack", "Slack events (a member's mentions and messages reach them)"),)
    },
    # The organisation's own Teams bot, which tells one member at a time (ADR 0246 §4) and posts to a channel
    # of a team it is installed in (ADR 0310). It sends only: no delivery from Teams is received through it,
    # and an agent calls nothing.
    (_TEAMS_BOT_KIND, _TEAMS_BOT_TYPE): ConnectorTypeSpec(
        "Microsoft Teams bot (tells a member in person, or posts to a channel)",
        (_TEAMS_BOT_KIND,),
        _object_schema(
            {
                "app_id": {
                    "type": "string",
                    "description": "the bot's application (client) id, a GUID",
                },
                "tenant_id": {
                    "type": "string",
                    "description": "the directory (tenant) id of the organisation, a GUID",
                },
            },
            ("app_id", "tenant_id"),
        ),
        ("client_secret",),
        egress=lambda cfg: list(_TEAMS_BOT_EGRESS),
        check_config=_check_teams_bot,
        notifies=NoticeSpec(
            "Microsoft Teams",
            "account:entra",
            instance=_teams_instance,
            needs="client_secret",
            place=_TEAMS_CHANNEL,
            address=_teams_channel_address,
            package_name="tranibor-teams.zip",
            package=_teams_package,
        ),
    ),
    # The business families (S20-04) have no real type yet: `demo` holds them in memory, each
    # process for itself: a demonstration, refused in staging and prod.
    ("mdm", "demo"): ConnectorTypeSpec(
        "demo device management (in memory: demonstrations only, refused in staging and prod)",
        ("mdm",),
        _DEMO_CONFIGURATION,
        secret_fields=("api_key",),
        operations=_FAMILIES["mdm"],
        dev_only=True,
    ),
    ("shipping", "demo"): ConnectorTypeSpec(
        "demo carrier (in memory: demonstrations only, refused in staging and prod)",
        ("shipping",),
        _DEMO_CONFIGURATION,
        secret_fields=("api_key",),
        operations=_FAMILIES["shipping"],
        dev_only=True,
    ),
    ("access_control", "demo"): ConnectorTypeSpec(
        "demo badge readers (in memory: demonstrations only, refused in staging and prod)",
        ("access_control",),
        _DEMO_CONFIGURATION,
        secret_fields=("api_key",),
        operations=_FAMILIES["access_control"],
        dev_only=True,
    ),
    # The `web_search` family (S40-01g, ADR 0083): called by the API's built-in `web_search`, never by a
    # runner. Each type declares what it does with the queries (`tranibor_adapters.web_search`); the
    # organisation may only make that stricter, naming its terms.
    ("web_search", "brave"): ConnectorTypeSpec(
        "Brave Search API",
        ("web_search",),
        _object_schema({**_WEB_SEARCH_CONFIG, **_KEY_ROTATION}),
        ("api_key",),
        egress=lambda _cfg: [("api.search.brave.com", 443)],
        pooled_fields=("api_key",),
    ),
    ("web_search", "tavily"): ConnectorTypeSpec(
        "Tavily search (links and snippets only)",
        ("web_search",),
        _object_schema({**_WEB_SEARCH_CONFIG, **_KEY_ROTATION}),
        ("api_key",),
        egress=lambda _cfg: [("api.tavily.com", 443)],
        pooled_fields=("api_key",),
    ),
    ("web_search", "firecrawl"): ConnectorTypeSpec(
        "Firecrawl search, self-hosted only (no scraping)",
        ("web_search",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "description": "the address of your self-hosted Firecrawl instance, required; "
                    "Firecrawl's cloud (firecrawl.dev) is refused",
                },
                **_WEB_SEARCH_CONFIG,
            },
            ("base_url",),
        ),
        ("api_key",),
        egress=_firecrawl_egress,
        check_config=_firecrawl_check,
    ),
    ("web_search", "staan"): ConnectorTypeSpec(
        "Staan search (a European web index)",
        ("web_search",),
        _object_schema(
            {
                "market": {
                    "enum": ["fr-fr", "de-de", "en-us", "en-gb", "en-fr", "en-ca", "en-au", "en-in"],
                    "description": "the language and the country the results are ranked for, required",
                },
                **_WEB_SEARCH_CONFIG,
                **_KEY_ROTATION,
            },
            ("market",),
        ),
        ("api_key",),
        egress=lambda _cfg: [("api.staan.ai", 443)],
        pooled_fields=("api_key",),
    ),
    # An engine the organisation declares itself (ADR 0386): the configuration is the declaration.
    ("web_search", "http"): ConnectorTypeSpec(
        "Another search engine (any that answers JSON over HTTP)",
        ("web_search",),
        _object_schema(
            {
                "engine": {
                    "type": "string",
                    "description": "a short name, such as my-engine: the policy ceiling must list it as "
                    "http/my-engine, and the costs show it so",
                },
                "url": {
                    "type": "string",
                    "description": "the https address of its search, without a query string",
                },
                "internal": {
                    "type": "boolean",
                    "default": False,
                    "description": "the engine runs in your own network: http is accepted and the outbound "
                    "proxy is not used",
                },
                "method": {"enum": ["GET", "POST"], "default": "GET"},
                "query_param": {
                    "type": "string",
                    "default": "q",
                    "description": "the parameter that carries the query (a POST sends JSON)",
                },
                "count_param": {
                    "type": "string",
                    "description": "the parameter that carries how many results are wanted, if it has one",
                },
                "fixed_params": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "sent with every query, such as format = json. Never a key",
                },
                "auth_header": {
                    "type": "string",
                    "default": "Authorization",
                    "description": "the header that carries the key",
                },
                "auth_scheme": {
                    "type": "string",
                    "default": "Bearer",
                    "description": "the word before the key in that header; none: the key alone",
                },
                "results_path": {
                    "type": "string",
                    "default": "results",
                    "description": "where the list of results is in the answer, such as web.results",
                },
                "title_field": {"type": "string", "default": "title"},
                "url_field": {"type": "string", "default": "url"},
                "snippet_field": {"type": "string", "default": "snippet"},
                "date_field": {"type": "string", "description": "the publication date, if it gives one"},
                "recency_param": {
                    "type": "string",
                    "description": "the parameter that narrows by date, if it has one",
                },
                "recency_day": {"type": "string", "description": "its value for the last day"},
                "recency_week": {"type": "string", "description": "its value for the last week"},
                "recency_month": {"type": "string", "description": "its value for the last month"},
                "recency_year": {"type": "string", "description": "its value for the last year"},
                **_WEB_SEARCH_CONFIG,
                **_KEY_ROTATION,
            },
            ("engine", "url"),
        ),
        ("api_key",),
        egress=_http_engine_egress,
        check_config=_http_engine_check,
        pooled_fields=("api_key",),
    ),
    # Netops (ADR 0052, S33-08): our own estate, read through the platform.
    ("firewall", "pfsense"): ConnectorTypeSpec(
        "pfSense (REST API package, v2)",
        ("firewall",),
        _object_schema(
            {
                "base_url": {"type": "string", "description": "https://<pfsense>, without /api/v2"},
                "verify_tls": {
                    "type": "boolean",
                    "default": True,
                    "description": "false: dev only, logged each time; refused in staging and prod",
                },
                "ca_cert": {
                    "type": "string",
                    "description": "PEM of the CA that signed the device's certificate",
                },
            },
            ("base_url",),
        ),
        ("api_key",),
        operations=_PfSenseFirewall.operations,
    ),
    ("network_policy", "cilium"): ConnectorTypeSpec(
        "Cilium (network policies, Hubble flows)",
        ("network_policy", "flows"),
        _object_schema(
            {
                "kubernetes_url": {"type": "string", "description": "the cluster's API server, https"},
                "verify_tls": {"type": "boolean", "default": True},
                "ca_cert": {"type": "string", "description": "PEM of the cluster's CA"},
                "hubble_server": {"type": "string", "default": "hubble-relay.kube-system.svc:443"},
                "hubble_tls": {"type": "boolean", "default": True},
                "hubble_ca_cert": {"type": "string", "description": "PEM of Hubble Relay's CA"},
                "hubble_tls_server_name": _TEXT,
                "hubble_client_cert": {"type": "string", "description": "PEM, when Relay requires mTLS"},
                "gitops_repo": {
                    "type": "string",
                    "description": "owner/repo where policy changes are proposed",
                },
                "gitops_base": {"type": "string", "default": "main"},
                "gitops_path": {
                    "type": "string",
                    "default": "cilium",
                    "description": "the policies' directory",
                },
            },
            ("kubernetes_url",),
        ),
        ("token", "hubble_client_key", "gitops_token"),
        operations=_CiliumNetwork.operations,
    ),
    ("web_server", "nginx"): ConnectorTypeSpec(
        "nginx (configuration from the GitOps repository)",
        ("web_server",),
        _object_schema(
            {
                "repo": {"type": "string", "description": "owner/repo of the GitOps repository"},
                "ref": {"type": "string", "default": "main"},
                "root": {
                    "type": "string",
                    "default": "nginx",
                    "description": "the configuration's directory",
                },
                "api_url": {"type": "string", "default": "https://api.github.com"},
            },
            ("repo",),
        ),
        ("token",),
        operations=_NginxConfig.operations,
    ),
    ("mcp", "mcp"): ConnectorTypeSpec(
        "MCP server (Streamable HTTP)",
        ("mcp",),
        _object_schema(
            {
                "url": {"type": "string", "description": "the server's MCP endpoint, https"},
                "auth_scheme": {
                    "type": "string",
                    "enum": list(MCP_AUTH_SCHEMES),
                    "default": "bearer",
                    "description": "how the server is signed in to: the token as Bearer, Basic "
                    "base64(username:token), or `oauth_client_credentials`: a short-lived token the "
                    "platform fetches from `token_url` with `client_id` and `client_secret`",
                },
                "username": {"type": "string", "description": "the account, for `basic` (an email)"},
                "auth_header": {
                    "type": "string",
                    "default": "Authorization",
                    "description": "the header the token travels in: `Authorization` sends a Bearer, "
                    "another name (`X-API-Key`) sends the raw token",
                },
                "token_url": {
                    "type": "string",
                    "description": "the OAuth token endpoint, https, for `oauth_client_credentials`",
                },
                "client_id": {
                    "type": "string",
                    "description": "the OAuth client's identifier, for `oauth_client_credentials`",
                },
                "scope": {
                    "type": "string",
                    "description": "the scopes asked for, space-separated, for `oauth_client_credentials`",
                },
                "audience": {
                    "type": "string",
                    "description": "the audience asked for, when the token endpoint needs one",
                },
                "confirm_argument": {
                    "type": "string",
                    "pattern": CONFIRM_ARGUMENT_PATTERN,
                    "description": "the boolean argument this server's writes take to preview while it is "
                    "false and apply when it is true (`confirm`): Ask then previews a write at the source "
                    "and applies it once, when the person confirms. Declare it only when the server really "
                    "applies nothing while it is false",
                },
                "lists_per_person": {
                    "type": "boolean",
                    "default": False,
                    "description": "this server's `tools/list` differs by person (it hides the tools one "
                    "may not use): Ask then lists it as each person and offers only what it lists for them, "
                    "within the operations in force. Declare it only for such a server: it costs a listing "
                    "per person",
                },
                "interfaces": {
                    "type": "boolean",
                    "default": False,
                    "description": "show this server's own interfaces (MCP Apps) in discussions: a card the "
                    "server wrote, in an isolated frame, fed with the result of the call that opened it. It "
                    "reads this server's tools as the person; a write asks them first",
                },
                "interface_domains": {
                    "type": "array",
                    "items": {"type": "string", "pattern": INTERFACE_DOMAIN_PATTERN},
                    "maxItems": MAX_INTERFACE_DOMAINS,
                    "description": "the domains those interfaces may load from and call "
                    "(`https://cdn.example.com`, `https://*.example.com`), among those the server "
                    "declares: a card says which ones it asks for and does not have. What a card shows can "
                    "be sent there",
                },
                "timeout_s": {"type": "number", "default": 30},
            },
            ("url",),
        ),
        # `token` for bearer and basic; `client_secret` for `oauth_client_credentials`.
        ("token", "client_secret"),
        egress=_mcp_egress,
        check_config=_mcp_check,
    ),
    ("mcp", "mcp-gateway"): ConnectorTypeSpec(
        "MCP server through the organisation's MCP gateway",
        ("mcp",),
        _object_schema(
            {
                "server": {
                    "type": "string",
                    "pattern": GATEWAY_SERVER_PATTERN,
                    "description": "the server's name at the organisation's MCP gateway",
                },
                "timeout_s": {
                    "type": "number",
                    "minimum": 1,
                    "maximum": 120,
                    "description": "seconds before a call is abandoned; absent: the gateway's timeout",
                },
            },
            ("server",),
        ),
        (),
        egress=lambda config: [],
        check_config=_mcp_gateway_check,
    ),
    # A tool server that lives where the platform cannot reach (ADR 0149): no URL, no secret field, no
    # host of its own. The platform opens no connection for it, so it declares no egress.
    ("mcp", MCP_OUTPOST_TYPE): ConnectorTypeSpec(
        "MCP server at an outpost",
        ("mcp",),
        _OUTPOST_CONFIGURATION,
        (),
        egress=lambda config: [],
        check_config=_mcp_outpost_check,
    ),
    ("notify", "slack"): ConnectorTypeSpec(
        "Slack",
        ("notify",),
        _object_schema({"channel": _TEXT, "public_url": _TEXT}),
        ("webhook_url", "bot_token"),
        notifies=NoticeSpec("Slack", place=_CHANNEL, address=lambda target: str(target["channel"])),
    ),
    # The URL is the credential: a sealed secret, never a configuration value. The host is not known
    # until it is resolved, so the organisation's list opens it when the first card is refused.
    ("notify", "teams"): ConnectorTypeSpec(
        "Microsoft Teams (incoming webhook or Workflows URL)",
        ("notify",),
        _object_schema({}),
        ("webhook_url",),
        egress=lambda cfg: [],
        notifies=NoticeSpec(
            "Microsoft Teams channel", needs="webhook_url", place=_NOTHING, address=lambda target: ""
        ),
    ),
    # The URL is a setting, read by whoever reads the connector: the signature authenticates the call, so a
    # URL that is itself a credential has no place here.
    ("notify", "webhook"): ConnectorTypeSpec(
        "Webhook (one signed JSON document)",
        ("notify",),
        _object_schema({"url": {"type": "string", "title": "URL", "format": "uri"}}, ("url",)),
        ("signing_key",),
        check_config=_check_webhook,
        notifies=NoticeSpec("Webhook", needs="signing_key", place=_NOTHING, address=lambda target: ""),
    ),
    # SMTP does not go through the httpx egress guard: the spec declares its egress, and the
    # operator's network policy must open it.
    ("notify", "email"): ConnectorTypeSpec(
        "E-mail (SMTP)",
        ("notify",),
        _object_schema(
            {
                "host": _TEXT,
                "port": {"type": "integer", "default": 587},
                "username": _TEXT,
                "from_address": _TEXT,
                "to": {"type": "array", "items": _TEXT},
                "starttls": {"type": "boolean", "default": True},
                "use_ssl": {"type": "boolean", "default": False},
            },
            ("host", "from_address"),
        ),
        ("password",),
        egress=lambda cfg: [(str(cfg["host"]), int(cfg.get("port", 587)))],
        notifies=NoticeSpec(
            "E-mail",
            _EMAIL,
            elsewhere=("to",),
            place=_ADDRESSES,
            address=lambda target: ",".join(target["to"]),
        ),
    ),
}
