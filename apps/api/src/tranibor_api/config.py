# SPDX-License-Identifier: Apache-2.0
"""API configuration (12-factor, `TRANIBOR_` prefix)."""

from __future__ import annotations

import ipaddress
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from tranibor_core.dns_policy import UPSTREAM, DnsPolicy
from tranibor_core.images import check_image_map
from tranibor_core.mcp import RESULT_CEILING_BYTES, RESULT_MAX_BYTES
from tranibor_core.production import is_personal, is_production
from tranibor_core.publishing import PUBLISHING

from .content import origin as content_origins

#: What a Go template engine writes when the variable does not exist: it renders this string
#: literally instead of failing. Helm and the Infisical operator both do it.
UNRESOLVED_TEMPLATE = ("<no value>", "<nil>")

#: The session secret the code ships with. It is published in the repository, so no deployed
#: instance may sign with it (`security.check_session_secret`).
DEFAULT_SESSION_SECRET = "dev-session-secret-change-me"
#: The shortest session secret a deployed instance accepts: a 256-bit HMAC key.
MIN_SESSION_SECRET_BYTES = 32
#: The shortest interval the connector discovery schedule takes (ADR 0254 §4).
DISCOVERY_FLOOR_S = 900
#: The longest re-link window a deployment may open at once (ADR 0164): a window is an event, not a mode.
OIDC_RELINK_MAX_DAYS = 31


#: A hostname as `TRANIBOR_RUN_DOOR_HOSTS` and `TRANIBOR_PUBLIC_HOSTS` take it: no scheme, port or path;
#: a leading `*.` names every sub-domain.
HOSTNAME = re.compile(
    r"(\*\.)?[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?(\.[A-Za-z0-9_]([A-Za-z0-9_-]*[A-Za-z0-9_])?)*"
)

#: The clients of the Integrations page that a pre-registered OAuth client can serve (ADR 0030).
OAUTH_CLIENTS = frozenset(
    {"claude-code", "claude-desktop", "claude-ai", "cursor", "vscode", "chatgpt", "other"}
)


class OAuthClient(BaseModel):
    """A client that the IdP registered for the MCP door: the Integrations page derives its command."""

    client_id: str = Field(min_length=1)
    #: The port of the local redirect (`http://localhost:PORT/callback`) that the IdP registered,
    #: for a client that receives the code on the workstation (Claude Code).
    callback_port: int | None = Field(default=None, ge=1024, le=65535)


#: The public documentation site (S62 shared contracts), when `TRANIBOR_DOCS_URL` names none: the
#: publishing identity's (ADR 0156).
DEFAULT_DOCS_URL = PUBLISHING.documentation

#: An origin as `TRANIBOR_OUTPOSTS_DOOR_URL` takes it, and as an outpost's policy file writes its
#: `control_plane` (`outpost-policy.schema.json`): a scheme and a host, no path, query or user.
ORIGIN = re.compile(r"https?://[^\s/@?#]+")
#: A raw 32-byte public key as the outposts' contract writes one: unpadded base64url, one spelling
#: per key (`tranibor_contracts.outpost.PUBLIC_KEY_PATTERN`).
PUBLIC_KEY = re.compile(r"[A-Za-z0-9_-]{42}[AEIMQUYcgkosw048]")
#: The most keys an outpost's policy file pins (`tranibor_contracts.outpost.MAX_DOOR_KEYS`): the key
#: that signs, and room for a rotation.
MAX_DOOR_KEYS = 4
#: The most agent images an operator may name (`TRANIBOR_AGENT_IMAGES`): the cap that keeps
#: `GET /platform/agent-images` a bare array the console's picker reads whole (ADR 0206 section 5).
MAX_AGENT_IMAGES = 200


