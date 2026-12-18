# SPDX-License-Identifier: Apache-2.0
"""The catalogue of well-known MCP servers, and installing one as a connector (ADR 0065).

An entry is an offer. Listing enables nothing; installing declares an ordinary `mcp` connector of
the organisation through the one door connectors already use, so everything that governs a
connector holds: only the organisation's administrator, the secret by reference, the tools born
closed on the first discovery, the groups, the audit row.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Path, Query, Response, status
from sqlalchemy import select
from tranibor_core import mcp_catalogue as catalogue
from tranibor_core.catalogues import CatalogueError, CatalogueMeta
from tranibor_core.procedures import load as load_procedures
from tranibor_core.procedures import procedure_of_mcp_entry
from tranibor_core.redaction import remember_secret
from tranibor_core.web_search import DataHandling, ceiling_shortfalls

from ..audit import record
from ..config import Settings, get_settings
from ..db.models import Organization, OrgConnector
from ..deps import Config, Db, Me
from ..errors import ApiError, conflict, forbidden, not_found, unprocessable, upstream
from ..rbac import Principal
from ..schemas import (
    CatalogueMetaDto,
    CataloguePermissions,
    ConnectorEnablement,
    McpCatalogueDto,
    McpCatalogueEntryDto,
    McpCatalogueInstall,
    McpCatalogueUserConsent,
    McpOAuthClientRequest,
    McpOAuthDiscoveryDto,
    McpServerIconDto,
    McpServerInfoDto,
    McpServerProbeDto,
    McpServerProbeRequest,
    McpServerToolDto,
    OrgConnectorCreate,
    OrgConnectorDto,
)
from ..secret_store import NO_KEY_MESSAGE, derived_org_name, get_secret_store, store_ref
from ..services import mcp_probe
from ..services.catalogue_rights import (
    SELECTED_PROJECTS,
    CatalogueAction,
    decide,
    projects_where,
    visible_projects,
)
from ..services.catalogues import egress_of
from ..services.connected_accounts import acceptable_endpoint
from ..services.connector_catalogue import enablement_by_connector
from ..services.definitions import ceiling_of
from ..services.egress import egress_scope, ensure_or_409, targets_of_hosts, targets_of_urls
from ..services.mcp_catalogue_feed import status as feed_status
from ..services.mcp_gateway import GATEWAY_TYPE, stored
from ..services.oauth_registration import RegistrationFailure
from ..services.org_connector_access import require_connector_admin
from ..services.organisations import organisation_by_slug
from .org_connectors import declare_org_connector

router = APIRouter(tags=["connectors"])

EntryId = Annotated[str, Path(pattern=r"^[a-z][a-z0-9-]{1,62}$")]


def _site_path() -> str | None:
    return get_settings().mcp_catalogue_extra or None


def _catalogue() -> catalogue.McpCatalogue:
    try:
        return catalogue.load_with_site(_site_path())
    except CatalogueError as refusal:
        raise unprocessable(f"the site MCP catalogue is invalid: {refusal}") from refusal


def _version_of(connector_entry: str) -> tuple[str, str]:
    entry_id, _, version = connector_entry.partition("@")
    return entry_id, version


def per_person_sign_in_refusal(settings: Settings) -> str | None:
    """Why this deployment cannot carry a person's own sign-in at an MCP server, or `None` when it can:
    the authorization server must redirect the person's browser back to the API's callback, which wants an
    `https` address (or a loopback one, which OAuth allows for development)."""
    if settings.fakes:
        return None
    parts = urlsplit(settings.api_url)
    if parts.scheme == "https" or parts.hostname in {"localhost", "127.0.0.1", "::1"}:
        return None
    return (
        f"this deployment's API address ({settings.api_url}) is not https: an authorization server will not "
        "send a person back to it after they sign in. Your operator sets an https address"
    )


def install_routes(
    entry: catalogue.McpEntry, gateway_mode: str | None, settings: Settings | None = None
) -> list[str]:
    """How this organisation can install the entry, `direct` first. An `oauth` entry installs directly
    when the deployment can carry each person's own sign-in (ADR 0135 point 6, ADR 0261)."""
    routes: list[str] = []
    direct = entry.install == "installable" or (
        entry.install == "needs_oauth" and per_person_sign_in_refusal(settings or get_settings()) is None
    )
    if direct and gateway_mode != "required":
        routes.append("direct")
    if gateway_mode in ("available", "required"):
        routes.append("gateway")
    return routes


