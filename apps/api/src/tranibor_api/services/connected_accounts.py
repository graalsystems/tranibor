# SPDX-License-Identifier: Apache-2.0
"""A person's connected accounts: the `user_consent` identity mode (ADR 0135 points 1, 3, 4, 6; S63-08).

A connector declares the mode and the source's OAuth settings in its configuration, beside the modes of
S63-07:

    identity_modes: [user_consent]
    user_consent:
      authorization_endpoint: https://source.example/oauth/authorize
      token_endpoint: https://source.example/oauth/token
      revocation_endpoint: https://source.example/oauth/revoke      # optional
      client_id: choregos
      client_secret_ref: store:connector/source/oauth_client_secret  # optional (a public client has none)
      scopes: [read]

The person consents once (`begin`, `complete`: authorization code with PKCE `S256`, a signed state, the
verifier in a signed cookie bound to the state by a nonce). The refresh token is sealed (ADR 0058) at
`user/<id>/consent/<connector>`; the table row holds its name, never the token, and no route returns it.
A call draws an access token from it, used for that call only (`consented_token`). A source that sends no
refresh token but an access token that lives for days (LinkedIn gives 60 days to an ordinary application)
is connected until that token ends: it is sealed at `user/<id>/consent-access/<connector>`, and the person
connects again when it does (ADR 0388). Without an account the call fails with `account_not_connected` and
the console's connect URL; there is no fallback to the connector's own identity. Disconnecting revokes at the
source when it has a revocation endpoint and deletes the sealed secret at once.
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from urllib.parse import quote_plus, urlencode, urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.http.egress import guarded
from tranibor_core import secrets as core_secrets
from tranibor_core import utcnow
from tranibor_core.redaction import remember_secret
from tranibor_core.secrets import SecretNotFound, is_store_reference

from ..audit import record
from ..config import Settings, get_settings
from ..db.models import ConnectedAccount, Organization, OrgConnector
from ..db.session import name_the_user, outside_the_transaction, session_scope
from ..errors import conflict, not_found, unprocessable
from ..rbac import Principal
from ..secret_store import SecretStoreUnavailable, derived_org_name, get_secret_store, store_ref
from ..security import read_session, sign_session
from .budgets import lock_budget_scopes
from .catalogue_rights import exclusive_refusal
from .egress import egress_scope, egress_scope_for_org
from .identity_exchange import USER_EXCHANGE, IdentityUnavailable, supports_identity

USER_CONSENT: Final = "user_consent"
#: The typed tool error of a `user_consent` need without a usable account.
NOT_CONNECTED: Final = "account_not_connected"
HANDSHAKE_COOKIE: Final = "tranibor_consent"
HANDSHAKE_S: Final = 600
_STATE_PURPOSE: Final = "consent-state"
_COOKIE_PURPOSE: Final = "consent-handshake"
CALLBACK_PATH: Final = "/api/v1/me/connected-accounts/callback"
#: The shortest life of an access token sealed for lack of a refresh token (ADR 0388). Under it, a source that
#: sent none was asked for the wrong scope, and the person would have to connect again within the day.
LASTING_ACCESS_S: Final = 7 * 24 * 3600
#: An access token this close to its end is not used: the call would reach the source with a dead one.
ACCESS_MARGIN: Final = timedelta(minutes=2)
CONNECTED: Final = "connected"
RECONNECT: Final = "reconnect"

_TRANSPORT: list[httpx.AsyncBaseTransport] = []


def set_consent_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """For tests: the transport the calls to a source's authorization server go through."""
    _TRANSPORT.clear()
    if transport is not None:
        _TRANSPORT.append(transport)


def _transport(settings: Settings) -> httpx.AsyncBaseTransport | None:
    if _TRANSPORT:
        return _TRANSPORT[0]
    if settings.fakes:
        from tranibor_adapters.fakes.oauth_provider import current_fake_oauth_provider

        return current_fake_oauth_provider().transport()
    return None


class AccountNotConnected(Exception):  # noqa: N818 - a named lack, rendered as a typed tool error
    """The person has no usable account at this source: the call is not made, under any identity."""

    def __init__(self, connector: str, message: str, connect_url: str) -> None:
        super().__init__(message)
        self.connector = connector
        self.connect_url = connect_url


