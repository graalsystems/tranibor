# SPDX-License-Identifier: Apache-2.0
"""A member's accounts on code forges (ADR 0161) and in chat tools (ADR 0245): linked by the member and
proven, or, for a forge only, declared.

An organisation administrator configures a forge's OAuth application as an organisation connector of kind
`forge_account` (`github-oauth`, `gitlab-oauth`, `forgejo-oauth`): its `base_url`, its `client_id`, its
`client_secret` sealed like any connector secret (ADR 0058), its hosts in the egress allowlist.

A member links their OWN account: `begin` signs a state bound to them and to their browser session and sets
a handshake cookie holding the PKCE verifier; the forge sends the browser back to `complete`, which checks
both, exchanges the code under the organisation's egress allowlist, reads the forge's user and records it
`verified`. The access token is used for that one read and never stored.

An administrator may still declare a link (ADR 0102): by login alone, the platform reading the forge's
numeric id from the forge's profile (`resolve_login`), or by numeric id and login. It is stored NOT
verified. Whichever way it was written, only `external_id` is ever matched. The profile is read anonymously,
or with the `lookup_token` of the organisation's connector for that instance when it carries one (#2709); a
forge that hides its profiles, or sits behind an authenticating proxy, is a 422 with a `code`
(`forge_private`, `forge_behind_proxy`) saying what the administrator can do instead.

A chat account (connector kind `chat_account`: `slack-oidc`, `entra-oidc`, `notion-oidc`) is proven the same
way, by the vendor's own sign-in, and is NEVER declared: `declare` refuses it. Slack by "Sign in with Slack";
Entra by OIDC with PKCE, keyed by `oid` within its `tid`; Notion by OAuth with `owner=user`. Its instance is
built from the sign-in itself (`https://slack.com/<team>`, `https://login.microsoftonline.com/<tid>`,
`https://www.notion.so/<workspace>`); a team, directory or workspace the connector's `allowed_tenants`
does not name is refused and nothing is recorded. No token is kept: it is used for that one read, or not
at all.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from dataclasses import dataclass
from typing import Final
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import chat_accounts as chat
from tranibor_adapters.errors import AdapterError, ConfigurationError
from tranibor_adapters.forge_accounts import (
    DEFAULT_BASE_URL,
    KIND,
    PROVIDERS,
    ForgeAccountError,
    ForgeAccounts,
    ForgeUser,
    api_url_of,
    forge_accounts,
    lookup_user,
    normalise_base_url,
    provider_of_type,
)
from tranibor_core import utcnow
from tranibor_core.secrets import SecretNotFound

from ..audit import record
from ..config import Settings, get_settings
from ..db.models import LinkedAccount, Membership, Organization, OrgConnector
from ..errors import ApiError, conflict, not_found, unprocessable, upstream
from ..rbac import Principal
from ..secret_store import SecretStoreUnavailable, resolved_configuration
from ..security import read_session, sign_session
from .egress import egress_scope, ensure_or_409, targets_of_urls

HANDSHAKE_COOKIE: Final = "tranibor_forge_link"  # formerly `choregos_forge_link` (ADR 0226)
HANDSHAKE_S: Final = 600
CALLBACK_PATH: Final = "/api/v1/auth/linked-accounts/callback"
#: Where the handshake cookie is sent back: the callback only.
COOKIE_PATH: Final = "/api/v1/auth/linked-accounts"
_STATE_PURPOSE: Final = "forge-link-state"
_COOKIE_PURPOSE: Final = "forge-link-handshake"

_TRANSPORT: list[httpx.AsyncBaseTransport] = []


def set_forge_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    """For tests: the transport the calls to the forges go through."""
    _TRANSPORT.clear()
    if transport is not None:
        _TRANSPORT.append(transport)


def _transport(settings: Settings) -> httpx.AsyncBaseTransport | None:
    if _TRANSPORT:
        return _TRANSPORT[0]
    if settings.fakes:
        from tranibor_adapters.fakes.forge_accounts import current_fake_forge

        return current_fake_forge().transport()
    return None


_CHAT_TRANSPORT: dict[str, httpx.AsyncBaseTransport] = {}


def set_chat_transport(transport: httpx.AsyncBaseTransport | None, provider: str = "slack") -> None:
    """For tests: the transport the calls to one chat tool (`slack`, `entra`, `notion`) go through."""
    _CHAT_TRANSPORT.pop(provider, None)
    if transport is not None:
        _CHAT_TRANSPORT[provider] = transport


def _chat_transport(settings: Settings, provider: str) -> httpx.AsyncBaseTransport | None:
    if provider in _CHAT_TRANSPORT:
        return _CHAT_TRANSPORT[provider]
    if settings.fakes:
        from tranibor_adapters.fakes.chat_accounts import current_fake

        return current_fake(provider).transport()
    return None


class LinkRefused(Exception):  # noqa: N818 - a named refusal, rendered as the console's `link_error`
    """The callback did not link the account. `code` is what the console says; no token is in it."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code