def _icon_url(org: str, entry: catalogue.McpEntry) -> str | None:
    path = catalogue.icon_file(entry)
    return f"/orgs/{org}/mcp-catalogue/{entry.id}/icon?v={catalogue.icon_digest(path)}" if path else None


def _dto(  # noqa: PLR0913
    org: str,
    entry: catalogue.McpEntry,
    version: str,
    installed: dict[str, list[tuple[str, str]]],
    declared: list[str],
    *,
    can_install: bool,
    install_reason: str | None,
    routes: list[str],
    enable_in: list[str],
    enablement: dict[str, ConnectorEnablement],
) -> McpCatalogueEntryDto:
    here = installed.get(entry.id, [])
    state: Literal["available", "installed", "update"] = "available"
    if here:
        state = "update" if any(v != version for _, v in here) else "installed"
    body = entry.model_dump(mode="json", exclude={"icon"})
    body.update(
        icon_url=_icon_url(org, entry),
        origin=entry.origin,
        install=entry.install,
        state=state,
        installed_as=[name for name, _ in here],
        egress=egress_of(entry.egress_hosts, declared),
        install_routes=routes,
        procedure="connector.mcp.mcp-gateway"
        if routes == ["gateway"]
        else procedure_of_mcp_entry(load_procedures(get_settings().procedures_extra), entry.id),
    )
    here_enablement = [enablement[name] for name, _ in here if name in enablement]
    selected = any(e.availability == SELECTED_PROJECTS for e in here_enablement)
    body["can"] = CataloguePermissions(
        install=can_install and bool(routes),
        configure_projects=[],
        enable_projects=enable_in if selected else [],
    ).model_dump()
    body["cannot_reason"] = install_reason or (None if routes else _refusal_for(entry))
    body["enablement"] = [e.model_dump() for e in here_enablement]
    return McpCatalogueEntryDto.model_validate(body)


async def _installed(session: Db, org_id: str) -> dict[str, list[tuple[str, str]]]:
    rows = (
        await session.execute(
            select(OrgConnector.name, OrgConnector.catalogue_entry).where(
                OrgConnector.org_id == org_id, OrgConnector.catalogue_entry.is_not(None)
            )
        )
    ).all()
    out: dict[str, list[tuple[str, str]]] = {}
    for name, catalogue_entry in rows:
        entry_id, version = _version_of(str(catalogue_entry))
        out.setdefault(entry_id, []).append((name, version))
    return out


def _matches(entry: catalogue.McpEntry, q: str) -> bool:
    needle = q.lower().strip()
    return (
        not needle or needle in " ".join([entry.id, entry.title, entry.publisher, entry.description]).lower()
    )