class ConsentFailure(Exception):  # noqa: N818 - the source's refusal; `code` is its error, never a token
    def __init__(self, code: str, status: int = 0) -> None:
        super().__init__(f"the source's authorization server answered {status or 'nothing'}: {code}")
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class ConsentSettings:
    authorization_endpoint: str
    token_endpoint: str
    client_id: str
    scopes: tuple[str, ...]
    revocation_endpoint: str | None = None
    client_secret_ref: str | None = None
    #: the resource the token is for (RFC 8707): an MCP server's URL, sent with the authorization and token
    #: requests when the connector names it, as the MCP authorization spec asks a client to
    resource: str | None = None
    #: whether the authorization code is bound with PKCE. A connector says `pkce: false` for a source that
    #: refuses the verifier from a web application (LinkedIn: `invalid_client`), and only with a client secret
    #: (ADR 0388)
    pkce: bool = True


def acceptable_endpoint(url: str, settings: Settings) -> bool:
    """An endpoint the platform calls or sends the person's browser to: `https` (`http` only under the
    fakes), a host, no user-info, no fragment. `javascript:`, `data:` and `file:` never pass: the console
    follows `authorization_url`."""
    parsed = urlparse(url)
    scheme_ok = parsed.scheme == "https" or (parsed.scheme == "http" and settings.fakes)
    return (
        scheme_ok
        and bool(parsed.hostname)
        and not parsed.username
        and not parsed.password
        and not parsed.fragment
    )


def consent_settings(connector: Any) -> ConsentSettings | None:
    """The connector's OAuth settings, when it declares `user_consent`, they are complete and their
    endpoints acceptable (`acceptable_endpoint`)."""
    config = getattr(connector, "config", None) or {}
    declared = config.get("identity_modes")
    if not isinstance(declared, list) or USER_CONSENT not in declared:
        return None
    raw = config.get("user_consent")
    if not isinstance(raw, dict):
        return None
    fields = {k: raw.get(k) for k in ("authorization_endpoint", "token_endpoint", "client_id")}
    if not all(isinstance(v, str) and v for v in fields.values()):
        return None
    scopes = raw.get("scopes")
    revocation = raw.get("revocation_endpoint")
    secret = raw.get("client_secret_ref")
    resource = raw.get("resource")
    endpoints = [str(fields["authorization_endpoint"]), str(fields["token_endpoint"])]
    if isinstance(revocation, str) and revocation:
        endpoints.append(revocation)
    if not all(acceptable_endpoint(url, get_settings()) for url in endpoints):
        return None
    pkce = raw.get("pkce") is not False
    if not pkce and not (isinstance(secret, str) and secret):
        return None  # a public client without PKCE: a stolen code would be enough to connect as the person
    return ConsentSettings(
        authorization_endpoint=str(fields["authorization_endpoint"]),
        token_endpoint=str(fields["token_endpoint"]),
        client_id=str(fields["client_id"]),
        scopes=tuple(str(s) for s in scopes) if isinstance(scopes, list) else (),
        revocation_endpoint=str(revocation) if isinstance(revocation, str) and revocation else None,
        client_secret_ref=str(secret) if isinstance(secret, str) and secret else None,
        resource=str(resource) if isinstance(resource, str) and resource else None,
        pkce=pkce,
    )


def _resource(declared: ConsentSettings) -> dict[str, str]:
    return {"resource": declared.resource} if declared.resource else {}


def provider_digest(connector: Any, declared: ConsentSettings) -> str:
    """What a person consented TO: the authorization server, the client and the source's address. The
    refresh token is sent to these, and the access token to the source: when an editor of the connector
    changes one, the account is not used (and nothing is sent to the new address) until the person
    connects again."""
    config = getattr(connector, "config", None) or {}
    canonical = json.dumps(
        [
            declared.authorization_endpoint,
            declared.token_endpoint,
            declared.revocation_endpoint or "",
            declared.client_id,
            str(config.get("url") or ""),
        ]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def supports_consent(connector: Any) -> bool:
    return consent_settings(connector) is not None


def refresh_secret_name(user_id: str, connector: str) -> str:
    return f"user/{user_id}/consent/{connector}"


def access_secret_name(user_id: str, connector: str) -> str:
    """The sealed ACCESS token of a source that sends no refresh token (ADR 0388)."""
    return f"user/{user_id}/consent-access/{connector}"


def holds_an_access_token(row: ConnectedAccount) -> bool:
    """Whether the account is an access token kept until it ends, rather than a refresh token."""
    return row.secret_ref == store_ref(access_secret_name(row.user_id, row.connector))


def _access_ended(row: ConnectedAccount) -> bool:
    """An access token kept as such has an end; without one it is not used."""
    if not holds_an_access_token(row):
        return False
    if row.expires_at is None:
        return True
    ends = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=UTC)
    return ends - ACCESS_MARGIN <= utcnow()