@dataclass(frozen=True, slots=True)
class Instance:
    """A forge instance an organisation configured: the connector that holds its OAuth application."""

    org: Organization
    connector: OrgConnector
    provider: str
    base_url: str


@dataclass(frozen=True, slots=True)
class Declared:
    """What an administrator declares of a member's account: never proven."""

    provider: str
    base_url: str
    external_id: str
    login: str


def redirect_uri(settings: Settings | None = None) -> str:
    return (settings or get_settings()).api_url.rstrip("/") + CALLBACK_PATH


def base_url_for(provider: str, given: str | None) -> str:
    """The instance a declaration names: the provider's default when it has one, normalised."""
    raw = given or DEFAULT_BASE_URL.get(provider)
    if not raw:
        raise unprocessable(f"a `{provider}` account needs the instance's `base_url`")
    try:
        normalised = normalise_base_url(raw)
    except AdapterError as bad:
        raise unprocessable(str(bad)) from bad
    if not normalised.startswith("https://"):
        raise unprocessable("`base_url` must use https")
    return normalised


def lookup_api(provider: str, base_url: str) -> str:
    """Where a declaration by login reads the forge's public profile: `https://api.github.com` for
    github.com, the instance's own API path otherwise."""
    return api_url_of(provider, base_url)


async def ensure_lookup_open(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    provider: str,
    base_url: str,
    login: str,
    *,
    allow_egress: bool,
) -> None:
    """The forge API's host must be open in the organisation's egress allowlist before the profile is read
    (OR-1204-17): a 409 `egress_required` naming it, which the console turns into its "open it" modal for
    an administrator and a request for anyone else, or, with `allow_egress`, opened in this transaction."""
    await ensure_or_409(
        session,
        principal,
        organisation,
        targets_of_urls([lookup_api(provider, base_url)]),
        allow_egress=allow_egress,
        origin=f"forge-lookup:{base_url}",
        reason=f"reading the public profile of `{login}` on {base_url} to link a member's account",
    )


#: The codes of a declaration by login the forge would not answer (#2709): the console says them in its
#: own language, with what the administrator can do instead.
FORGE_PRIVATE: Final = "forge_private"
FORGE_BEHIND_PROXY: Final = "forge_behind_proxy"
FORGE_LOOKUP_TOKEN_UNUSABLE: Final = "forge_lookup_token_unusable"  # noqa: S105 - a problem code


async def lookup_token_of(
    session: AsyncSession, organisation: Organization, provider: str, base_url: str
) -> tuple[str | None, str | None]:
    """`(token, connector name)`: the read-only `lookup_token` of the organisation's `forge_account`
    connector for this instance (same provider, same base URL), or `(None, None)` when no connector of that
    instance carries one. A token that cannot be resolved is a 422 naming the connector, never a silent
    anonymous read."""
    connectors = (
        await session.execute(
            select(OrgConnector)
            .where(OrgConnector.org_id == organisation.id, OrgConnector.kind == KIND)
            .order_by(OrgConnector.name)
        )
    ).scalars()
    for connector in connectors:
        instance = _instance_of(organisation, connector)
        if instance is None or (instance.provider, instance.base_url) != (provider, base_url):
            continue
        if "lookup_token" not in (connector.secret_refs or {}):
            continue
        try:
            resolved = await resolved_configuration(
                session,
                organisation.id,
                connector.kind,
                connector.type,
                connector.config,
                connector.secret_refs,
            )
        except (SecretNotFound, SecretStoreUnavailable, AdapterError) as failure:
            detail = f"the lookup token of the connector `{connector.name}` cannot be read: {failure}"
            raise unprocessable(
                detail,
                errors=[{"code": FORGE_LOOKUP_TOKEN_UNUSABLE, "msg": detail}],
                extra={"code": FORGE_LOOKUP_TOKEN_UNUSABLE, "connector": connector.name},
            ) from failure
        token = str(resolved.get("lookup_token") or "").strip()
        if token:
            return token, connector.name
    return None, None