@router.get("/orgs/{org}/mcp-catalogue", response_model=McpCatalogueDto, operation_id="listMcpCatalogue")
async def list_mcp_catalogue(
    org: str,
    session: Db,
    principal: Me,
    q: Annotated[str | None, Query(max_length=200)] = None,
    category: Annotated[str | None, Query(max_length=40)] = None,
    install: Annotated[Literal["installable", "needs_oauth", "needs_hosting"] | None, Query()] = None,
    official: Annotated[bool | None, Query()] = None,
) -> McpCatalogueDto:
    """The shipped catalogue and what each entry means in this organisation. Its members can read it."""
    seeing = decide(principal, org, CatalogueAction.SEE)
    if not seeing.allowed:
        raise forbidden(seeing.reason or "refused")
    organisation = await organisation_by_slug(session, org)
    loaded = _catalogue()
    declared = get_settings().api_egress_hosts
    installed = await _installed(session, organisation.id)
    version = loaded.meta.catalogue_version
    installing = decide(principal, org, CatalogueAction.INSTALL)
    visible = await visible_projects(session, principal, organisation.id, org)
    enable_in = projects_where(principal, org, CatalogueAction.ENABLE, visible)
    enablement = await enablement_by_connector(session, principal, organisation)
    mode = setting.mode if (setting := stored(organisation)) else None
    entries = [
        _dto(
            org,
            e,
            version,
            installed,
            declared,
            can_install=installing.allowed,
            install_reason=installing.reason,
            routes=install_routes(e, mode),
            enable_in=enable_in,
            enablement=enablement,
        )
        for e in loaded.entries
        if _matches(e, q or "")
        and (category is None or category in e.categories)
        and (install is None or e.install == install)
        and (official is None or e.official is official)
    ]
    return McpCatalogueDto(meta=_meta(loaded.meta), entries=entries)


def _meta(meta: CatalogueMeta) -> CatalogueMetaDto:
    """The catalogue's provenance, and how the last download of the feed went when there is one."""
    body = meta.model_dump()
    if get_settings().mcp_catalogue_feed_url:
        body["sources"] = {**body["sources"], "feed": feed_status() or "not downloaded yet"}
    return CatalogueMetaDto.model_validate(body)


#: A logo is an image and nothing else: no script runs in it, even opened on its own (an SVG is a
#: document), the browser does not guess another type, and no page frames it.
ICON_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; sandbox; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "private, max-age=604800, immutable",
}


@router.get(
    "/orgs/{org}/mcp-catalogue/{entry_id}/icon",
    operation_id="getMcpCatalogueIcon",
    response_class=Response,
    responses={200: {"content": {"image/png": {}, "image/svg+xml": {}}}},
)
async def mcp_catalogue_icon(org: str, entry_id: EntryId, session: Db, principal: Me) -> Response:
    """The vendor's logo of a shipped entry, from the image (ADR 0065): the browser never fetches a
    vendor's site. Its members can read it, like the catalogue."""
    seeing = decide(principal, org, CatalogueAction.SEE)
    if not seeing.allowed:
        raise forbidden(seeing.reason or "refused")
    await organisation_by_slug(session, org)
    entry = _catalogue().by_id(entry_id)
    path = catalogue.icon_file(entry) if entry is not None else None
    if path is None:
        raise not_found("MCP catalogue logo", entry_id)
    media_type = catalogue.ICON_MEDIA_TYPES[path.suffix.lstrip(".")]
    headers = ICON_HEADERS | {"ETag": f'"{catalogue.icon_digest(path)}"'}
    return Response(content=path.read_bytes(), media_type=media_type, headers=headers)


def _consent_config(consent: McpCatalogueUserConsent, name: str) -> dict[str, object]:
    """The connector's `user_consent` declaration (S63-08): the sealed secret is named, never written."""
    settings: dict[str, object] = {
        "authorization_endpoint": consent.authorization_endpoint,
        "token_endpoint": consent.token_endpoint,
        "client_id": consent.client_id,
        "scopes": consent.scopes,
    }
    if consent.revocation_endpoint:
        settings["revocation_endpoint"] = consent.revocation_endpoint
    if consent.client_secret:
        settings["client_secret_ref"] = store_ref(derived_org_name(name, "oauth_client_secret"))
    if consent.resource:
        settings["resource"] = consent.resource
    return {"identity_modes": ["user_consent"], "user_consent": settings}