def ends_at(row: ConnectedAccount) -> datetime | None:
    """When the person has to connect again: the end of an access token kept for a source that renews none.
    None for a source that renews: `expires_at` is then the end of one access token, an hour away and of no
    concern to the person."""
    return row.expires_at if holds_an_access_token(row) else None


async def take_sealed_token(session: AsyncSession, org_id: str, row: ConnectedAccount) -> str | None:
    """The account's sealed token, deleted from the store: what ends a connection, whoever ends it."""
    store = get_secret_store()
    found: str | None = None
    for name in (
        refresh_secret_name(row.user_id, row.connector),
        access_secret_name(row.user_id, row.connector),
    ):
        try:
            found = found or (await store.get_many(session, org_id, [name])).get(name)
        except (SecretNotFound, SecretStoreUnavailable):
            continue
    for name in (
        refresh_secret_name(row.user_id, row.connector),
        access_secret_name(row.user_id, row.connector),
    ):
        await store.delete(session, org_id, name)
    return found


def _granted(answered: Any, asked: tuple[str, ...]) -> list[str]:
    """The scopes the source granted: separated by spaces (RFC 6749), or by commas where every part is a scope
    that was asked (LinkedIn); the ones asked when it does not say."""
    said = str(answered or "").split()
    parts = [part for item in said for part in item.split(",") if part]
    return (parts if parts and set(parts) <= set(asked) else said) or list(asked)


def _lasting_access(body: dict[str, Any]) -> str | None:
    """The access token of a response without a refresh token, when it lives long enough to be kept."""
    access, life = body.get("access_token"), body.get("expires_in")
    if not isinstance(access, str) or not access or isinstance(life, bool):
        return None
    try:
        seconds = int(life or 0)
    except (TypeError, ValueError):
        return None
    return access if seconds >= LASTING_ACCESS_S else None


def connect_url(
    org_slug: str,
    connector: str,
    settings: Settings | None = None,
    *,
    back: str | None = None,
    console: str | None = None,
) -> str:
    """The console's page that starts the consent: what `account_not_connected` hands the person. `back` is
    the console path that asked for the account: the page keeps it in the person's own tab, checks it is a
    path of the console and returns there once the account is connected. The API never redirects to it.
    `console` is the organisation's own console address, where a link sent to the person opens."""
    base = (console or (settings or get_settings()).public_url).rstrip("/")
    query = {"org": org_slug} | ({"return": back} if back else {})
    return f"{base}/me/connected-accounts/{connector}/connect?{urlencode(query)}"


def redirect_uri(settings: Settings | None = None) -> str:
    return (settings or get_settings()).api_url.rstrip("/") + CALLBACK_PATH


def own_secret_reference(connector: str) -> str:
    """The one `store:` reference a connector's OAuth client secret may carry: the one the catalogue install
    derives. Any other would read another person's token or another connector's key and send it, as the
    client secret, to the token endpoint the connector's editor names."""
    return store_ref(derived_org_name(connector, "oauth_client_secret"))


async def _client_secret(
    session: AsyncSession, org_id: str, settings: ConsentSettings, connector: str
) -> str:
    reference = settings.client_secret_ref
    if not reference:
        return ""
    if is_store_reference(reference) and reference != own_secret_reference(connector):
        raise IdentityUnavailable("the source's OAuth client secret reference is not this connector's own")
    try:
        if is_store_reference(reference):
            name = reference.split(":", 1)[1]
            value = (await get_secret_store().get_many(session, org_id, [name]))[name]
        else:
            value = core_secrets.resolve(reference)
    except (SecretNotFound, SecretStoreUnavailable, core_secrets.InvalidReference) as failure:
        raise IdentityUnavailable("the source's OAuth client secret cannot be read") from failure
    remember_secret(value)
    return value