def _refusal(code: str, detail: str, base_url: str, connector: str | None) -> ApiError:
    extra: dict[str, str] = {"code": code, "base_url": base_url}
    if connector:
        extra["connector"] = connector
    return unprocessable(detail, errors=[{"code": code, "msg": detail}], extra=extra)


async def resolve_login(
    session: AsyncSession, organisation: Organization, provider: str, base_url: str, login: str
) -> tuple[str, str]:
    """`(numeric id, login as the forge spells it)` of the user `login` on the instance, read under the
    organisation's egress allowlist: anonymously, or with the instance connector's `lookup_token`. What an
    administrator declares by login alone: the forge says the account exists and which id it has, not that
    the member holds it (NOT verified)."""
    token, connector = await lookup_token_of(session, organisation, provider, base_url)
    try:
        async with egress_scope(session, organisation, "api", f"forge-lookup:{base_url}"):
            user = await lookup_user(
                provider, base_url, login, token=token, transport=_transport(get_settings())
            )
    except ConfigurationError as bad:
        raise unprocessable(str(bad)) from bad
    except ForgeAccountError as refused:
        if refused.code == "not_found":
            raise unprocessable(
                f"no account `{login}` on {base_url} (a forge that hides its profiles may answer so: "
                "declare the account by its numeric user id)"
            ) from refused
        if refused.code == "private":
            by_token = (
                f"the lookup token of `{connector}` was refused" if connector else "it was read anonymously"
            )
            raise _refusal(
                FORGE_PRIVATE,
                f"{base_url} does not show the profile of `{login}` to the platform ({by_token}, HTTP "
                f"{refused.status}): declare the account by its numeric user id, add a read-only "
                "`lookup_token` to the instance's sign-in connector, or let the member link it from My "
                "account by signing in to the forge",
                base_url,
                connector,
            ) from refused
        if refused.code == "proxy":
            raise _refusal(
                FORGE_BEHIND_PROXY,
                f"{base_url} answered with a sign-in page or a redirect (HTTP {refused.status}): it sits "
                "behind an authenticating proxy that the platform's calls cannot get through, so neither "
                "a lookup nor a member's sign-in can reach it; declare the account by its numeric user id",
                base_url,
                connector,
            ) from refused
        if refused.code == "egress_refused":
            # The organisation's rule is there (the gate above checked it): the deployment's network or
            # the organisation's bounds keep the host closed. Name the host the call goes to.
            host = urlparse(lookup_api(provider, base_url)).hostname or base_url
            raise unprocessable(
                f"{host} cannot be reached: the platform's network keeps the API of {base_url} closed "
                "(Administration > Network)"
            ) from refused
        raise upstream(
            provider, f"{base_url} did not answer the read of `{login}` ({refused.code})"
        ) from refused
    return user.external_id, user.login


#: The connector kinds whose instances prove an account: a forge's OAuth application, a chat tool's client.
LINK_KINDS: Final = (KIND, chat.KIND)


def is_chat(provider: str) -> bool:
    return provider in chat.PROVIDERS