async def _seal_client_secret(
    session: Db, org_id: str, actor: str, name: str, consent: McpCatalogueUserConsent
) -> None:
    store = get_secret_store()
    if not store.available():
        raise conflict(NO_KEY_MESSAGE)
    assert consent.client_secret is not None
    await store.put(
        session, org_id, derived_org_name(name, "oauth_client_secret"), consent.client_secret, actor
    )


def _refuse(entry: catalogue.McpEntry) -> None:
    if refusal := _refusal_for(entry):
        raise unprocessable(refusal)


def _direct_config(
    entry: catalogue.McpEntry, body: McpCatalogueInstall
) -> tuple[dict[str, object], dict[str, str]]:
    """The connector's configuration and secret references for a direct install. The address is the entry's,
    or the one its `required_settings` form (finding #953): the settings are kept beside it, and its host is
    then checked like any connector's (the platform's network policy, the organisation's egress)."""
    try:
        url = catalogue.resolved_url(entry, body.settings, allow_http=get_settings().fakes)
    except catalogue.SettingRefusedError as refused:
        raise setting_refusal(refused) from refused
    config: dict[str, object] = {"url": url}
    if body.settings:
        config["catalogue_settings"] = {name: value.strip() for name, value in body.settings.items()}
    secret_refs = dict(body.secret_refs)
    if body.user_consent is not None:
        if secret_refs or body.secret_values:
            raise unprocessable("with `user_consent` the server holds no credential of the organisation's")
        config.update(_consent_config(body.user_consent, body.name or entry.id))
    elif entry.auth == "none":
        if secret_refs or body.secret_values:
            raise unprocessable(f"`{entry.id}` takes no credential: `secret_refs` must be empty")
    else:
        if "token" not in secret_refs and "token" not in body.secret_values:
            raise unprocessable(
                f"`{entry.id}` needs a credential: give a reference in `secret_refs.token` "
                "or the value in `secret_values.token`"
            )
        header = entry.auth_header or body.auth_header
        if header and header.lower() != "authorization":
            config["auth_header"] = header
    return config, secret_refs


def setting_refusal(refused: catalogue.SettingRefusedError) -> ApiError:
    """A 422 whose `code` says whether a setting is missing (`mcp_setting_required`) or refused
    (`mcp_setting_invalid`), and whose `errors` point at it."""
    loc: list[str] = ["body", "settings", *([refused.name] if refused.name else [])]
    return unprocessable(
        str(refused),
        errors=[{"code": refused.code, "loc": loc, "msg": str(refused)}],
        extra={"code": refused.code, "setting": refused.name},
    )


#: The 422 `code` of an install refused for the provider's data handling (ADR 0324).
DATA_HANDLING_CODE = "data_handling_exceeds_ceiling"


def _check_data_handling(organisation: Organization, entry: catalogue.McpEntry) -> None:
    """A search provider whose declared data handling is outside the organisation's `web_search` ceiling is
    not installed, by either route: the same queries reach the same provider (finding #787, ADR 0324). An
    unknown value fails every bound that reads it; no `web_search` section sets no bound."""
    if entry.data_handling is None:
        return
    ceiling = ceiling_of(organisation)
    reasons = ceiling_shortfalls(
        DataHandling(**entry.data_handling.model_dump()), ceiling.web_search if ceiling else None
    )
    if reasons:
        detail = f"`{entry.id}` is outside the organisation's web search ceiling: " + "; ".join(reasons)
        raise unprocessable(
            detail,
            errors=[{"code": DATA_HANDLING_CODE, "loc": ["path", "entry_id"], "msg": detail}],
            extra={"code": DATA_HANDLING_CODE, "reasons": reasons},
        )