async def _post(url: str, form: dict[str, str], client_secret: str, *, check: bool = True) -> dict[str, Any]:
    """A request to the source's authorization server. The client's secret goes in the form; a server that
    answers 401 to it is asked once more with HTTP Basic, which RFC 6749 §2.3.1 makes every server accept and
    some accept alone. A client refused at the door has consumed neither its code nor its refresh token."""
    data = {**form, "client_secret": client_secret} if client_secret else dict(form)
    headers = {"Accept": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=10, transport=guarded(_transport(get_settings()))) as http:
            response = await http.post(url, data=data, headers=headers)
            if client_secret and response.status_code == 401:
                basic = httpx.BasicAuth(quote_plus(form["client_id"]), quote_plus(client_secret))
                response = await http.post(url, data=form, headers=headers, auth=basic)
    except httpx.HTTPError as failure:
        raise ConsentFailure("unreachable") from failure
    try:
        body = response.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    if check and (response.status_code >= 400 or not body.get("access_token")):
        raise ConsentFailure(str(body.get("error") or "invalid_response")[:80], response.status_code)
    return body


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


async def connector_of(session: AsyncSession, org_id: str, name: str) -> OrgConnector:
    """The connector a person connects an account to."""
    found = (
        await session.execute(
            select(OrgConnector).where(OrgConnector.org_id == org_id, OrgConnector.name == name)
        )
    ).scalar_one_or_none()
    if found is None:
        raise not_found("Connector", name)
    if found.exclusive_project_id is not None:  # one project's, no person's account (ADR 0393)
        raise exclusive_refusal(name)
    return found


async def _member_org(session: AsyncSession, principal: Principal, org: str) -> Organization:
    from .organisations import organisation_by_slug

    if org not in principal.org_roles:
        raise not_found("Organisation", org)
    return await organisation_by_slug(session, org)


async def begin(
    session: AsyncSession, principal: Principal, org: str, connector_name: str
) -> tuple[str, str]:
    """`(authorization URL, handshake cookie)` for the person to consent at the source."""
    organisation = await _member_org(session, principal, org)
    connector = await connector_of(session, organisation.id, connector_name)
    declared = consent_settings(connector)
    settings = get_settings()
    if declared is None and supports_identity(connector, USER_EXCHANGE):
        # ADR 0277: this source reads with the person's sign-in, not an account of its own; connecting is
        # signing in to the platform again, which reseals the token the exchange draws from. The console's
        # own address brings the person back; no handshake cookie is needed.
        console = settings.public_url.rstrip("/")
        back = f"{console}/me/connected-accounts?{urlencode({'connected': connector_name})}"
        return f"{settings.api_url.rstrip('/')}/api/v1/auth/login?{urlencode({'redirect_to': back})}", ""
    if declared is None:
        raise unprocessable(f"`{connector_name}` does not declare the `user_consent` identity")
    nonce = secrets.token_urlsafe(24)
    verifier, challenge = _pkce()
    expiry = int(time.time()) + HANDSHAKE_S
    state = sign_session(
        {"u": principal.user_id, "o": organisation.id, "c": connector_name, "n": nonce, "exp": expiry},
        settings,
        purpose=_STATE_PURPOSE,
    )
    cookie = sign_session({"n": nonce, "v": verifier, "exp": expiry}, settings, purpose=_COOKIE_PURPOSE)
    query = {
        "response_type": "code",
        "client_id": declared.client_id,
        "redirect_uri": redirect_uri(settings),
        "state": state,
    }
    if declared.pkce:
        query |= {"code_challenge": challenge, "code_challenge_method": "S256"}
    if declared.scopes:
        query["scope"] = " ".join(declared.scopes)
    if declared.resource:
        query["resource"] = declared.resource
    separator = "&" if "?" in declared.authorization_endpoint else "?"
    return f"{declared.authorization_endpoint}{separator}{urlencode(query)}", cookie


def _subject_of(body: dict[str, Any]) -> str | None:
    """The person's `sub` at the source, from the ID token when it sends one (not verified: it comes
    straight from the token endpoint over TLS, and is journaled, never trusted for access)."""
    token = body.get("id_token")
    if not isinstance(token, str) or token.count(".") != 2:
        return None
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (ValueError, UnicodeDecodeError):
        return None
    sub = claims.get("sub") if isinstance(claims, dict) else None
    return str(sub)[:320] if sub else None