def _instance_of(org: Organization, connector: OrgConnector) -> Instance | None:
    if connector.kind == chat.KIND:
        chat_provider = chat.provider_of_type(connector.type)
        if chat_provider is None:
            return None
        # A chat connector serves several tenants: the tenant is read at the sign-in, not configured here.
        return Instance(
            org=org, connector=connector, provider=chat_provider, base_url=chat.AUTHORITY[chat_provider]
        )
    provider = provider_of_type(connector.type) if connector.kind == KIND else None
    if provider is None:
        return None
    try:
        base = normalise_base_url(
            str((connector.config or {}).get("base_url") or DEFAULT_BASE_URL.get(provider, ""))
        )
    except AdapterError:
        return None
    return Instance(org=org, connector=connector, provider=provider, base_url=base)


async def instances_for(session: AsyncSession, principal: Principal) -> list[Instance]:
    """The forge instances configured in the caller's organisations."""
    if not principal.org_roles:
        return []
    rows = (
        await session.execute(
            select(OrgConnector, Organization)
            .join(Organization, Organization.id == OrgConnector.org_id)
            .where(OrgConnector.kind.in_(LINK_KINDS), Organization.slug.in_(list(principal.org_roles)))
            .order_by(Organization.slug, OrgConnector.name)
        )
    ).all()
    found = [_instance_of(org, connector) for connector, org in rows]
    return [i for i in found if i is not None]


async def _instance(session: AsyncSession, org: Organization, name: str, provider: str) -> Instance:
    connector = (
        await session.execute(
            select(OrgConnector).where(
                OrgConnector.org_id == org.id, OrgConnector.name == name, OrgConnector.kind.in_(LINK_KINDS)
            )
        )
    ).scalar_one_or_none()
    instance = _instance_of(org, connector) if connector is not None else None
    if instance is None or instance.provider != provider:
        raise not_found("Forge instance", name)
    return instance


async def _adapter(session: AsyncSession, instance: Instance) -> ForgeAccounts | chat.ChatAccounts:
    connector = instance.connector
    try:
        resolved = await resolved_configuration(
            session, instance.org.id, connector.kind, connector.type, connector.config, connector.secret_refs
        )
        if is_chat(instance.provider):
            return chat.chat_accounts(
                instance.provider, resolved, transport=_chat_transport(get_settings(), instance.provider)
            )
        return forge_accounts(instance.provider, resolved, transport=_transport(get_settings()))
    except (SecretNotFound, SecretStoreUnavailable, AdapterError) as failure:
        raise LinkRefused("instance_unusable", f"`{connector.name}` cannot be used: {failure}") from failure


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


async def is_member(session: AsyncSession, org_id: str, user_id: str) -> bool:
    """A member of the organisation itself (a project role is not one)."""
    found = (
        await session.execute(
            select(Membership.id).where(
                Membership.org_id == org_id, Membership.user_id == user_id, Membership.project_id.is_(None)
            )
        )
    ).first()
    return found is not None


async def begin(
    session: AsyncSession, principal: Principal, org: str, provider: str, instance_name: str
) -> tuple[str, str]:
    """`(authorization URL, handshake cookie)` for the member to sign in to the forge."""
    from .organisations import organisation_by_slug

    if org not in principal.org_roles:
        raise not_found("Organisation", org)
    organisation = await organisation_by_slug(session, org)
    if not await is_member(session, organisation.id, principal.user_id):
        raise not_found("Organisation", org)
    instance = await _instance(session, organisation, instance_name, provider)
    try:
        adapter = await _adapter(session, instance)
    except LinkRefused as refused:
        raise unprocessable(str(refused)) from refused
    settings = get_settings()
    nonce = secrets.token_urlsafe(24)
    verifier, challenge = _pkce()
    expiry = int(time.time()) + HANDSHAKE_S
    state = sign_session(
        {
            "u": principal.user_id,
            "s": principal.session_id or "",
            "o": organisation.id,
            "c": instance_name,
            "n": nonce,
            "exp": expiry,
        },
        settings,
        purpose=_STATE_PURPOSE,
    )
    cookie = sign_session({"n": nonce, "v": verifier, "exp": expiry}, settings, purpose=_COOKIE_PURPOSE)
    if isinstance(adapter, chat.ChatAccounts):
        return adapter.authorize_url(
            redirect_uri=redirect_uri(settings), state=state, code_challenge=challenge, nonce=nonce
        ), cookie
    return adapter.authorize_url(
        redirect_uri=redirect_uri(settings), state=state, code_challenge=challenge
    ), cookie