def _refusal_for(entry: catalogue.McpEntry) -> str | None:
    if entry.install == "needs_oauth":
        refusal = per_person_sign_in_refusal(get_settings())
        if refusal is not None:
            return f"`{entry.id}` signs each person in with OAuth, and {refusal}"
        return (
            f"`{entry.id}` authenticates each user with OAuth, which an organisation connector's own "
            "credential cannot carry: install it with `user_consent` (each person connects their own "
            "account); `POST /orgs/{org}/mcp-servers/oauth-client` registers the platform at its "
            "authorization server and returns it"
        )
    if entry.install == "needs_hosting":
        package = entry.hosting.package if entry.hosting else "a local process"
        return (
            f"`{entry.id}` runs as a local process ({package}): hosting a third party's code is the "
            "operator's decision, not an install button"
        )
    return None


@router.post(
    "/orgs/{org}/mcp-catalogue/{entry_id}/install",
    response_model=OrgConnectorDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="installMcpCatalogueEntry",
)
async def install_mcp_catalogue_entry(
    org: str, entry_id: EntryId, body: McpCatalogueInstall, session: Db, principal: Me
) -> OrgConnectorDto:
    """Declares an `mcp` connector from the entry. Its tools are born closed on the first discovery."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    loaded = _catalogue()
    entry = loaded.by_id(entry_id)
    if entry is None:
        raise not_found("MCP catalogue entry", entry_id)
    _check_data_handling(organisation, entry)
    setting = stored(organisation)
    mode = setting.mode if setting else None
    route = body.route
    consent = body.user_consent
    if consent is not None and (route == "gateway" or entry.install == "needs_hosting"):
        raise unprocessable(
            "`user_consent` calls the server with each person's own token: it needs a hosted remote, "
            "installed directly"
        )
    if route is None and consent is not None:
        route = "direct"
    if route is None:
        gateway_first = mode == "required" or (entry.install != "installable" and mode == "available")
        route = "gateway" if gateway_first else "direct"
    if route == "gateway":
        if body.secret_refs or body.secret_values or body.auth_header:
            raise unprocessable(
                "through the gateway the server's credential is the gateway's: Tranibor stores none"
            )
        if body.settings:
            raise setting_refusal(
                catalogue.SettingRefusedError(
                    catalogue.SETTING_INVALID,
                    sorted(body.settings)[0],
                    "through the gateway the server's address and settings are the gateway's: "
                    "Tranibor stores none",
                )
            )
        return await declare_org_connector(
            session,
            principal,
            organisation,
            OrgConnectorCreate(
                name=body.name or entry.id,
                type=GATEWAY_TYPE,
                kind="mcp",
                config={"server": body.gateway_server or entry.id},
                secret_refs={},
                secret_values={},
                availability=body.availability,
                description=entry.description,
                allow_egress=body.allow_egress,
            ),
            catalogue_entry=f"{entry.id}@{loaded.meta.catalogue_version}",
        )
    if consent is None or entry.install != "needs_oauth":  # ADR 0135 point 6 lifts `needs_oauth`
        _refuse(entry)
    config, secret_refs = _direct_config(entry, body)
    declaration = OrgConnectorCreate(
        name=body.name or entry.id,
        type="mcp",
        kind="mcp",
        config=config,
        secret_refs=secret_refs,
        secret_values=body.secret_values,
        availability=body.availability,
        description=entry.description,
        allow_egress=body.allow_egress,
    )
    declared = await declare_org_connector(
        session,
        principal,
        organisation,
        declaration,
        catalogue_entry=f"{entry.id}@{loaded.meta.catalogue_version}",
    )
    if consent is not None and consent.client_secret:
        await _seal_client_secret(session, organisation.id, principal.email, declaration.name, consent)
    return declared


# ──────────── any remote MCP server: probe it, register at its authorization server (ADR 0261) ────────────


def _server_url(url: str, settings: Settings) -> str:
    """A server address the platform may call: `https` (`http` only under the fakes), a host, no
    user-info, no fragment."""
    cleaned = url.strip()
    if not acceptable_endpoint(cleaned, settings):
        raise unprocessable("the MCP server's address must be an https URL with a host")
    return cleaned


async def _governed[T](
    session: Db,
    principal: Principal,
    organisation: Organization,
    url: str,
    allow_egress: bool,
    settings: Settings,
    call: Callable[[], Awaitable[T]],
) -> T:
    """`call` under the organisation's egress allowlist (ADR 0066). The server's host is checked first; a
    host the call then reaches (its metadata, its authorization server) that the organisation has not
    opened is a 409 `egress_required` naming it, or, with `allow_egress`, opened and asked again. Each
    host is asked for once: a second refusal of the same one is said as it is."""
    origin = f"mcp-server:{url}"
    reason = f"the MCP server at {url}"
    await ensure_or_409(
        session, principal, organisation, targets_of_urls([url]),
        allow_egress=allow_egress, origin=origin, reason=reason, settings=settings,
    )  # fmt: skip
    opened: set[tuple[str, int]] = set()
    while True:
        try:
            # A fresh policy each time: the gate may just have opened a host, in this transaction.
            async with egress_scope(session, organisation, "api", origin, settings):
                return await call()
        except mcp_probe.EgressNeeded as needed:
            refusal = needed.refusal
            target = (refusal.host, refusal.port)
            if target in opened or refusal.reason not in ("org_absent", "org_requested"):
                raise conflict(str(refusal)) from None
            opened.add(target)
            await ensure_or_409(
                session, principal, organisation, targets_of_hosts([target]),
                allow_egress=allow_egress, origin=origin, reason=reason, settings=settings,
            )  # fmt: skip
        except mcp_probe.ProbeFailure as failure:
            raise upstream("mcp", str(failure)) from failure


def _suggested_name(found: mcp_probe.Probe) -> str:
    """A connector name from the server's name, else its host: lower case, dashes, 2 to 63 characters."""
    raw = found.server.name if found.server else (urlsplit(found.url).hostname or "")
    slug = "".join(c if c.isalnum() else "-" for c in raw.lower())
    slug = "-".join(part for part in slug.split("-") if part)
    if not slug[:1].isalpha():
        slug = f"mcp-{slug}".rstrip("-")
    return slug[:63].rstrip("-") if len(slug) >= 2 else "mcp-server"