async def complete(
    session: AsyncSession, principal: Principal, *, code: str, state: str, cookie: str
) -> ConnectedAccount:
    """The callback: checks the state and the handshake, exchanges the code, seals the refresh token."""
    settings = get_settings()
    claims = read_session(state, settings, purpose=_STATE_PURPOSE)
    handshake = read_session(cookie, settings, purpose=_COOKIE_PURPOSE) if cookie else None
    if claims is None or handshake is None or claims.get("n") != handshake.get("n"):
        raise unprocessable("the consent handshake is invalid or expired: start again")
    if claims.get("u") != principal.user_id:
        raise unprocessable("this consent was started by someone else")
    organisation = (await session.get(Organization, str(claims["o"]))) or None
    if organisation is None or organisation.slug not in principal.org_roles:
        raise not_found("Organisation", str(claims["o"]))
    name = str(claims["c"])
    connector = await connector_of(session, organisation.id, name)
    declared = consent_settings(connector)
    if declared is None:
        raise unprocessable(f"`{name}` does not declare the `user_consent` identity")
    try:
        secret = await _client_secret(session, organisation.id, declared, name)
    except IdentityUnavailable as unavailable:
        raise unprocessable(str(unavailable)) from unavailable
    try:
        # The callback runs under the organisation's egress allowlist like any call to a source.
        async with egress_scope(session, organisation, "api", f"oauth:{name}"):
            body = await _post(
                declared.token_endpoint,
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri(settings),
                    "client_id": declared.client_id,
                    **({"code_verifier": str(handshake["v"])} if declared.pkce else {}),
                    **_resource(declared),
                },
                secret,
            )
    except ConsentFailure as refused:
        raise unprocessable(f"the source refused the authorization code ({refused.code})") from refused
    refresh = body.get("refresh_token")
    secret_name, other = (
        refresh_secret_name(principal.user_id, name),
        access_secret_name(principal.user_id, name),
    )
    if isinstance(refresh, str) and refresh:
        kept = refresh
    else:
        access = _lasting_access(body)
        if access is None:
            raise unprocessable("the source sent no refresh token: ask for an offline scope")
        kept, secret_name, other = access, other, secret_name
    store = get_secret_store()
    if not store.available():
        raise conflict("no secrets key is configured: the source's token cannot be sealed")
    # The former token is forgotten here and not revoked at the source: a source may end the whole grant with
    # one of its tokens (RFC 7009 §2.1), the connection made a moment ago included (ADR 0388 point 4).
    await store.put(session, organisation.id, secret_name, kept, principal.user_id)
    await store.delete(session, organisation.id, other)  # a former connection of the other kind
    granted = _granted(body.get("scope"), declared.scopes)
    row = await _account(session, organisation.id, principal.user_id, name)
    if row is None:
        row = ConnectedAccount(org_id=organisation.id, user_id=principal.user_id, connector=name)
        session.add(row)
    row.secret_ref = store_ref(secret_name)
    row.mode = USER_CONSENT
    row.provider_digest = provider_digest(connector, declared)
    row.scopes = granted
    row.subject = _subject_of(body)
    row.status = CONNECTED
    row.expires_at = (
        utcnow() + timedelta(seconds=int(body.get("expires_in") or 0)) if body.get("expires_in") else None
    )
    await session.flush()
    # The person gave the platform a way into their own data: who, which source, which rights. Never the
    # token, nor the account's name at the source, which the chain could not forget.
    await record(
        session,
        principal,
        "connected_account.connect",
        org_id=organisation.id,
        target_type="connected_account",
        target_id=row.id,
        name=name,
        scopes=granted,
    )
    return row


async def _account(
    session: AsyncSession, org_id: str, user_id: str, connector: str
) -> ConnectedAccount | None:
    return (
        await session.execute(
            select(ConnectedAccount).where(
                ConnectedAccount.org_id == org_id,
                ConnectedAccount.user_id == user_id,
                ConnectedAccount.connector == connector,
            )
        )
    ).scalar_one_or_none()


def state_of(row: ConnectedAccount) -> str:
    """`connected`, or `reconnect` once the source refused the token or the access token kept has ended."""
    return RECONNECT if row.status != CONNECTED or _access_ended(row) else CONNECTED


async def account_state(
    session: AsyncSession, org_id: str, user_id: str, connector: OrgConnector
) -> str | None:
    """`connected`, `reconnect` or None (no account, or the connector's settings changed since it was made,
    which is a reconnection) of the person's `user_consent` account at `connector`."""
    declared = consent_settings(connector)
    row = await _account(session, org_id, user_id, connector.name)
    if row is None or declared is None:
        return None
    if state_of(row) != CONNECTED:
        return RECONNECT
    return RECONNECT if row.provider_digest != provider_digest(connector, declared) else CONNECTED