async def complete(
    session: AsyncSession, principal: Principal, *, code: str, state: str, cookie: str
) -> LinkedAccount:
    """The callback: checks the state and the handshake, exchanges the code, records the verified link."""
    settings = get_settings()
    claims = read_session(state, settings, purpose=_STATE_PURPOSE)
    handshake = read_session(cookie, settings, purpose=_COOKIE_PURPOSE) if cookie else None
    if claims is None or handshake is None or claims.get("n") != handshake.get("n"):
        raise LinkRefused("handshake", "the link handshake is invalid or expired: start again")
    if claims.get("u") != principal.user_id or str(claims.get("s") or "") != (principal.session_id or ""):
        raise LinkRefused("handshake", "this link was started by another person or another session")
    organisation = await session.get(Organization, str(claims["o"]))
    if organisation is None or organisation.slug not in principal.org_roles:
        raise LinkRefused("handshake", "the organisation of this link is not yours")
    if not await is_member(session, organisation.id, principal.user_id):
        raise LinkRefused("handshake", "the organisation of this link is not yours")
    connector = (
        await session.execute(
            select(OrgConnector).where(
                OrgConnector.org_id == organisation.id,
                OrgConnector.name == str(claims["c"]),
                OrgConnector.kind.in_(LINK_KINDS),
            )
        )
    ).scalar_one_or_none()
    instance = _instance_of(organisation, connector) if connector is not None else None
    if instance is None:
        raise LinkRefused("instance_gone", "the forge instance of this link is no longer configured")
    adapter = await _adapter(session, instance)
    user: chat.ChatUser | ForgeUser
    try:
        # Under the organisation's egress allowlist, like every call to a source.
        async with egress_scope(session, organisation, "api", f"forge-link:{instance.connector.name}"):
            if isinstance(adapter, chat.ChatAccounts):
                # The token never comes back here: the adapter reads the person and drops it.
                user = await adapter.sign_in(
                    code=code,
                    redirect_uri=redirect_uri(settings),
                    code_verifier=str(handshake["v"]),
                    nonce=str(handshake["n"]),
                )
            else:
                token = await adapter.exchange_code(
                    code=code, redirect_uri=redirect_uri(settings), code_verifier=str(handshake["v"])
                )
                user = await adapter.read_user(token)
    except chat.ChatAccountError as refused:
        if refused.code == "enterprise_grid":
            raise LinkRefused("foreign_workspace", "an Enterprise Grid account is not supported") from refused
        raise LinkRefused("forge_refused", f"the chat tool refused ({refused.code})") from refused
    except ForgeAccountError as refused:
        raise LinkRefused("forge_refused", f"the forge refused ({refused.code})") from refused
    except httpx.HTTPError as blocked:
        raise LinkRefused("forge_unreachable", "the forge could not be reached") from blocked
    base_url = instance.base_url
    if isinstance(user, chat.ChatUser):
        # The tenant read from the sign-in must be one the connector names, before anything is recorded.
        if user.tenant not in adapter.allowed_tenants:  # type: ignore[union-attr]
            raise LinkRefused("foreign_workspace", "this account belongs to a workspace that is not allowed")
        base_url = chat.instance_of(instance.provider, user.tenant)
    holder = await _holder(session, organisation.id, instance.provider, base_url, user.external_id)
    if holder is not None and holder.user_id != principal.user_id:
        raise LinkRefused("taken", "this account is already linked to another member")
    row = holder or await _of_member(session, organisation.id, principal.user_id, instance.provider, base_url)
    if row is None:
        row = LinkedAccount(
            org_id=organisation.id,
            user_id=principal.user_id,
            provider=instance.provider,
            base_url=base_url,
        )
        session.add(row)
    previous = row.external_id if row.external_id != user.external_id else None
    row.external_id = user.external_id
    row.login = user.login
    row.avatar_url = user.avatar_url
    row.profile_url = getattr(user, "profile_url", None)
    row.verified = True
    row.verified_at = utcnow()
    row.connector = instance.connector.name
    row.created_by = principal.email
    await session.flush()
    await session.refresh(row)
    await record(
        session,
        principal,
        "linked_account.verify",
        org_id=organisation.id,
        target_type="user",
        target_id=principal.user_id,
        provider=instance.provider,
        base_url=base_url,
        external_id=user.external_id,
        login=user.login,
        connector=instance.connector.name,
        replaced=previous,
    )
    return row