def _server_dto(server: mcp_probe.ServerInfo | None) -> McpServerInfoDto | None:
    if server is None:
        return None
    return McpServerInfoDto(
        name=server.name,
        title=server.title,
        version=server.version,
        description=server.description,
        website_url=server.website_url,
        icons=[McpServerIconDto(src=i.src, mime_type=i.mime_type, sizes=list(i.sizes)) for i in server.icons],
    )


def _oauth_dto(oauth: mcp_probe.OAuthDiscovery | None) -> McpOAuthDiscoveryDto | None:
    if oauth is None:
        return None
    return McpOAuthDiscoveryDto(
        resource=oauth.resource,
        authorization_server=oauth.authorization_server,
        authorization_endpoint=oauth.authorization_endpoint,
        token_endpoint=oauth.token_endpoint,
        registration_endpoint=oauth.registration_endpoint,
        revocation_endpoint=oauth.revocation_endpoint,
        resource_metadata_url=oauth.resource_metadata_url,
        scopes=list(oauth.scopes),
        pkce=oauth.pkce,
        dynamic_registration=oauth.dynamic_registration,
        redirect_uri=oauth.redirect_uri,
        problem=oauth.problem,
    )


def _probe_dto(found: mcp_probe.Probe, settings: Settings) -> McpServerProbeDto:
    host = urlsplit(found.url).hostname or ""
    refusal = per_person_sign_in_refusal(settings)
    tools = (
        [McpServerToolDto(name=t.name, title=t.title, description=t.description, read_only=t.read_only)
         for t in found.tools]
        if found.tools is not None
        else None
    )  # fmt: skip
    return McpServerProbeDto(
        url=found.url,
        host=host,
        suggested_name=_suggested_name(found),
        auth=found.auth,
        server=_server_dto(found.server),
        protocol_version=found.protocol_version,
        instructions=found.instructions,
        tools=tools,
        tool_count=found.tool_count,
        oauth=_oauth_dto(found.oauth),
        egress=egress_of([host], settings.api_egress_hosts),
        per_person_sign_in=refusal is None,
        per_person_sign_in_reason=refusal,
    )