async def account_ends_at(
    session: AsyncSession, org_id: str, user_id: str, connector: str
) -> datetime | None:
    """When the person has to connect this account again (`ends_at`), with its zone."""
    row = await _account(session, org_id, user_id, connector)
    ends = ends_at(row) if row is not None else None
    return ends if ends is None or ends.tzinfo else ends.replace(tzinfo=UTC)


async def accounts_of(session: AsyncSession, principal: Principal) -> list[tuple[str, ConnectedAccount]]:
    """`(organisation slug, account)` of the caller's own accounts."""
    rows = (
        await session.execute(
            select(ConnectedAccount, Organization.slug)
            .join(Organization, Organization.id == ConnectedAccount.org_id)
            .where(ConnectedAccount.user_id == principal.user_id)
            .order_by(Organization.slug, ConnectedAccount.connector)
        )
    ).all()
    return [(slug, account) for account, slug in rows]


async def disconnect(session: AsyncSession, principal: Principal, org: str, connector_name: str) -> None:
    """Revokes at the source when it offers it, deletes the sealed secret and the row, at once."""
    organisation = await _member_org(session, principal, org)
    row = await _account(session, organisation.id, principal.user_id, connector_name)
    if row is None:
        raise not_found("Connected account", connector_name)
    account_id = row.id
    await forget_account(session, organisation.id, principal.user_id, row)
    await record(
        session,
        principal,
        "connected_account.disconnect",
        org_id=organisation.id,
        target_type="connected_account",
        target_id=account_id,
        name=connector_name,
    )


async def forget_account(session: AsyncSession, org_id: str, user_id: str, row: ConnectedAccount) -> None:
    """End one person's connection: the sealed secret and the row go at once, and the token is revoked at its
    source when the source offers it. What `disconnect` does for its caller, and what merging two accounts
    does for the one it retires (ADR 0325): a credential is never moved to another person."""
    connector_name = row.connector
    connector = await session.scalar(
        select(OrgConnector).where(OrgConnector.org_id == org_id, OrgConnector.name == connector_name)
    )
    # Local deletion first and unconditional: the source being down never keeps a token alive here.
    token = await take_sealed_token(session, org_id, row)
    await session.delete(row)
    await session.flush()
    if connector is not None:
        await revoke_at_source(session, org_id, connector, row, token)


async def revoke_at_source(
    session: AsyncSession,
    org_id: str,
    connector: OrgConnector,
    account: ConnectedAccount,
    token: str | None,
) -> None:
    """Best effort, RFC 7009: the sealed token is revoked at the source when it offers it. The secret is
    already gone from here, so a failure changes nothing for us. Only to the authorization server the person
    consented to: an editor who moved it would otherwise receive the refresh token as the thing to revoke."""
    declared = consent_settings(connector)
    if not token or declared is None or not declared.revocation_endpoint:
        return
    if account.provider_digest != provider_digest(connector, declared):
        return
    hint = "access_token" if holds_an_access_token(account) else "refresh_token"
    try:
        secret = await _client_secret(session, org_id, declared, connector.name)
        async with egress_scope_for_org(session, org_id, "api", f"oauth:{connector.name}"):
            await _post(
                declared.revocation_endpoint,
                {"token": token, "token_type_hint": hint, "client_id": declared.client_id},
                secret,
                check=False,
            )
    except (ConsentFailure, IdentityUnavailable):
        pass


async def consented_token(session: AsyncSession, connector: OrgConnector, user_id: str, org_id: str) -> str:
    """An access token of the person at this source, for ONE call. `AccountNotConnected` or
    `IdentityUnavailable` say why not; neither is ever answered by another identity."""
    org = await session.get(Organization, org_id)
    url = connect_url(org.slug if org is not None else "", connector.name)
    declared = consent_settings(connector)
    if declared is None:
        raise IdentityUnavailable(f"`{connector.name}` does not declare the `user_consent` identity")
    row = await _account(session, org_id, user_id, connector.name) if user_id else None
    if row is None or row.status != CONNECTED:
        raise AccountNotConnected(
            connector.name,
            f"you have not connected your `{connector.name}` account: open {url}, then ask again. "
            "Continue without this source until then.",
            url,
        )
    if row.provider_digest != provider_digest(connector, declared):
        raise AccountNotConnected(
            connector.name,
            f"the settings of `{connector.name}` changed since you connected: reconnect at {url}",
            url,
        )
    if holds_an_access_token(row):
        return await _kept_access(session, org_id, row, url)
    secret = await _client_secret(session, org_id, declared, connector.name)
    # The caller's connection goes back to the pool while the source answers, when its owner allows it.
    async with outside_the_transaction(session):
        return await _renewed(org, user_id, connector.name, row.id, declared, secret, url)