async def _holder(
    session: AsyncSession, org_id: str, provider: str, base_url: str, external_id: str
) -> LinkedAccount | None:
    return (
        await session.execute(
            select(LinkedAccount).where(
                LinkedAccount.org_id == org_id,
                LinkedAccount.provider == provider,
                LinkedAccount.base_url == base_url,
                LinkedAccount.external_id == external_id,
            )
        )
    ).scalar_one_or_none()


async def _of_member(
    session: AsyncSession, org_id: str, user_id: str, provider: str, base_url: str
) -> LinkedAccount | None:
    return (
        await session.execute(
            select(LinkedAccount).where(
                LinkedAccount.org_id == org_id,
                LinkedAccount.user_id == user_id,
                LinkedAccount.provider == provider,
                LinkedAccount.base_url == base_url,
            )
        )
    ).scalar_one_or_none()


async def declare(
    session: AsyncSession,
    principal: Principal,
    org_id: str,
    user_id: str,
    account: Declared,
    action: str = "linked_account.declare",
) -> LinkedAccount:
    """An administrator declares a member's account on an instance: NOT verified, replacing the member's
    link there. A link the member proved for the same account stays verified: a declaration never
    downgrades a proof, and never takes an account another member holds."""
    if is_chat(account.provider):
        # A chat account is proven by the vendor's sign-in or absent (ADR 0245 §2): never typed in.
        raise unprocessable("a chat account is linked by the member signing in, never declared")
    provider, base_url, external_id, login = (
        account.provider,
        account.base_url,
        account.external_id,
        account.login,
    )
    holder = await _holder(session, org_id, provider, base_url, external_id)
    if holder is not None and holder.user_id != user_id:
        raise conflict(f"this {provider} user id is already linked to another member")
    row = await _of_member(session, org_id, user_id, provider, base_url)
    if row is None:
        row = LinkedAccount(org_id=org_id, user_id=user_id, provider=provider, base_url=base_url)
        session.add(row)
    if row.external_id != external_id or not row.verified:
        row.verified = False
        row.verified_at = None
        row.connector = None
        row.avatar_url = None
        row.profile_url = None
        row.created_by = principal.email
    row.external_id = external_id
    row.login = login
    await session.flush()
    await session.refresh(row)
    audit = {"tracker": provider} if action.startswith("tracker_identity.") else {"provider": provider}
    await record(
        session,
        principal,
        action,
        org_id=org_id,
        target_type="user",
        target_id=user_id,
        base_url=base_url,
        external_id=external_id,
        login=login,
        **audit,
    )
    return row


async def remove(
    session: AsyncSession, principal: Principal, row: LinkedAccount, action: str = "linked_account.delete"
) -> None:
    payload = (
        {"tracker": row.provider} if action.startswith("tracker_identity.") else {"provider": row.provider}
    )
    await record(
        session,
        principal,
        action,
        org_id=row.org_id,
        target_type="user",
        target_id=row.user_id,
        base_url=row.base_url,
        external_id=row.external_id,
        verified=row.verified,
        **payload,
    )
    await session.delete(row)
    await session.flush()


async def commenter_link(
    session: AsyncSession, org_id: str, provider: str, base_url: str, external_id: str
) -> LinkedAccount | None:
    """The link a signed comment's author names in the organisation: the forge, its instance and the
    author's numeric id there, never a login (ADR 0161 §2). A declared link answers too, so the caller can
    say why it does not count: only a `verified` one runs a command (ADR 0161, amendment of 2026-12-10)."""
    if provider not in PROVIDERS or not external_id:
        return None
    try:
        instance = normalise_base_url(base_url)
    except AdapterError:
        return None
    return await _holder(session, org_id, provider, instance, external_id)