@lru_cache(maxsize=4)
def ed25519_public_key(private_pem: str) -> str:
    """The public half of an Ed25519 private key given as PEM (PKCS#8), written as the outposts'
    contract writes a key. `ValueError` when the text is not such a key: its content is never quoted."""
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    try:
        key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    except (ValueError, TypeError) as error:
        raise ValueError("not a PEM private key") from error
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError(f"an Ed25519 key is expected, not {type(key).__name__}")
    raw = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
    )
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@lru_cache(maxsize=4)
def vapid_public_key(private_pem: str) -> str:
    """The `applicationServerKey` of a VAPID key given as PEM (ADR 0194 §2): the uncompressed P-256 point,
    base64url. `ValueError` when the text is not a P-256 private key; its content is never quoted."""
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        key = serialization.load_pem_private_key(private_pem.encode(), password=None)
    except (ValueError, TypeError) as error:
        raise ValueError("not a PEM private key") from error
    if not isinstance(key, ec.EllipticCurvePrivateKey) or not isinstance(key.curve, ec.SECP256R1):
        raise ValueError("a P-256 key is expected")
    raw = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="TRANIBOR_", env_file=".env", extra="ignore")

    env: Literal["dev", "staging", "prod", "personal", "test"] = "dev"
    # Listening port. In a container, 8000; on a development machine, 8000 is often already taken,
    # and `choregos-api` exited on "Address already in use" with no way to change it other than
    # editing the code.
    port: int = 8000
    #: How long an idle connection stays open, in seconds. It must outlast every proxy in front of the API:
    #: one that keeps its connections longer can reuse one as the API closes it, and that request is lost (a
    #: 502).
    #: The longest the documentation covers is Google Cloud's load balancer, which keeps them 600 seconds.
    http_keep_alive_s: int = Field(default=620, ge=1)
    #: A second listener, for the run's API alone (`/api/v1/internal/*`, ADR 0319): the one runners, the
    #: platform's own proxies and the workers call. 0 (the code's default, and the compose installs'): one
    #: listener, which serves everything, as before. A port: `listener_split.py` makes that listener serve
    #: the run's API and nothing else, and the public one (`port`) refuse it, so that the API's public
    #: port can be closed to runner pods by a network policy and never needs to trust their addresses.
    internal_port: int = Field(default=0, ge=0, le=65535)
    #: Only with `internal_port`: keep serving the run's API on the public port as well (a run that began
    #: before the upgrade still calls the Service's former port). Logs `internal_api.on_public_port`. The
    #: transition's switch (`tranibor-api.internalListener.alsoOnPublicPort`): off, it is refused there.
    internal_also_on_public_port: bool = False
    debug: bool = False
    fakes: bool = Field(default=False, validation_alias="TRANIBOR_FAKES")
    #: Opt-in presentation aid (ADR 0212): the API runs the orchestrator's workers in its own process, on an
    #: in-memory Temporal test server, so that a decision posted to the API alone advances the work item.
    #: Refused unless the fakes are on and `TRANIBOR_ENV` is `dev` or `test`.
    demo_inline_worker: bool = Field(default=False, validation_alias="TRANIBOR_DEMO_INLINE_WORKER")
    #: Opt-in presentation aid (ADR 0213): a file of tools the fakes' MCP server serves, to demonstrate
    #: a governed write. Refused unless the fakes are on and `TRANIBOR_ENV` is `dev` or `test`.
    demo_mcp_tools: str = Field(default="", validation_alias="TRANIBOR_DEMO_MCP_TOOLS")
    #: Opt-in presentation aid (ADR 0216): `POST /projects/{id}/demo-history` takes in a declared history of
    #: work items, runs, costs and decisions, marked as imported. Refused in `staging` and `prod`.
    demo_history_import: bool = Field(default=False, validation_alias="TRANIBOR_DEMO_HISTORY_IMPORT")
    #: Opt-in presentation aid (ADR 0218): a file naming the Python packages of plugin servers the API runs in
    #: its own process, on their fakes, instead of as Kubernetes Deployments. Refused unless the fakes are on
    #: and `TRANIBOR_ENV` is `dev` or `test`.
    demo_plugin_servers: str = Field(default="", validation_alias="TRANIBOR_DEMO_PLUGIN_SERVERS")
    #: The edition that the DEPLOYMENT announces (ADR 0024). It is not the same thing as the edition
    #: that runs: that one is declared by the enterprise extension when it loads. The two are
    #: compared at startup, because a gap is silent otherwise: the chart would announce
    #: `enterprise`, the image would be community, everything would start, and the first second
    #: organisation would be refused without anyone understanding why.
    edition: Literal["community", "enterprise"] = "community"

    # Database
    database_url: str = "sqlite+aiosqlite:///./choregos.db"
    db_echo: bool = False
    #: Connection pool, BOUNDED. `pool_size` alone let SQLAlchemy open ten more overflow
    #: connections, and wait thirty seconds for a free one (inventory of 2026-09-24). Each process
    #: holds at most `db_pool_size + db_max_overflow` connections; `db_pool_recycle_s` closes those
    #: that a firewall or PgBouncer would have cut silently.
    db_pool_size: int = 10
    db_max_overflow: int = 5
    db_pool_timeout_s: int = 10
    db_pool_recycle_s: int = 1800

    # Identity
    oidc_issuer: str = "http://localhost:8080/realms/choregos"
    oidc_client_id: str = "choregos"
    oidc_client_secret: str = ""
    oidc_scopes: str = "openid profile email groups"
    #: The platform's token-exchange client (RFC 8693, ADR 0135): the client that swaps a person's token
    #: for a source's audience. Empty: the console's own client and token endpoint.
    token_exchange_client_id: str = ""
    token_exchange_client_secret: str = ""
    token_exchange_endpoint: str = ""
    #: The audiences a person's token may be exchanged for. Empty: any audience a connector declares (the
    #: provider's own exchange permissions then decide); set it in production (security review S63-07).
    token_exchange_audiences: list[str] = Field(default_factory=list)
    #: The scope sent with an exchange, by audience (RFC 8693 `scope`). Empty: no scope is sent, and the
    #: provider grants the audience only if a default scope of the client carries it (S63-27).
    token_exchange_scopes: dict[str, str] = Field(default_factory=dict)
    #: RFC 7009 revocation endpoint of the provider, to kill a delegation's offline token (S63-14). Empty:
    #: the fake's under TRANIBOR_FAKES, none otherwise (the sealed token is then only deleted here).
    token_revocation_endpoint: str = ""
    #: How long the identity provider lets an offline session live, in days (ADR 0356 §8,
    #: `TRANIBOR_OFFLINE_SESSION_MAX_DAYS`): Keycloak's realm `offlineSessionMaxLifespan`, when its
    #: `offlineSessionMaxLifespanEnabled` is on. A delegation that holds an offline token ends then if that is
    #: sooner than the days agreed. Unset: unbounded. The platform cannot read it from the provider.
    offline_session_max_days: int | None = Field(default=None, ge=1)
    #: For an IdP that publishes no discovery document; set all three or none (ADR 0100).
    oidc_authorization_endpoint: str = ""
    oidc_token_endpoint: str = ""
    oidc_userinfo_endpoint: str = ""
    #: An existing account is linked by e-mail only when the provider does not say
    #: `email_verified: false` (Entra omits the claim, so only an explicit false refuses).
    oidc_require_email_verified: bool = True
    #: The end of a re-link window, for a change of the instance's identity provider (ADR 0164): until
    #: this instant, a sign-in whose address the provider asserts with `email_verified: true` re-links the
    #: one account bound to another provider's subject. Unset: no window, such a sign-in is refused. At
    #: most `OIDC_RELINK_MAX_DAYS` ahead; a date in the past is a closed window.
    oidc_relink_until: datetime | None = None
    #: Replaced by `oidc_relink_until` (ADR 0164): a switch without an end stays open; `true` refuses
    #: to start.
    oidc_relink_verified_email: bool = False
    #: The MCP door also accepts OAuth tokens issued by the IdP (ADR 0030, RFC 9728): claude.ai and
    #: hosted clients cannot present a `chg_` token. Off by default.
    mcp_oauth_enabled: bool = False
    #: How long an `ask` through the MCP door waits for the assistant's turn before answering `working`
    #: (S63-11): the turn goes on in the background and `get_conversation` returns it when done.
    mcp_assistant_wait_s: float = 25.0
    #: The issuer of the door's tokens; empty: that of the console's OIDC sign-in.
    mcp_oauth_issuer: str = ""
    #: The MANDATORY audience of a door token: on a shared realm, a token obtained by another
    #: application must not open it.
    mcp_oauth_audience: str = "choregos-mcp"
    #: The IdP grants `mcp:admin` (ADR 0271): the door announces it in `scopes_supported`. Off by default:
    #: clients ask for every scope announced, and an IdP that does not know one refuses the whole sign-in.
    mcp_oauth_admin_scope: bool = False
    #: The OAuth clients that the IdP registered for the door, by client of the Integrations page
    #: (`claude-code`, `claude-ai`...), as JSON: `{"claude-code": {"client_id": "...",
    #: "callback_port": 33418}}`. The page derives the exact command from them; without them, it
    #: offers only tokens.
    mcp_oauth_clients: dict[str, OAuthClient] = Field(default_factory=dict)
    session_secret: str = DEFAULT_SESSION_SECRET
    #: A verification-only key during a rotation (`TRANIBOR_SESSION_SECRET_PREVIOUS`): a value signed
    #: with it still reads, and nothing is signed with it.
    session_secret_previous: str = ""
    #: `tranibor_session` (the former `choregos_session` is not read since 0.34.0, ADR 0226). A name set
    #: here is the operator's.
    session_cookie: str = "tranibor_session"
    session_max_age_s: int = 8 * 3600
    #: How long the identity provider's word on a person holds (ADR 0321, #1146). Each sign-in through the
    #: IdP re-reads the person and their groups and stamps `users.idp_checked_at`; a session of a person the
    #: IdP vouched for (a browser, a CLI or editor session, a paired phone) is refused with 401
    #: `idp_sign_in_required` once that stamp is older than `session_idp_max_age_s`, and their personal API
    #: tokens once it is older than `api_token_idp_max_age_days`: signing in at the IdP again makes both hold
    #: again. 0 turns a limit off. A machine account and a person never signed in through an IdP (a personal
    #: installation's owner) are not concerned.
    session_idp_max_age_s: int = Field(default=7 * 24 * 3600, ge=0)
    api_token_idp_max_age_days: int = Field(default=30, ge=0)
    #: A personal installation's owner key (ADR 0242 §4, `TRANIBOR_OWNER_PUBLIC_KEY_FILE`): the file holding
    #: the PEM public half of the Ed25519 key `tranibor local init` generated; the private half never leaves
    #: the installation's data directory. Read in the personal posture only, where `POST /auth/owner` checks
    #: an owner ticket against it; a file that is set and unreadable stops the start-up. Empty: no owner
    #: ticket opens anything.
    owner_public_key_file: str = ""
    #: The console's address on a personal installation's loopback door (`TRANIBOR_LOOPBACK_URL`, ADR 0242
    #: §5), `http://127.0.0.1:<port>`: an origin of the console beside its public address (the relay's), so
    #: that a change made with the loopback door's cookie is accepted from it. Empty: none.
    loopback_url: str = ""
    #: A developer surface's session (ADR 0154 §6): it ends after this long without a request, and in any case
    #: after `surface_session_max_age_s`. A device code lives `device_code_ttl_s` and is polled no faster than
    #: every `device_poll_interval_s`.
    surface_session_idle_s: int = 7 * 24 * 3600
    surface_session_max_age_s: int = 30 * 24 * 3600
    #: A session of one app of one customer (ADR 0392, `TRANIBOR_APP_SESSION_IDLE_DAYS` and
    #: `TRANIBOR_APP_SESSION_MAX_DAYS`): it ends after this many days without a request, and in any case
    #: this many days after it was opened.
    app_session_idle_days: int = Field(default=30, ge=1)
    app_session_max_days: int = Field(default=180, ge=1)
    device_code_ttl_s: int = 600
    device_poll_interval_s: int = 5
    #: Routes that still accept an API token where ADR 0154 §7 asks for the person's own session, for ONE
    #: minor version (G10): `post_decision` (`POST /work-items/{id}/decisions`) and `conversation_actions`
    #: (confirming or refusing an assistant's proposed write). Comma-separated; empty (the default) enforces
    #: the rule. Nothing else can be reopened: a governed action and a release never accept a token.
    legacy_decision_routes: str = ""
    #: ADR 0050's second administrator approval of a plugin that brings a server or a high-risk skill.
    #: True (the default) keeps it; False (`TRANIBOR_PLUGIN_SECOND_APPROVAL=false`, ADR 0322) lets one
    #: authorised
    #: administrator, person or token, install and upgrade any plugin alone, each time audited as waived.
    plugin_second_approval: bool = True
    #: ADR 0384: opening a model (enabling it, granting it to a project, adding it enabled, lifting the
    #: curated mode, deleting a disabled entry) is a person's gesture, as approving a request for it is. True
    #: (`TRANIBOR_TOKENS_MAY_OPEN_MODELS=true`) lets an administrator's API token do it, for a deployment
    #: that sets its catalogue with a script. Approving a request stays a person's in both cases.
    tokens_may_open_models: bool = False
    #: ADR 0405: accepting a work item is the person's gesture, from their own session. True
    #: (`TRANIBOR_TOKENS_MAY_ACCEPT_WORK_ITEMS=true`) lets a person's own API token accept what is offered to
    #: them, and the MCP door offers `accept_work_item`. Such an acceptance lends their subscription only.
    tokens_may_accept_work_items: bool = False
    #: Development sign-in (`/auth/login?as=<email>`): OFF by default. It used to be on by default
    #: and never set by the chart: a production installation accepted `?code=dev:admin@x` and
    #: returned ORG_ADMIN on all organisations (inventory of 2026-09-24). The validator below
    #: refuses it in staging and prod whatever it is told.
    dev_login_enabled: bool = False
    #: The e-mails that, in development sign-in, receive ORG_ADMIN. The others are `developers`.
    #: Before: any e-mail starting with `admin`, an escalation by naming convention.
    dev_admin_emails: str = ""
    #: Bootstrap: the organisation created at the first start if it does not exist, and the e-mails
    #: that receive ORG_ADMIN in it. Without it, a new installation had NO way to create an
    #: organisation (only the seed scripts did), hence no project, hence nothing (inventory of
    #: 2026-09-24). Idempotent: replayed at every start, it does not touch what exists.
    bootstrap_org: str = ""
    bootstrap_org_name: str = ""
    bootstrap_admins: str = ""
    #: Organisation to which the NON-prefixed OIDC groups (`developers`, `org-admins`...) attach.
    #: Empty: those groups are ignored, only the `tranibor:<org>:<group>` groups give a role.
    #: Before: any group gave the role on ALL the organisations of the instance.
    oidc_default_org: str = ""

    # Run JWT (ES256): PEM keys; generated on the fly in dev
    run_token_private_key: str = ""
    run_token_public_key: str = ""
    run_token_issuer: str = "choregos-api"
    run_token_audience: str = "internal"
    #: The egress proxy's own key (ADR 0145, `TRANIBOR_EGRESS_REPORT_KEY`): a report made with the
    #: egress token must carry it, so that the agent, which inherits that token, cannot rewrite its
    #: run's counters. Empty: the egress token alone is accepted, as before, and start-up says so.
    egress_report_key: str = ""

    #: Hosts no run of this deployment may reach, whatever an organisation or a project says (ADR 0070):
    #: a comma-separated list of host patterns (`TRANIBOR_NETWORK_INSTANCE_DENY`).
    network_instance_deny: str = ""
    #: Where an operator can reach this deployment, written into the User-Agent of what the platform
    #: fetches (`TRANIBOR_USER_AGENT_CONTACT`); an organisation's own contact wins (ADR 0070).
    user_agent_contact: str = ""

    # Services
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "orchestrator"
    #: The tracker catch-up interval, as the orchestrator reads it (`TRANIBOR_RECONCILE_INTERVAL_SECONDS`):
    #: the API starts a project's loop when the project becomes active; 0 disables the catch-up.
    reconcile_interval_seconds: int = 60
    gateway_url: str = "http://localhost:4000"
    #: The gateway adapter the deployment uses (`litellm`, `openai-compatible`, `direct`...).
    gateway_type: str = "litellm"
    gateway_master_key: str = ""
    #: The model a voice session has the gateway transcribe the caller's speech with (ADR 0080 §10):
    #: the transcript is what is kept of it, never the audio. Empty: the caller's words are not kept.
    realtime_transcription_model: str = "gpt-4o-mini-transcribe"
    # What THIS deployment can run (#245): a new project inherits it when its request says nothing.
    # Without them, it starts on `claude-code` and no model profile; on the dev tenant, which serves
    # opencode behind the gateway, the first agent of the HR template never reached the model. Lists
    # and tables as JSON: `TRANIBOR_ALLOWED_AGENT_BACKENDS='["opencode"]'`,
    # `TRANIBOR_DEFAULT_MODEL_PROFILES='{"standard": "platform/standard"}'`.
    default_agent_backend: str | None = None
    # How long the broker waits for the outcome of a write called by a run, played as a governed
    # action (#241), before returning 202 and the action's identifier. The field keeps its French
    # name: it is an environment variable, `TRANIBOR_COURTIER_ATTENTE_ECRITURE_S`.
    courtier_attente_ecriture_s: float = 30.0  # lang: fr-ok environment variable name
    #: The most a broker tool result may weigh, as JSON bytes, when it reaches the agent (#755): a
    #: larger one is cut to its text with a marker that says so. A third-party server does not decide
    #: how much of the agent's context, and of its token budget, it fills. Its data is counted once: a
    #: text block that serializes its `structuredContent` is not counted again (#1374). The default is
    #: the bound the run's tool server shows the model (`tranibor_core.mcp.RESULT_MAX_BYTES`).
    broker_result_max_bytes: int = Field(default=RESULT_MAX_BYTES, ge=1024)
    #: The most tools one profile entry of an agent's `mcp_servers` offers, over all the instances that
    #: implement the profile (ADR 0224 §4): each instance brings its tools under its own name, and a model
    #: given a hundred of them chooses worse. The ones left out are named in the run's journal.
    broker_profile_tool_cap: int = Field(default=16, ge=1)
    #: The most tools the connectors an administrator opened to the house assistant offer to one discussion
    #: turn, over all of them (ADR 0277): taken round-robin across connectors, so one large server does not
    #: crowd out the others. 200 (owner decision of 2026-12-10, ADR 0282: prod opens 161 operations across
    #: 3 connectors) lets every operation through. The ones left out are named on the administrator's page.
    ask_source_tool_cap: int = Field(default=200, ge=1)
    #: Above this estimate of their definitions' tokens, or above the cap, those tools are named in an index
    #: and loaded when the model asks for them, not sent whole with every call (S63-139, ADR 0296). 0: never.
    ask_direct_tool_tokens: int = Field(default=30_000, ge=0)
    #: What one `tools/list` as a person may take before Ask offers the full set instead (S63-130, ADR 0285).
    ask_person_listing_timeout_s: float = Field(default=3.0, gt=0)
    #: How long what a server lists for a person is kept, in this process (S63-130, ADR 0285). A discovery or
    #: an edit of the connector makes a new key, so it does not wait for this.
    ask_person_listing_ttl_s: float = Field(default=600.0, gt=0)
    #: The most an operation or a catalogue tool may raise its own cap to (S40-17): an organisation
    #: that needs one large answer opens it for that operation, never for the whole platform. The
    #: default is what the prompt loop lets through of one tool answer (`RESULT_CEILING_BYTES`).
    broker_result_ceiling_bytes: int = Field(default=RESULT_CEILING_BYTES, ge=1024)
    allowed_agent_backends: list[str] = Field(default_factory=list)
    #: The IdP groups whose members hold `assistant:audit` on every assistant of the platform: the
    #: privacy officers (S63-15). Owners hold it on their own assistant; no organisation role carries it.
    assistant_privacy_officer_groups: list[str] = Field(default_factory=list)
    #: The hosts the API pod may reach, as the deployment's network policy lets it (`*.` wildcards
    #: allowed). Empty means the deployment does not say: the MCP catalogue then answers `unknown`
    #: instead of `undeclared` (ADR 0065). It restricts nothing; the network policy does.
    #: Deprecated (S39-22): read as `TRANIBOR_EGRESS_CEILING` `{"api": …}` when that names no API family.
    api_egress_hosts: list[str] = Field(default_factory=list)
    #: The operator's own MCP catalogue entries, merged after the shipped catalogue (ADR 0065).
    mcp_catalogue_extra: str | None = None
    #: The project's signed feed of the MCP catalogue (ADR 0263): the URL of `mcp-catalogue.tar.gz`, its
    #: signature at the same URL plus `.sig`. Empty (the default): the API never downloads it and serves
    #: the catalogue of its image. Set: each replica downloads it at start and every
    #: `mcp_catalogue_feed_refresh_hours`, and serves it when it verifies and is newer.
    mcp_catalogue_feed_url: str | None = None
    #: The feed's Ed25519 public key (base64 of 32 bytes) when it is not the project's pinned one: an
    #: operator who re-signs the bundle in their own mirror.
    mcp_catalogue_feed_public_key: str | None = None
    #: Where each replica keeps the last verified bundle, read back at start before any download.
    mcp_catalogue_feed_cache: str = "/tmp/tranibor-mcp-catalogue"  # noqa: S108 - the replica's own /tmp volume
    mcp_catalogue_feed_refresh_hours: float = Field(default=24.0, ge=1.0)
    #: How often each organisation connector is discovered again without a person (ADR 0254 §4): a drift of a
    #: tool's definition closes its operation within this time. Six hours by default, at least fifteen
    #: minutes; `0` turns the schedule off. An organisation may lengthen it, never shorten it.
    connector_discovery_interval_s: int = 21600
    #: The images an operator names for job steps (ADR 0056) and for agents written in code (ADR 0063),
    #: as JSON: name -> reference. The orchestrator reads the same variables; the API validates a
    #: version against the names, and lists them (names only) for the console.
    job_images: dict[str, str] = Field(default_factory=dict)
    agent_images: dict[str, str] = Field(default_factory=dict)
    #: A reference without `@sha256:` is refused at start-up (the chart sets it; a local setup may not).
    require_image_digest: bool = False
    #: Where a hosted agent's image may come from (ADR 0080 §8), as registry or repository prefixes
    #: matched by path segment (`ghcr.io/acme` covers `ghcr.io/acme/triager`). Empty: no image is
    #: accepted, only zip sources the platform builds.
    hosted_registries: list[str] = Field(default_factory=list)
    #: Whether a hosted image must carry a trusted signature: `off`, `warn` (log and publish) or
    #: `enforce` (refuse at publication).
    hosted_cosign: Literal["off", "warn", "enforce"] = "off"
    #: Who may sign a hosted image (S41-14): a public key cosign reads (a path, the chart mounts the
    #: operator's Secret at `/etc/tranibor/cosign/cosign.pub`, or a KMS URI), or keyless, the
    #: certificate identity and its OIDC issuer as regular expressions matched whole. Neither, or
    #: both: nothing verifies, and `enforce` refuses every image.
    hosted_cosign_key: str = ""
    hosted_cosign_identity: str = ""
    hosted_cosign_issuer: str = ""
    #: Whether cosign checks the transparency log (Rekor). `false` only for a key whose signatures
    #: were never uploaded, an air-gapped registry.
    hosted_cosign_tlog: bool = True
    #: The plugin sources, default plugins and offline directory (ADR 0093, S43-03): a path to a YAML
    #: file (`sources`, `defaultPlugins`, `offline`) the chart writes. Empty: no source but the offline one.
    plugins_config: str = ""
    #: The offline plugin directory baked into the image; wins over the file's `offline`.
    plugins_offline: str = ""
    #: The plugin directory the image ships (`COPY plugins/offline`). The house assistant
    #: `ask` is looked up here when the operator's offline directory lacks it (S63-86, ADR 0236):
    #: no other plugin is installable from it. Empty: the image's own directory (`IMAGE_OFFLINE`).
    plugins_bundled: str = ""
    #: Install the house assistant `ask` STOPPED instead of started (ADR 0236 point 3, S63-51): a deployment
    #: that is regulated (`TRANIBOR_ASK_INSTALL_STOPPED=true`) lets an administrator start it. Read when an
    #: organisation is first reconciled; an organisation already decided is never touched again.
    ask_install_stopped: bool = False
    #: The user documentation baked into the image (`docs/site/**`, S62-10, ADR 0150), served by the
    #: MCP door's `docs_search` and `docs_read`. An absent directory: this build bundles none.
    docs_dir: str = "/opt/choregos/docs"
    #: The public documentation site, for the links those tools give (S62 shared contracts).
    docs_url: str = DEFAULT_DOCS_URL
    #: The other products this deployment runs, and where each publishes the documentation of its own version
    #: (`mcp.product_docs`, ADR 0150): `{"warehouse": "https://warehouse.example.com/documentation.json"}`.
    #: The same two tools search and read them, for every organisation. Empty: the platform's own alone.
    product_docs: dict[str, str] = Field(default_factory=dict)
    product_docs_refresh_s: float = Field(default=900.0, ge=60.0)
    #: Plugin servers (ADR 0096): `kubernetes` runs them in `plugin_servers_namespace` through the API's
    #: Role there; `off` refuses a plugin that brings one (`TRANIBOR_FAKES` runs them in memory).
    plugin_servers: Literal["off", "kubernetes"] = "off"
    plugin_servers_namespace: str = "choregos-plugins"
    #: Where a server's image may come from, as registry or repository prefixes matched by path
    #: segment (the rule of `hosted_registries`). Empty: no server runs. Signatures follow
    #: `hosted_cosign` and its signer (ADR 0080 §8).
    plugin_servers_registries: list[str] = Field(default_factory=list)
    #: The RuntimeClass of the servers' pods (gVisor); empty: the cluster's runtime.
    plugin_servers_runtime_class: str = ""
    #: How egress is narrowed: `networkpolicy` (public addresses on the configured ports) or `cilium`
    #: (a CiliumNetworkPolicy naming the exact hosts).
    plugin_servers_egress: Literal["networkpolicy", "cilium"] = "networkpolicy"
    #: Private ranges a plugin server may reach (ADR 0224 §6a), as CIDRs: off when empty. A host an
    #: instance's configuration names that resolves into one is admitted, for the organisation that owns
    #: the range. The metadata, link-local and loopback ranges stay closed whatever is listed.
    plugin_servers_egress_private_cidrs: list[str] = Field(default_factory=list)
    #: On a multi-organisation deployment, the CIDRs each organisation owns, by slug (an alias of the
    #: organisation counts, ADR 0090): `{"northwind": ["10.20.0.0/16"]}`. Each must be inside
    #: `plugin_servers_egress_private_cidrs`, and each of those must be owned by one organisation or the
    #: API does not start. Not read on a single-organisation deployment.
    plugin_servers_egress_private_cidrs_by_org: dict[str, list[str]] = Field(default_factory=dict)
    #: The namespace of the API's pods, the only ones a server admits; empty: any namespace.
    plugin_servers_api_namespace: str = ""
    #: The cluster's resolver, which a server's NetworkPolicy opens (#2277): the chart's
    #: `networkPolicies.dns`, as JSON in `TRANIBOR_DNS_POLICY` (`{"namespace": …, "podLabels": …,
    #: "cidrs": …, "ports": …}`), the same value the workers read. Unset: `kube-system`, UDP and TCP 53.
    dns_policy: DnsPolicy = UPSTREAM
    plugin_servers_cpu: str = "500m"
    plugin_servers_memory: str = "512Mi"
    #: Where the pods pull a server's image from (S80-20): a registry or repository prefix mapped to
    #: its mirror's, `{"ghcr.io/acme": "harbor.internal/ghcr-proxy/acme"}`. The digest is kept and the
    #: checks (allowlist, signature) are made on the declared reference; only the pull is mirrored.
    plugin_servers_image_mirrors: dict[str, str] = Field(default_factory=dict)
    #: The Secrets of the plugins namespace the servers' pods pull with (a private mirror).
    plugin_servers_image_pull_secrets: list[str] = Field(default_factory=list)
    #: The base image of each zip runtime, `ref@sha256:…`, over the shipped ones (ADR 0080 §9):
    #: `{"python_3_13": "registry.internal/python:3.13-slim@sha256:…"}`.
    hosted_base_images: dict[str, str] = Field(default_factory=dict)
    #: What builds a zip version's image (ADR 0080 §9): a rootless `buildkitd`, or the Docker of a
    #: laptop (`docker compose`, `make dev-up`).
    hosted_builder: Literal["buildkit", "local_docker"] = "buildkit"
    #: The repository built images are pushed to, `registry/path` (`global.images.buildRegistry`).
    #: Empty: a zip version is published, and its build fails saying no repository is configured.
    hosted_build_repository: str = ""
    #: How long a hosted session's pod lives without a response before it is stopped (S41-11);
    #: the session's own expiry bounds it too.
    hosted_session_idle_s: int = Field(default=600, ge=30)
    #: The Kubernetes version hosted agents run on, as the API server writes it (`v1.29.3-eks-abc`);
    #: the chart sets it from the cluster it is installed on. Below 1.29 a hosted version is refused
    #: at publication (S41-16). Empty (`docker compose`, `make dev-up`): no cluster, nothing checked.
    cluster_version: str = ""
    #: The `buildkitd` builds go through, as `buildctl --addr` takes it: the one the chart deploys
    #: (`global.buildkitd`, S41-13) unless `global.images.buildkitAddress` names another.
    #: The chart renders the daemon as `tranibor-buildkitd` since 0.30.0 (ADR 0226, R6) and always sets this;
    #: the default follows the chart (it named `choregos-buildkitd`, which no chart renders any more).
    buildkit_address: str = "tcp://tranibor-buildkitd:1234"
    #: A directory holding `ca.crt`, `tls.crt` and `tls.key` for mutual TLS with `buildkitd`;
    #: empty speaks plain gRPC, which the chart's NetworkPolicy limits to the orchestrator's pods.
    buildkit_tls_dir: str = ""
    default_model_profiles: dict[str, str] = Field(default_factory=dict)
    #: The gateway model that judges the rubric of a conversation suite (ADR 0140). Empty:
    #: `default_model_profiles["strong"]`, else `["standard"]`, else `platform/standard`.
    conversation_judge_model: str = ""
    #: A conversation suite an installed assistant ships must be played to let a version reach production.
    #: With no model to play it on (no gateway key, or an organisation's own gateway) the promotion is
    #: REFUSED, with the reason. `TRANIBOR_CONVERSATION_SUITES_REQUIRE_MODEL=false` opts out: such a suite
    #: then adds no check (a deployment that gates by other means says so explicitly).
    conversation_suites_require_model: bool = True
    #: The organisation egress allowlist (S39-22, ADR 0066). `TRANIBOR_EGRESS_MODE` is `enforce`,
    #: `warn` (log `egress.would_refuse` and pass) or `off`; empty means `enforce`, and `warn` under
    #: `TRANIBOR_FAKES=1`.
    egress_mode: str = ""
    #: What the cluster's network lets through, per pod family (`api`, `workers`, `runners`), as host
    #: patterns: `TRANIBOR_EGRESS_CEILING='{"api": ["api.github.com"]}'`. An absent or empty family
    #: is unknown: the ceiling is not checked and the organisation's list alone governs.
    egress_ceiling: dict[str, list[str]] = Field(default_factory=dict)
    #: How the console renders "what the platform must still open": `format`, `template` (mustache:
    #: `{{hosts_csv}}`, `{{#hosts}}{{.}}{{/hosts}}`, `{{family}}`, `{{ports}}`, `{{reason}}`,
    #: `{{origin}}`, `{{requested_by}}`, `{{entry}}`, `{{selector}}`), `issueUrl`, `owner`, `entries`.
    egress_platform_change: dict[str, Any] | None = None
    #: Hosts an operator lists so that an organisation's MCP gateway may be plain http or a private
    #: name (ADR 0105): `TRANIBOR_MCP_GATEWAY_INTERNAL_HOSTS`, a JSON list of exact host names. Any
    #: other private or plain-http gateway address is refused when the setting is written.
    mcp_gateway_internal_hosts: list[str] = Field(default_factory=list)
    memory_url: str = "http://localhost:8432"
    #: The store's protocol (S87-17): `s3` (AWS and S3-compatible servers), `azure-blob` or `gcs`.
    object_store_kind: Literal["s3", "azure-blob", "gcs"] = "s3"
    #: `s3://bucket/prefix`, `azblob://container/prefix` or `gs://bucket/prefix` (`memory://` is the fake).
    object_store_url: str = "s3://choregos"
    #: The S3 endpoint (RustFS in development: `http://localhost:9000`), empty for AWS; the account's blob
    #: endpoint for `azure-blob` (`https://<account>.blob.core.windows.net`); empty for Google's, for `gcs`.
    object_store_endpoint: str = ""
    object_store_region: str = "us-east-1"
    #: Static S3 keys; without them the pod's AWS identity is used (EKS IRSA or Pod Identity).
    object_store_access_key: str = ""
    object_store_secret_key: str = ""
    #: The session token of temporary static S3 keys, sent signed as `x-amz-security-token`.
    object_store_session_token: str = ""
    #: `azure-blob`: the account's key or a SAS token; without either, the pod's Azure Workload Identity.
    object_store_account_key: str = ""
    object_store_sas_token: str = ""
    #: The largest file artifact the internal API accepts from a runner, in bytes (ADR 0049).
    artifact_max_bytes: int = 200 * 1024 * 1024

    # Skill scanner (ADR 0095): SkillSpector, offline, beside the gate's own scan (ADR 0050).
    #: `skillspector` runs it on every version a person publishes; `off` (the default outside the
    #: image, where SkillSpector is not installed) keeps the gate's own scan alone.
    skill_scanner: Literal["off", "skillspector"] = "off"
    #: The interpreter of SkillSpector's own environment, built into the API image.
    skillspector_python: str = "/opt/skillspector/bin/python"
    #: A scan runs in a child process, killed past this delay: the version is then held for review.
    skill_scan_timeout_s: float = 120.0
    #: Where OSV's PyPI and npm archives are read from to build the local mirror; empty: no download
    #: (an air-gapped deployment copies a mirror file in, or the dependency check stays incomplete).
    osv_mirror_url: str = "https://osv-vulnerabilities.storage.googleapis.com"
    #: The mirror file, one per API replica, on its `/tmp` volume (about 1 GB with npm).
    osv_mirror_path: str = "/tmp/choregos-osv/osv.sqlite"  # noqa: S108 - the replica's own /tmp volume
    #: How often the mirror is rebuilt, and past which age a scan no longer uses it.
    osv_refresh_hours: float = 24.0
    osv_max_age_hours: float = 72.0

    # Knowledge bases (ADR 0051)
    #: The originals of knowledge documents and of discussions' files go to the object store instead of
    #: PostgreSQL (ADR 0365). Off by default: on, the store holds what a database dump no longer has. Turn it
    #: on once every replica runs a version that knows it; `tranibor-admin originals move` moves the others.
    knowledge_originals_in_object_store: bool = False
    #: Seconds between two passes that delete the objects no document names any more.
    knowledge_originals_sweep_interval_s: float = 60.0
    #: The largest file an upload accepts; a bigger one is refused before it is read in full.
    knowledge_max_upload_mib: int = 20
    #: The largest file a discussion takes (`TRANIBOR_DISCUSSION_FILE_MAX_MIB`). A file is held in memory
    #: while it is checked and converted, one conversion at a time per process; the console refuses above 25.
    discussion_file_max_mib: int = Field(default=25, ge=1, le=50)
    #: How many documents one built-in knowledge base holds (S93-04). Past it an upload or a sync is refused,
    #: and the refusal says so: a corpus larger than a few thousand documents belongs in an external index
    #: (`index_backend: external`, ADR 0291), which has no such ceiling.
    knowledge_max_documents: int = 5000
    #: How many pages one Confluence source keeps per sync; past it the source is refused and names a
    #: `page_id` (S93-04: it was the constant `MAX_PAGES` of the adapter).
    knowledge_confluence_max_pages: int = 5000
    #: How many delta pages of a SharePoint or OneDrive drive one sync follows; a larger drive resumes at
    #: the next sync (S93-04: it was the constant `MAX_PAGES` of the adapter).
    knowledge_graph_max_delta_pages: int = 200
    #: The largest markdown a conversion may produce; past it the document fails, it is not cut.
    knowledge_max_markdown_mib: int = 8
    #: The most rows a workbook's sheet gives once converted; the rest is counted, not shown (S42-09c).
    knowledge_xlsx_rows_per_sheet: int = 2000
    #: A conversion runs in a child process, killed past this delay.
    knowledge_conversion_timeout_s: float = 120.0
    #: The OCR model a base reads its pages without text with, unless the base names another (ADR 0354).
    knowledge_ocr_model: str = "local/tesseract"
    #: How long the local OCR model may take per page, before the batch it is in is stopped.
    knowledge_ocr_timeout_per_page_s: float = 30.0
    #: How long a connector's connection test may take, when it runs on save (S40-05).
    connector_test_timeout_s: float = 10.0
    #: How many conversions run at once in one API replica. One by default: the API pod has one CPU
    #: (S39-26), a second converter would only share it.
    knowledge_conversion_concurrency: int = 1
    #: Distillation in passes (S42-10c, ADR 0082): the corpus is read in parts of at most this many
    #: characters (about 75 k tokens), one model call each.
    knowledge_distill_part_chars: int = 300_000
    #: The most parts one distillation reads; a bigger base is refused, naming its biggest documents.
    knowledge_distill_max_parts: int = 16
    #: The most one distillation may spend, in US dollars, when the model is priced.
    knowledge_distill_budget_usd: float = 10.0
    #: the audit (S88-09, ADR 0346 §4-6): the pairs it judges at most, the neighbours each passage keeps in a
    #: base too big to judge whole, its budget per run, and the output it assumes per judgement
    knowledge_audit_max_pairs: int = 2000
    knowledge_audit_neighbours: int = 8
    knowledge_audit_budget_usd: float = 5.0
    knowledge_audit_output_tokens: int = 200
    #: the judgements go through the gateway's batch API at half the price (ADR 0190); off: one call each
    knowledge_audit_batch: bool = False
    #: a search hit carries the open conflicts its passage is part of (S88-13). Off: ADR 0346 §12 takes it
    #: only once the detector's precision is measured at 0.8 or more; turning it on is that decision
    knowledge_disputed_hits: bool = False
    #: The output a call is assumed to produce, to estimate a cost before spending it.
    knowledge_distill_output_tokens_per_call: int = 6_000
    #: Distil the parts of a base through the gateway's batch API (OpenAI-compatible Files + Batches),
    #: at half the price on every token (S4-09, ADR 0190). Off by default: a batch lasts up to a day, and
    #: the gateway's upstream must serve batches for the distiller's alias (`platform/standard`); when it
    #: refuses, or the gateway has no batch route, the run silently takes the synchronous path.
    knowledge_distill_batch: bool = False
    #: Seconds between two polls of a batch.
    knowledge_distill_batch_poll_seconds: int = 120
    #: `max_tokens` of one batched part (a batch request has no default).
    knowledge_distill_batch_max_tokens: int = 16_000
    #: The gateway model that embeds knowledge chunks, unless `default_model_profiles["embed"]` says.
    knowledge_embedding_model: str = "platform/embed"
    #: The gateway model that reads a question and the best passages together and orders them (ADR 0381).
    #: Empty: no reranking, the order is the fusion's. The organisation's catalogue enables it for `rerank`.
    knowledge_rerank_model: str = ""
    #: How many of the best passages it reads, and how long a search waits for it, in seconds.
    knowledge_rerank_candidates: int = Field(default=10, ge=1, le=100)
    knowledge_rerank_timeout_s: float = Field(default=3.0, gt=0, le=30)
    #: A directory of `<id>.site.md` notes and `<new-id>.md` procedures a deployment adds to the
    #: setup procedures that ship with the platform (ADR 0067). Empty: none.
    procedures_extra: str = ""
    public_url: str = "http://localhost:3000"
    #: Where the phone application of the apps is (S112-57, docs/app-phone.md): the https address of the
    #: `direct` APK, its SHA-256 as `sha256sum` writes it, and its version. All three or none; none: the app's
    #: page says that this server offers no application.
    phone_apk_url: str = ""
    phone_apk_sha256: str = ""
    phone_apk_version: str = ""
    api_url: str = "http://localhost:8000"
    #: The origin pages written by a model are served from (`TRANIBOR_CONTENT_ORIGIN`, ADR 0301 point 3):
    #: `https://content.example.com`, a host routed to this API that nothing else of the platform is reached
    #: by. Empty, the default: no page runs, an html artifact is a download and a diagram is text. Refused at
    #: start-up when it is not an origin, is plain http off this machine, or shares its host with another
    #: setting (`content/origin.py`).
    content_origin: str = ""
    #: Where the native `tranibor` binaries, their `SHA256SUMS` and `manifest.json` lie (S62-07 puts
    #: them there in the API image). An absent directory is a build that bundles no CLI: the download
    #: routes answer 404 and say where the GitHub release is (S62-08, `routers/cli_downloads.py`).
    cli_dir: str = "/opt/tranibor/cli"
    #: Where the native `tranibor-outpost` binaries (the person's runner, four files: Linux and macOS), their
    #: `SHA256SUMS` and `manifest.json` lie (S89-26b puts them there in the API image). An absent
    #: directory is a
    #: build that bundles no runner: `/downloads/outpost/*` answers 404 and says where the release is.
    outpost_dir: str = "/opt/tranibor/outpost"

    # Outposts (ADRs 0147-0149)
    #: `TRANIBOR_OUTPOSTS`, `off` by default (ADR 0147 §12). Off, the outposts' door is not mounted and
    #: creating an outpost or an enrolment token is refused (409 `outposts_disabled`): it is also the
    #: switch that stops every outpost at once. `on` or `off`, or any spelling of a boolean.
    outposts: bool = False
    #: The public origin of the outposts' door (`TRANIBOR_OUTPOSTS_DOOR_URL`, ADR 0148 §8): scheme and
    #: host, no path (`https://outposts.example.com`). It is what an outpost's operator writes as
    #: `control_plane` in the policy file, what an enrolment token is returned with, and what the door
    #: compares a signature's `htu` with. Empty: the deployment declares none.
    outposts_door_url: str = ""
    #: The Ed25519 key the door signs every call it hands over with (`TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY`,
    #: ADR 0148 §13): a PEM private key (PKCS#8), a secret of the installation. Its public half is the
    #: first of the `door_keys` an operator pins. Empty: the door can sign nothing, and no enrolment
    #: token is issued.
    outposts_door_signing_key: str = ""
    #: The installation's VAPID key (`TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY`, ADR 0194 §2): a PEM P-256 private
    #: key, a secret of the installation, never shared between two. Empty: Web Push is off (the key
    #: route answers
    #: 404 and a subscription 409, `web_push_off`). Checked when the settings load: another curve or a broken
    #: key refuses the start.
    web_push_vapid_private_key: str = ""
    #: The RFC 8292 contact (`TRANIBOR_WEB_PUSH_SUBJECT`): a `mailto:` or `https:` URI; the public
    #: URL when empty.
    web_push_subject: str = ""
    #: Seconds between two passes of the Web Push loop (`TRANIBOR_WEB_PUSH_INTERVAL_S`, ADR 0194 §3).
    web_push_interval_s: float = Field(default=15.0, ge=1.0)
    #: Days without a confirmation after which a subscription is stale: sent nothing, then deleted
    #: (`TRANIBOR_WEB_PUSH_CONFIRM_DAYS`, ADR 0194 §6).
    web_push_confirm_days: int = Field(default=30, ge=1)
    #: A step its group may answer tells each member who may decide it, up to this many of them
    #: (`TRANIBOR_NOTICE_GROUP_LIMIT`, ADR 0246's amendment): above it nobody of the group is told one by
    #: one, the project's channels carry it. 0 tells no group member.
    notice_group_limit: int = Field(default=50, ge=0)
    #: Public keys announced beside the one that signs, for a rotation (ADR 0148 §13), as a JSON list
    #: (`TRANIBOR_OUTPOSTS_DOOR_ANNOUNCED_KEYS`): the next key before the door signs with it, the former
    #: one after. Each is the unpadded base64url of 32 raw bytes; three at most, since a policy file
    #: pins four keys.
    outposts_door_announced_keys: list[str] = Field(default_factory=list)
    #: The most requests one instance sends the door in a minute, counted per replica
    #: (`TRANIBOR_OUTPOSTS_DOOR_RATE_PER_MINUTE`, ADR 0148 §9): beyond it the door answers 429
    #: `rate_limited` with `retry_after`. A poll, an answer and a refusal each count for one; 0 lifts
    #: the limit.
    outposts_door_rate_per_minute: int = Field(default=1200, ge=0)
    #: The most calls an outpost, and all the outposts of an organisation, have in flight at once
    #: (`TRANIBOR_OUTPOSTS_CALLS_IN_FLIGHT_PER_OUTPOST`, `…_PER_ORGANISATION`, ADR 0148 §10): a call
    #: counts from the moment it is placed until it is answered, refused or out of time, and one more
    #: is refused where it is admitted, before anything is written.
    outposts_calls_in_flight_per_outpost: int = Field(default=128, ge=1)
    outposts_calls_in_flight_per_organisation: int = Field(default=512, ge=1)
    #: The most calls an outpost, and all the outposts of an organisation, are handed in a minute
    #: (`TRANIBOR_OUTPOSTS_CALLS_PER_MINUTE_PER_OUTPOST`, `…_PER_ORGANISATION`, ADR 0148 §10): counted
    #: over the last sixty seconds from the calls' own rows, where a call is admitted, so every replica
    #: reads the same number; one more is refused before anything is written. A call counts from the
    #: moment it is placed, whatever becomes of it.
    outposts_calls_per_minute_per_outpost: int = Field(default=600, ge=1)
    outposts_calls_per_minute_per_organisation: int = Field(default=2400, ge=1)
    #: `TRANIBOR_PERSONAL_RUNNERS` (ADR 0262 §2): whether a person may enrol their own machines as their
    #: personal runner through `/me/runners`, which answers 404 when it is off. Unset, it follows the
    #: posture: on in a personal installation (`TRANIBOR_ENV=personal`, ADR 0242), off everywhere else; an
    #: operator may set it either way. Read it through `personal_runners_on`. An enrolment token still
    #: needs outposts on (`TRANIBOR_OUTPOSTS`).
    personal_runners: bool | None = None
    #: `TRANIBOR_LENT_SUBSCRIPTIONS` (ADR 0297 §4): whether a person may lend their own model subscription
    #: to the platform's executors, for their own runs, through `/me/lent-subscriptions`, which answers 404
    #: when it is off. Off by default in every posture: the operator who turns it on has read the vendor's
    #: terms for their deployment. The workers read the same variable: off, placement reads no lent token
    #: and a run recorded on one is refused at its start.
    lent_subscriptions: bool = False
    #: `TRANIBOR_CODE_SESSIONS` (ADR 0344 §2): whether a person may open a code session, their coding CLI
    #: under a key of its own or their lent account, through `/me/code-sessions` and
    #: `/orgs/{org}/code-sessions`; both answer 404 when it is off. Off by default in every posture: the
    #: organisation's own setting `code_sessions` is the second lock.
    code_sessions: bool = False
    #: `TRANIBOR_MODEL_DOOR_URL` (ADR 0344 §5): the address a person's machine sends a code session's model
    #: requests to (the model door, routed by the chart to the gateway's inference paths only). Unset: an
    #: organisation-credential session is refused (409 `model_door_not_configured`), a subscription one opens.
    model_door_url: str = ""
    #: `TRANIBOR_CHAT_SOCKET` (ADR 0273 §6): whether this replica opens a Socket Mode connection for each
    #: `slack` chat connector whose mode is `socket`. Unset, it follows the posture: on in a personal
    #: installation (no public address needed), off everywhere else; an operator may set it either way.
    #: Off, no loop starts. Read it through `chat_socket_on`.
    chat_socket: bool | None = None
    #: Seconds between two looks at the organisations' chat connectors, to open, replace or close connections.
    chat_socket_scan_s: float = Field(default=30.0, ge=1.0)

    # Webhooks
    github_webhook_secret: str = ""
    github_app_id: str = ""
    github_app_private_key: str = ""
    #: The App's OAuth client (optional): only needed to prove, on an instance with several
    #: organisations, that the person who installs the App manages that installation (ADR 0073).
    github_app_client_id: str = ""
    github_app_client_secret: str = ""
    #: Shared secret of the unsigned webhooks (ArgoCD, Alertmanager, Jira, GitLab). EMPTY by
    #: default: `verify_shared_secret` then refuses everything, and that is intended: the former
    #: default value was published in this repository, and the chart did not inject it.
    generic_webhook_secret: str = ""
    #: GitLab's own webhook token (optional): accepted beside the shared secret, and the only one under
    #: which a verified member's `/tranibor pause|resume|stop` note runs (ADR 0161, amendment of
    #: 2026-12-10). The shared secret is held by every unsigned sender, so it never carries a command.
    gitlab_webhook_secret: str = ""

    # Miscellaneous
    cors_origins: str = "http://localhost:3000"
    #: Requests per minute and per address on the routes without a principal (`/auth/*`,
    #: `/webhooks/*`), per replica. 0 disables. See `rate_limit.py`.
    rate_limit_per_minute: int = 600
    #: Requests per minute and per address on the CLI downloads (`/downloads/*`, `/cli/install.*`),
    #: public like the probes: each answer can be tens of megabytes. 0 disables. See `rate_limit.py`.
    download_rate_limit_per_minute: int = 60
    #: The networks of the proxies in front of the API, as a JSON list
    #: (`TRANIBOR_TRUSTED_PROXY_CIDRS='["10.0.0.0/8"]'`): the rate limit keys on the address the
    #: nearest trusted proxy saw, the right-most `X-Forwarded-For` entry outside them. Empty: the TCP
    #: peer is the client and `X-Forwarded-For` is ignored.
    trusted_proxy_cidrs: list[str] = Field(default_factory=list)
    #: Used only without `trusted_proxy_cidrs`: the number of proxies in front of the API that each
    #: append one `X-Forwarded-For` entry. 0: the TCP peer is the client.
    trusted_proxy_hops: int = Field(default=0, ge=0, le=10)
    #: What the API does with a request for the run's API (`/api/v1/internal/*`) that arrives under one
    #: of its public hostnames (ADR 0144): `off` (nothing), `warn` (log `internal_api.would_refuse` and
    #: serve it) or `enforce` (answer 404, as an unknown route does). See `internal_api_guard.py`.
    internal_api_guard: Literal["off", "warn", "enforce"] = "warn"
    #: The run doors, as a JSON list (`TRANIBOR_RUN_DOOR_HOSTS='["runs.example.com"]'`): the hostnames
    #: runs call back on when they run outside the cluster. The run's API answers there even when the
    #: name is also a public one.
    run_door_hosts: list[str] = Field(default_factory=list)
    #: Hostnames this API is published under beyond those of `public_url`, `api_url` and `cors_origins`,
    #: as a JSON list (`TRANIBOR_PUBLIC_HOSTS`): the chart passes its ingress hostnames.
    public_hosts: list[str] = Field(default_factory=list)
    #: Where runs call back (`TRANIBOR_INTERNAL_API_URL`, the setting the workers build
    #: `callbacks.api_url` from). The guard reads it so that it never refuses the address runs are sent
    #: to. Empty: `api_url`.
    internal_api_url: str = ""
    #: Where a person's own runner calls back (`TRANIBOR_RUNNER_API_URL`, ADR 0262 §12): the run door the
    #: API writes in the offer of a conversation turn, as the workers write it in a run's. A hosted
    #: deployment that serves personal runners sets it (the chart's `global.outposts.personalRunners`); its
    #: host is one of `run_door_hosts`, or the offer is refused (`no_run_door`). Empty: `internal_api_url`.
    runner_api_url: str = ""
    #: Period of the recomputation of the Prometheus metrics from the database (see `metrics.py`).
    metrics_refresh_seconds: float = 15.0
    #: Period of the series that add up the whole history (`metrics.HISTORY`): their cost grows with it.
    metrics_history_refresh_seconds: float = 300.0
    #: Seconds between two passes of the approved-actions relay, in every replica (ADR 0085).
    action_relay_interval_s: float = 30.0
    #: Seconds between two passes of the assistants' retention purge (S63-16): daily.
    assistant_retention_interval_s: float = 86400.0
    #: Seconds between two passes that open, close and purge the months of usage (ADR 0383): hourly.
    usage_interval_s: float = 3600.0
    #: How many finished months the named activity rows of usage are kept (ADR 0383). The closed figures name
    #: nobody and are kept whatever this says.
    usage_activity_retention_months: int = Field(default=25, ge=1)
    #: The SIEM export of the audit log (S80-05b, ADR 0207): off by default. On, every API replica runs one
    #: loop that ships each audit chain, in order of `seq` and at least once, to the one sink below.
    audit_export: bool = False
    #: `https` (a JSON POST: Splunk HEC, Elastic or OpenSearch `_bulk`, or a generic webhook, by
    #: `audit_export_format`), `syslog` (RFC 5424 over TLS) or `fake` (in memory, `TRANIBOR_FAKES=1` only).
    audit_export_sink: Literal["https", "syslog", "fake"] = "https"
    #: The sink's name, the key of its cursors: another name ships every chain again from entry 1.
    audit_export_name: str = "siem"
    #: `https`: `webhook`, `splunk-hec` or `elastic-bulk`. `syslog`: `rfc5424` or `cef`.
    audit_export_format: str = ""
    audit_export_url: str = ""
    #: The token the receiver wants, from a Secret (`valueFrom.secretKeyRef`), never a plain value.
    audit_export_token: SecretStr = SecretStr("")
    #: The header that carries it and the scheme before it: `Authorization` and `Bearer` by default,
    #: `Splunk` for HEC, `ApiKey` for Elastic; an empty scheme sends the bare token (`X-Api-Key: <token>`).
    audit_export_header: str = "Authorization"
    audit_export_scheme: str = "Bearer"
    #: Splunk's `index` or Elastic's index (empty: the receiver's default, `tranibor-audit` for Elastic).
    audit_export_index: str = ""
    #: A PEM bundle that signs the receiver's certificate, when it is not in the system's roots.
    audit_export_ca_file: str = ""
    audit_export_syslog_host: str = ""
    audit_export_syslog_port: int = 6514
    #: The organisations whose chain is exported, by slug (JSON list); empty: all of them.
    audit_export_orgs: list[str] = Field(default_factory=list)
    #: The platform's chain (sign-ins, tokens) is exported too.
    audit_export_platform: bool = True
    #: Each event also carries `canonical`, the text the hash covers, so a receiver verifies the chain
    #: without re-rendering the payload (a number does not survive every language's floating point).
    audit_export_canonical: bool = True
    #: A label for the deployment, put on every event (`source`).
    audit_export_source: str = "tranibor"
    audit_export_interval_s: float = 10.0
    audit_export_batch: int = 500
    #: Data retention (ADR 0358): days each kind of data is kept, 0 (the default) keeps it for ever. The
    #: floors are in `services.data_retention.KINDS`; the API refuses to start below one. The audit log and
    #: the cost ledger have no rule here.
    data_retention_run_detail_days: int = 0
    data_retention_events_days: int = 0
    data_retention_webhook_days: int = 0
    data_retention_received_days: int = 0
    data_retention_network_days: int = 0
    data_retention_assistant_reads_days: int = 0
    data_retention_interval_s: float = 3600.0
    data_retention_batch: int = 1000
    data_retention_batch_pause_s: float = 0.1
    #: Compact the journal of a run that ended at least this many hours ago (never a live one).
    data_compaction: bool = False
    data_compaction_after_hours: float = 24.0
    #: Seconds between two passes that write the `run.finish` audit entries (ADR 0358).
    run_summary_interval_s: float = 60.0

    #: Retention of the audit log (ADR 0221): entries older than this many days are removed from the front
    #: of each chain, behind a checkpoint. 0 (the default) keeps the log for ever; otherwise at least 30.
    audit_retention_days: int = 0
    #: A longer rule for an organisation, by slug (JSON object of days); never shorter than the deployment's.
    audit_retention_orgs: dict[str, int] = Field(default_factory=dict)
    audit_retention_interval_s: float = 3600.0
    #: The most entries one transaction removes: it holds the chain's head, which writers wait for.
    audit_retention_batch: int = 5000
    #: Tempo's query address, read by the nightly ledger-vs-trace job (`trace_drift.py`, ADR 0018
    #: point 3). Empty: the job refuses to run.
    tempo_url: str = ""
    #: How far a trace's token count may stray from the ledger's before it is a drift: a share of
    #: the ledger's figure, never less than one token.
    trace_drift_tolerance: float = 0.01
    log_level: str = "INFO"
    log_json: bool = True
    fx_usd_eur: float = 0.92
    #: How long a discussion turn's settlement waits for the gateway to have written the turn's calls
    #: (LiteLLM writes its spend logs in batches, a little after the call), in seconds; 0 books what the
    #: loop measured at once (ADR 0289).
    turn_spend_readback_timeout_s: float = 30.0
    #: The pause between two reads of the key's spend while the settlement waits, in seconds.
    turn_spend_readback_step_s: float = 1.5
    #: How long a process told to stop lets the running discussion turns finish before it cancels them, in
    #: seconds. The pod's grace period must be longer (the chart checks it). 0 cancels them at once.
    turn_drain_s: float = Field(default=300.0, ge=0)

    @property
    def cookies_secure(self) -> bool:
        """Whether the session and OIDC cookies carry `Secure`.

        Always in staging/prod; and in any environment whose public or API URL is https, because
        a deployment behind a TLS-terminating ingress is served over HTTPS whatever `env` says
        (a dev tenant on https must not send its session cookie in clear on a stray http hop).
        A personal installation (ADR 0242) is served on http://127.0.0.1 by its loopback door: its
        other cookies follow its URLs here, and its session cookie follows the door each request came
        through (`doors.py`: none on the loopback door, `Secure` on the relay door).
        """
        https = any(u.strip().lower().startswith("https://") for u in (self.public_url, self.api_url))
        return (is_production(self.env) and not is_personal(self.env)) or https

    @property
    def chat_socket_on(self) -> bool:
        """Whether Socket Mode connections are held: `TRANIBOR_CHAT_SOCKET` when set, else the personal
        posture's (ADR 0273 §6)."""
        return is_personal(self.env) if self.chat_socket is None else self.chat_socket

    @property
    def personal_runners_on(self) -> bool:
        """Whether `/me/runners` is served: `TRANIBOR_PERSONAL_RUNNERS` when it is set, otherwise the
        personal posture's (ADR 0262 §2, ADR 0242)."""
        return is_personal(self.env) if self.personal_runners is None else self.personal_runners

    @property
    def deployed(self) -> bool:
        """Whether this instance is reachable as a deployment.

        True in staging/prod, and whatever `env` says when it is served over https (the config and
        the chart both default `env` to dev). S47-02 and S47-13 reuse it.
        """
        return self.cookies_secure

    @model_validator(mode="after")
    def _legacy_decision_routes_are_ones_that_can_be_reopened(self) -> Settings:
        from .decision_session import LEGACY_ROUTES

        unknown = sorted(self.legacy_decision_route_set() - LEGACY_ROUTES)
        if unknown:
            raise ValueError(
                f"TRANIBOR_LEGACY_DECISION_ROUTES names {', '.join(unknown)}: only "
                f"{', '.join(sorted(LEGACY_ROUTES))} can keep accepting an API token (ADR 0154 §7)"
            )
        return self

    def legacy_decision_route_set(self) -> frozenset[str]:
        return frozenset(part.strip() for part in self.legacy_decision_routes.split(",") if part.strip())

    @model_validator(mode="after")
    def _connector_discovery_is_off_or_at_least_a_quarter_hour(self) -> Settings:
        """A schedule tighter than fifteen minutes is load on every server for a drift found minutes sooner
        (ADR 0254 §4): refused at start-up rather than silently raised."""
        interval = self.connector_discovery_interval_s
        if interval != 0 and interval < DISCOVERY_FLOOR_S:
            raise ValueError(
                f"TRANIBOR_CONNECTOR_DISCOVERY_INTERVAL_S: 0 (off) or at least {DISCOVERY_FLOOR_S} seconds"
            )
        return self

    @model_validator(mode="after")
    def _the_catalogue_feed_is_https_with_a_key(self) -> Settings:
        """The catalogue feed is fetched over https and verified under a well-formed key (ADR 0263): a
        typo is refused at start-up, not discovered as a silent fallback to the bundled catalogue."""
        if self.mcp_catalogue_feed_url and not self.mcp_catalogue_feed_url.startswith("https://"):
            raise ValueError("TRANIBOR_MCP_CATALOGUE_FEED_URL: an https:// URL")
        if self.mcp_catalogue_feed_public_key:
            import base64
            import binascii

            try:
                raw = base64.b64decode(self.mcp_catalogue_feed_public_key, validate=True)
            except binascii.Error:
                raw = b""
            if len(raw) != 32:
                raise ValueError("TRANIBOR_MCP_CATALOGUE_FEED_PUBLIC_KEY: 32 bytes of base64 (Ed25519)")
        return self

    @model_validator(mode="after")
    def _product_docs_are_ids_and_addresses(self) -> Settings:
        """An id is written in the slug of a page, and an address is read by the API: a typo is refused at
        start-up, not found as a documentation that never comes."""
        from urllib.parse import urlsplit

        for product, url in self.product_docs.items():
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", product) or product == "tranibor":
                raise ValueError(
                    f"TRANIBOR_PRODUCT_DOCS: `{product}` is not an id (lower-case letters, digits "
                    "and dashes, and not `tranibor`)"
                )
            address = urlsplit(url)
            if address.scheme not in ("http", "https") or not address.hostname or address.username:
                raise ValueError(
                    f"TRANIBOR_PRODUCT_DOCS: {product} needs an http(s) address, without credentials"
                )
        return self

    @model_validator(mode="after")
    def _plugin_server_mirrors_are_prefixes(self) -> Settings:
        """A mirror that is not a prefix would write a reference that loses the digest: refused at
        start-up rather than at the first install."""
        # From the OCI module, not `plugin_servers`: that one loads the MCP client, and the outposts'
        # door served alone builds these settings without loading connectors (test_outpost_door_alone).
        from tranibor_adapters.oci.registry import RegistryError, check_mirrors

        try:
            check_mirrors(self.plugin_servers_image_mirrors)
        except RegistryError as exc:
            raise ValueError(f"TRANIBOR_PLUGIN_SERVERS_IMAGE_MIRRORS: {exc}") from exc
        return self

    @model_validator(mode="after")
    def _plugin_server_private_cidrs_are_well_formed(self) -> Settings:
        """A typo in a private range, or a range that must stay closed, is refused at start-up (ADR 0224
        §6a). The multi-organisation rule is the API's start-up, once the edition is known."""
        from tranibor_adapters.private_egress import check_configuration

        try:
            check_configuration(
                self.plugin_servers_egress_private_cidrs, self.plugin_servers_egress_private_cidrs_by_org
            )
        except ValueError as bad:
            raise ValueError(f"TRANIBOR_PLUGIN_SERVERS_EGRESS_PRIVATE_CIDRS*: {bad}") from bad
        return self

    @model_validator(mode="after")
    def _no_back_door_in_production(self) -> Settings:
        if self.dev_login_enabled and is_production(self.env):
            raise ValueError(
                f"TRANIBOR_DEV_LOGIN_ENABLED=true in {self.env}: the development sign-in "
                "opens the API to anyone who reaches /auth/callback. Refused."
            )
        return self

    @model_validator(mode="after")
    def _the_relink_window_has_an_end(self) -> Settings:
        """A re-link window is temporary (ADR 0164): it has an end, and the end is near."""
        if self.oidc_relink_verified_email:
            raise ValueError(
                "TRANIBOR_OIDC_RELINK_VERIFIED_EMAIL is replaced by TRANIBOR_OIDC_RELINK_UNTIL, the end of a "
                "re-link window (an ISO 8601 instant, at most "
                f"{OIDC_RELINK_MAX_DAYS} days ahead): a switch without an end stays open"
            )
        until = self.oidc_relink_until
        if until is None:
            return self
        if until.tzinfo is None:
            until = self.oidc_relink_until = until.replace(tzinfo=UTC)
        if until - datetime.now(UTC) > timedelta(days=OIDC_RELINK_MAX_DAYS):
            raise ValueError(
                f"TRANIBOR_OIDC_RELINK_UNTIL={until.isoformat()} is more than {OIDC_RELINK_MAX_DAYS} days "
                "ahead: a re-link window is temporary, open a shorter one and extend it if needed"
            )
        return self

    def relink_window_open(self, now: datetime | None = None) -> bool:
        """Whether a sign-in may re-link an account bound to another provider now (ADR 0164)."""
        until = self.oidc_relink_until
        return until is not None and (now or datetime.now(UTC)) < until

    @model_validator(mode="after")
    def _oidc_endpoints_all_or_none(self) -> Settings:
        explicit = [self.oidc_authorization_endpoint, self.oidc_token_endpoint, self.oidc_userinfo_endpoint]
        if any(explicit) and not all(explicit):
            raise ValueError(
                "set TRANIBOR_OIDC_AUTHORIZATION_ENDPOINT, TRANIBOR_OIDC_TOKEN_ENDPOINT and "
                "TRANIBOR_OIDC_USERINFO_ENDPOINT together, or none"
            )
        return self

    @model_validator(mode="after")
    def _internal_port_is_its_own(self) -> Settings:
        if self.internal_port and self.internal_port == self.port:
            raise ValueError(
                "TRANIBOR_INTERNAL_PORT must differ from TRANIBOR_PORT: two listeners, two ports"
            )
        return self

    @model_validator(mode="after")
    def _trusted_proxies_are_networks(self) -> Settings:
        """A typo in a trusted network would silently key every client on the proxy: refused.

        Safe in every process: the worker processes do not set these variables.
        """
        for entry in self.trusted_proxy_cidrs:
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError:
                raise ValueError(f"TRANIBOR_TRUSTED_PROXY_CIDRS: `{entry}` is not a network") from None
        if self.trusted_proxy_cidrs and self.trusted_proxy_hops > 0:
            raise ValueError("set TRANIBOR_TRUSTED_PROXY_CIDRS or TRANIBOR_TRUSTED_PROXY_HOPS, not both")
        return self

    @model_validator(mode="after")
    def _guard_hosts_are_hostnames(self) -> Settings:
        """A URL or a port where a hostname goes would never equal a `Host` header: the door would stay
        shut, or the public name open, without a word. Refused, in every process (the workers set neither)."""
        for name, entries in (
            ("TRANIBOR_RUN_DOOR_HOSTS", self.run_door_hosts),
            ("TRANIBOR_PUBLIC_HOSTS", self.public_hosts),
        ):
            for entry in entries:
                if not HOSTNAME.fullmatch(entry.strip()):
                    raise ValueError(
                        f"{name}: `{entry}` is not a hostname (no scheme, port or path; `*.` may lead)"
                    )
        return self

    @model_validator(mode="after")
    def _the_phone_application_is_offered_whole(self) -> Settings:
        """A file without its digest cannot be checked, a version that is no number is never older than
        another, and the page links to the address: each is refused here rather than shown."""
        offer = {
            "TRANIBOR_PHONE_APK_URL": self.phone_apk_url,
            "TRANIBOR_PHONE_APK_SHA256": self.phone_apk_sha256,
            "TRANIBOR_PHONE_APK_VERSION": self.phone_apk_version,
        }
        if not any(offer.values()):
            return self
        if not all(offer.values()):
            missing = ", ".join(name for name, value in offer.items() if not value)
            raise ValueError(f"{missing}: unset; the three TRANIBOR_PHONE_APK settings go together")
        if not re.fullmatch(r"https://[^\s/]+/\S+", self.phone_apk_url):
            raise ValueError("TRANIBOR_PHONE_APK_URL: the https address of the file")
        self.phone_apk_sha256 = self.phone_apk_sha256.lower()
        if not re.fullmatch(r"[0-9a-f]{64}", self.phone_apk_sha256):
            raise ValueError("TRANIBOR_PHONE_APK_SHA256: 64 hexadecimal digits")
        if not re.fullmatch(r"\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?", self.phone_apk_version):
            raise ValueError("TRANIBOR_PHONE_APK_VERSION: MAJOR.MINOR.PATCH")
        return self

    @model_validator(mode="after")
    def _the_content_origin_is_a_host_of_its_own(self) -> Settings:
        """A content origin that is the console's or the API's would run a model's page on the host that
        holds the session (ADR 0301 point 3): refused here, naming the setting it collides with."""
        try:
            origin = content_origins.parse(self.content_origin)
            if origin is not None:
                content_origins.check_a_host_of_its_own(origin, self._hosts_of_the_platform())
                content_origins.console_origin(self.public_url)
        except ValueError as error:
            raise ValueError(f"{content_origins.SETTING}: {error}") from None
        return self

    def _hosts_of_the_platform(self) -> list[tuple[str, str]]:
        """Every name this deployment says the platform is reached by, with the setting that says it, and
        the identity provider's, which holds the session a person signs in with. A
        custom host the edition verified at run time is not here: `tenant_host.resolve_host` leaves the
        content host out."""
        return [
            ("TRANIBOR_PUBLIC_URL", self.public_url),
            ("TRANIBOR_API_URL", self.api_url),
            ("TRANIBOR_LOOPBACK_URL", self.loopback_url),
            ("TRANIBOR_INTERNAL_API_URL", self.internal_api_url),
            ("TRANIBOR_OUTPOSTS_DOOR_URL", self.outposts_door_url),
            ("TRANIBOR_OIDC_ISSUER", self.oidc_issuer),
            ("TRANIBOR_OIDC_AUTHORIZATION_ENDPOINT", self.oidc_authorization_endpoint),
            ("TRANIBOR_MCP_OAUTH_ISSUER", self.mcp_oauth_issuer),
            *(("TRANIBOR_CORS_ORIGINS", entry) for entry in self.cors_list),
            *(("TRANIBOR_PUBLIC_HOSTS", entry) for entry in self.public_hosts),
            *(("TRANIBOR_RUN_DOOR_HOSTS", entry) for entry in self.run_door_hosts),
        ]

    @property
    def content_origin_declared(self) -> content_origins.ContentOrigin | None:
        """The content origin, in lower case and without a default port; `None` when none is declared."""
        return content_origins.parse(self.content_origin)

    @model_validator(mode="after")
    def _the_web_push_key_is_a_p256_key(self) -> Settings:
        """A key another curve or unreadable would fail at the first push, silently: refused here
        (ADR 0194 §2)."""
        if self.web_push_vapid_private_key:
            try:
                vapid_public_key(self.web_push_vapid_private_key)
            except ValueError as error:
                raise ValueError(f"TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY: {error}") from None
        if self.web_push_subject and not self.web_push_subject.startswith(("mailto:", "https:")):
            raise ValueError("TRANIBOR_WEB_PUSH_SUBJECT: a `mailto:` or `https:` URI")
        return self

    @model_validator(mode="after")
    def _the_outposts_door_is_well_formed(self) -> Settings:
        """An origin with a path would never equal a policy file's `control_plane`, and a key that does
        not parse would leave every outpost refusing every call (`signature_refused`): both are refused
        here, in every process, rather than found by an operator of an outpost. Safe where the settings
        are unset."""
        if self.outposts_door_url and not ORIGIN.fullmatch(self.outposts_door_url):
            raise ValueError(
                "TRANIBOR_OUTPOSTS_DOOR_URL is not an origin: a scheme and a host, no path "
                "(`https://outposts.example.com`)"
            )
        announced = self.outposts_door_announced_keys
        if any(not PUBLIC_KEY.fullmatch(key) for key in announced):
            raise ValueError(
                "TRANIBOR_OUTPOSTS_DOOR_ANNOUNCED_KEYS: each entry is a public key, the unpadded "
                "base64url of its 32 raw bytes"
            )
        if len(announced) > MAX_DOOR_KEYS - 1:
            raise ValueError(
                f"TRANIBOR_OUTPOSTS_DOOR_ANNOUNCED_KEYS: at most {MAX_DOOR_KEYS - 1} keys beside the one "
                f"that signs (a policy file pins {MAX_DOOR_KEYS})"
            )
        signing = None
        if self.outposts_door_signing_key:
            try:
                signing = ed25519_public_key(self.outposts_door_signing_key)
            except ValueError as error:
                raise ValueError(f"TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY: {error}") from None
        if len({signing, *announced} - {None}) != len(announced) + (signing is not None):
            raise ValueError(
                "TRANIBOR_OUTPOSTS_DOOR_ANNOUNCED_KEYS: a key is announced once, and the key that signs "
                "is not announced beside itself"
            )
        return self

    @model_validator(mode="after")
    def _images_named_by_the_operator(self) -> Settings:
        check_image_map("TRANIBOR_JOB_IMAGES", self.job_images, require_digest=self.require_image_digest)
        check_image_map("TRANIBOR_AGENT_IMAGES", self.agent_images, require_digest=self.require_image_digest)
        if len(self.agent_images) > MAX_AGENT_IMAGES:
            # The cap that lets `GET /platform/agent-images` stay a bare array (ADR 0206 section 5).
            raise ValueError(
                f"TRANIBOR_AGENT_IMAGES: {len(self.agent_images)} names, at most {MAX_AGENT_IMAGES} "
                "(the console's picker lists them all)"
            )
        return self

    @model_validator(mode="after")
    def _oauth_clients_the_page_knows(self) -> Settings:
        """A misspelt key (`claude_code`) would show nothing, silently: we refuse."""
        unknown = sorted(set(self.mcp_oauth_clients) - OAUTH_CLIENTS)
        if unknown:
            raise ValueError(
                f"TRANIBOR_MCP_OAUTH_CLIENTS: unknown clients {unknown}; the Integrations page "
                f"knows {sorted(OAUTH_CLIENTS)}"
            )
        return self

    @model_validator(mode="after")
    def _no_unresolved_template(self) -> Settings:
        """A setting whose value is `<no value>` is not a value: it is a template that failed.

        On 2026-09-26, on the dev tenant, `GATEWAY_MASTER_KEY` and `PLATFORM_LLM_KEY` both held the
        string `<no value>`: ten characters, looking like a value. The LiteLLM pod was `1/1
        Running`, the tenant looked healthy, and the gateway answered 401 at the first model call:
        "LiteLLM Virtual Key expected. Received=<no value>". Nothing, anywhere, said that the key
        had never been resolved.

        It is a failure mode of every secret rendered by a Go template, Helm as well as the
        Infisical operator, and it touches the session secret as much as the token keys. We refuse
        to start, in ALL environments: nobody writes `<no value>` on purpose.
        """
        faulty = sorted(
            name
            for name, value in self.__dict__.items()
            if isinstance(value, str) and value.strip() in UNRESOLVED_TEMPLATE
        )
        if faulty:
            # The message stays French: docs/deployment.md tells the operator to look for it.
            raise ValueError(
                f"réglages non résolus : {faulty}. "  # lang: fr-ok
                "Leur valeur est littéralement « <no value> », "  # lang: fr-ok
                "ce qu'un gabarit Go écrit quand la variable n'existe pas — "  # lang: fr-ok
                "la clé n'a jamais été posée. "  # lang: fr-ok
                "Vérifier la source du secret (Infisical, Helm) avant de redémarrer."  # lang: fr-ok
            )
        return self

    @property
    def outposts_door_origin(self) -> str | None:
        """The door's origin as a policy file's `control_plane` names it: scheme and host in lower
        case, a default port left out. `None` when the deployment declares none."""
        if not self.outposts_door_url:
            return None
        scheme, _, host = self.outposts_door_url.lower().partition("://")
        default = {"https": ":443", "http": ":80"}[scheme]
        return f"{scheme}://{host.removesuffix(default)}"

    @property
    def outposts_door_keys(self) -> list[str]:
        """The door's public keys an outpost's operator pins (`door_keys`, ADR 0148 §13): the one that
        signs now first, then the ones announced for a rotation. Empty without a signing key: a
        door that signs nothing has nothing to pin."""
        if not self.outposts_door_signing_key:
            return []
        return [ed25519_public_key(self.outposts_door_signing_key), *self.outposts_door_announced_keys]

    @property
    def bootstrap_admin_emails(self) -> list[str]:
        return [e.strip().lower() for e in self.bootstrap_admins.split(",") if e.strip()]

    @property
    def dev_admins(self) -> set[str]:
        return {e.strip().lower() for e in self.dev_admin_emails.split(",") if e.strip()}

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