async def _kept_access(session: AsyncSession, org_id: str, row: ConnectedAccount, url: str) -> str:
    """The access token kept for a source that renews none (ADR 0388), until its end: never sent after it."""
    if _access_ended(row):
        raise AccountNotConnected(
            row.connector,
            f"your `{row.connector}` connection has ended: this source gives a token for a limited time and "
            f"does not renew it. Connect again at {url}",
            url,
        )
    access = await _sealed(session, org_id, access_secret_name(row.user_id, row.connector))
    if not access:
        raise AccountNotConnected(
            row.connector, f"your `{row.connector}` account is not connected: open {url}", url
        )
    row.last_used_at = utcnow()
    remember_secret(access)
    return access


async def _renewed(
    org: Organization | None,
    user_id: str,
    connector: str,
    account_id: str,
    declared: ConsentSettings,
    secret: str,
    url: str,
) -> str:
    """Draws the access token, in a transaction of its own that one call at a time holds per account.

    A source may give a new refresh token at each use and refuse the former one. Two calls at once then used
    the same token: the second was refused while the first had not committed, took it for the person's refusal
    and deleted the token. And the new token was written in the caller's transaction, which a failed call
    rolls back, although the source had already retired the former one."""
    gone = AccountNotConnected(connector, f"your `{connector}` account is not connected: open {url}", url)
    if org is None:
        raise gone
    org_id = org.id
    name = refresh_secret_name(user_id, connector)
    async with session_scope(orgs=[org.slug]) as session:
        await name_the_user(session, user_id)
        await lock_budget_scopes(session, [f"consent:{account_id}"])
        used = await _sealed(session, org_id, name)
        if not used:
            raise gone
        for attempt in (1, 2):
            try:
                body = await _post(
                    declared.token_endpoint,
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": used,
                        "client_id": declared.client_id,
                        **_resource(declared),
                    },
                    secret,
                )
                break
            except ConsentFailure as refused:
                if refused.code != "invalid_grant":
                    raise IdentityUnavailable(
                        f"the source's authorization server did not renew the person's token ({refused.code})"
                    ) from refused
                # The person may have connected again while the source answered: the refusal then concerns a
                # token already replaced, not their consent. Read what is sealed NOW.
                latest = await _sealed(session, org_id, name)
                if attempt == 1 and latest and latest != used:
                    used = latest
                    continue
                if latest == used:
                    row = await _locked(session, account_id)
                    if row is not None:
                        row.status = RECONNECT
                    await get_secret_store().delete(session, org_id, name)
                    await session.commit()  # before the refusal below, which would roll it back
                raise AccountNotConnected(
                    connector,
                    f"the source no longer honours your `{connector}` consent: reconnect at {url}",
                    url,
                ) from refused
        # The person may have disconnected while the source answered: the row is read again under a lock, and
        # a rotated token is never sealed for an account that is gone (it would outlive its revocation).
        still = await _locked(session, account_id)
        if still is None or still.status != CONNECTED:
            raise gone
        rotated = body.get("refresh_token")
        if isinstance(rotated, str) and rotated and rotated != used:
            await get_secret_store().put(session, org_id, name, rotated, user_id)
        still.last_used_at = utcnow()
        expires = body.get("expires_in")
        still.expires_at = utcnow() + timedelta(seconds=int(expires)) if expires else None
    access = str(body["access_token"])
    remember_secret(access)
    return access


async def _locked(session: AsyncSession, account_id: str) -> ConnectedAccount | None:
    return (
        await session.execute(
            select(ConnectedAccount)
            .where(ConnectedAccount.id == account_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _sealed(session: AsyncSession, org_id: str, name: str) -> str | None:
    try:
        return (await get_secret_store().get_many(session, org_id, [name])).get(name)
    except (SecretNotFound, SecretStoreUnavailable):
        return None