@router.post("/orgs/{org}/mcp-servers/probe", response_model=McpServerProbeDto, operation_id="probeMcpServer")
async def probe_mcp_server(
    org: str, body: McpServerProbeRequest, session: Db, principal: Me, settings: Config
) -> McpServerProbeDto:
    """Asks a remote MCP server what it is, unauthenticated, before anything is declared (ADR 0261): its
    name, title and icons, its tools when it needs no credential, and how a person signs in to it when it
    refuses. Declares nothing; the organisation's administrator only."""
    require_connector_admin(principal, org)
    organisation = await organisation_by_slug(session, org)
    url = _server_url(body.url, settings)
    found = await _governed(
        session, principal, organisation, url, body.allow_egress, settings,
        lambda: mcp_probe.probe(url, settings),
    )  # fmt: skip
    return _probe_dto(found, settings)


@router.post(
    "/orgs/{org}/mcp-servers/oauth-client",
    response_model=McpCatalogueUserConsent,
    operation_id="registerMcpOAuthClient",
)
async def register_mcp_oauth_client(
    org: str, body: McpOAuthClientRequest, session: Db, principal: Me, settings: Config
) -> McpCatalogueUserConsent:
    """Registers the platform as an OAuth client at the authorization server the MCP server names
    (RFC 7591), and returns the `user_consent` an install takes (ADR 0261). A secret the server issues
    anyway is returned this once, for the install to seal it. The organisation's administrator only."""
    require_connector_admin(principal, org)
    refusal = per_person_sign_in_refusal(settings)
    if refusal is not None:
        raise unprocessable(refusal)
    organisation = await organisation_by_slug(session, org)
    url = _server_url(body.url, settings)
    found = await _governed(
        session, principal, organisation, url, body.allow_egress, settings,
        lambda: mcp_probe.probe(url, settings),
    )  # fmt: skip
    oauth = found.oauth
    if oauth is None:
        what = (
            "answers without a credential" if found.auth == "none" else "takes a key, not a person's sign-in"
        )
        raise unprocessable(
            f"the MCP server at {url} {what}: there is no authorization server to register at"
        )
    if oauth.problem:
        raise unprocessable(oauth.problem)
    if not oauth.dynamic_registration:
        raise unprocessable(
            f"the authorization server {oauth.authorization_server} offers no dynamic client registration: "
            f"register a client there whose redirect URI is {oauth.redirect_uri}, then install with its "
            "client id (and secret)"
        )
    try:
        registered = await _governed(
            session, principal, organisation, url, body.allow_egress, settings,
            lambda: mcp_probe.register(oauth, settings),
        )  # fmt: skip
    except RegistrationFailure as failure:
        raise upstream("mcp", str(failure)) from failure
    if registered.client_secret:
        remember_secret(registered.client_secret)
    await record(
        session,
        principal,
        "mcp_server.oauth_client_registered",
        org_id=organisation.id,
        target_type="mcp_server",
        target_id=url,
        authorization_server=oauth.authorization_server,
        client_id=registered.client_id,
        confidential=registered.client_secret is not None,
    )
    return McpCatalogueUserConsent(
        authorization_endpoint=oauth.authorization_endpoint,
        token_endpoint=oauth.token_endpoint,
        client_id=registered.client_id,
        client_secret=registered.client_secret,
        scopes=list(oauth.scopes),
        revocation_endpoint=oauth.revocation_endpoint,
        resource=oauth.resource,
    )
