# SPDX-License-Identifier: Apache-2.0
"""FastAPI dependencies: session, identity, RBAC, pagination."""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

import jwt
from fastapi import Depends, Header, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import HTTPConnection
from tranibor_contracts import SIGNATURE_HEADER, Role
from tranibor_contracts.wire import read_header
from tranibor_core import utcnow
from tranibor_core.project_creation import project_creation_of
from tranibor_core.run_closure import run_is_closed

from . import embed_frame, idp_recheck
from .browser_sessions import (
    APP_PREFIX,
    APP_PURPOSE,
    RUNNER_KIND,
    SURFACE_PREFIX,
    SURFACE_PURPOSE,
    check_app_session,
    check_surface_session,
)
from .config import Settings, get_settings
from .db.models import AgentSessionRecord, ApiToken, Membership, Organization, Project, Run, User
from .db.org_aliases import current_slug
from .db.session import (
    ALL_ORGS,
    get_sessionmaker,
    in_platform_scope,
    limit_to_organisations,
    name_the_user,
    run_after_commit,
    run_after_end,
)
from .doors import APP_COOKIE, read_app_cookie, read_session_cookie
from .errors import ApiError, forbidden, not_found, run_closed, unauthorized
from .logging import bind, get_logger
from .rbac import Permission, Principal
from .security import (
    RunClaims,
    gateway_context_signature,
    hash_api_token,
    read_session,
    verify_egress_token,
    verify_run_token,
)
from .services import confidential
from .services.org_groups import groups_of
from .services.spaces import is_space
from .services.spaces import owned_by as spaces_owned_by
from .services.usage_activity import API, CLI, CONSOLE, EDITOR, EMBED, state_door

_run_log = get_logger("choregos.run")


async def get_db() -> AsyncIterator[AsyncSession]:
    """Transactional session per request: commit on exit, rollback on exception."""
    async with get_sessionmaker()() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            await run_after_end(session)
            raise
        except BaseException:
            # A cancellation: what waits for the transaction's end is still due (ADR 0211).
            with suppress(Exception):
                await session.rollback()
            await run_after_end(session)
            raise
        await run_after_commit(session)


#: `scope="function"`: the session closes, and the transaction commits, BEFORE the response is sent.
#: With "request" scope (FastAPI's default), the `commit` came AFTER: a fast client read a state not
#: yet written (the user that the sign-in callback had just created: "expired session"), and a
#: `commit` that failed left the client a 201 on a write that had not happened. `ASGITransport`
#: waits for the application to finish, so no test saw it. Found on the integrated stack of the
#: foundation trial, served by uvicorn.
Db = Annotated[AsyncSession, Depends(get_db, scope="function")]


async def get_platform_db() -> AsyncIterator[AsyncSession]:
    """A session that acts FOR the platform: it sees every organisation (`*`).

    For the routes without a principal, authenticated by a signature or a shared secret: the
    webhooks. They used `get_db`, without a scope: on PostgreSQL fail-closed RLS hid every project
    from them, and every CI, CD or tracker event was dropped as "no known project". The API tests
    run on SQLite, where RLS does not exist: nobody saw it. A route that takes this session must
    have checked who is calling BEFORE reading.
    """
    async with get_sessionmaker()() as session:
        await limit_to_organisations(session, ALL_ORGS)
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            await run_after_end(session)
            raise
        except BaseException:
            # A cancellation: what waits for the transaction's end is still due (ADR 0211).
            with suppress(Exception):
                await session.rollback()
            await run_after_end(session)
            raise
        await run_after_commit(session)


PlatformDb = Annotated[AsyncSession, Depends(get_platform_db, scope="function")]
Config = Annotated[Settings, Depends(get_settings)]


def _aware(moment: datetime) -> datetime:
    """SQLite returns naive datetimes; PostgreSQL returns UTC ones. We compare in UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


async def _principal_from_user(session: AsyncSession, user: User, *, narrow: bool = True) -> Principal:
    # The identity is resolved in PLATFORM scope, then the session is narrowed below. Without this
    # line, the join on `projects` (under RLS) saw no project on PostgreSQL: a PROJECT membership
    # arrived with `project_slug = None`, and became a role on the WHOLE organisation, so a developer
    # invited to one project read all the others. Invisible on SQLite, where RLS does not exist;
    # found by running the whole suite on PostgreSQL.
    await limit_to_organisations(session, ALL_ORGS)
    rows = (
        await session.execute(
            select(Membership, Organization.slug, Project.slug, Organization.settings)
            .join(Organization, Membership.org_id == Organization.id)
            .outerjoin(Project, Membership.project_id == Project.id)
            .where(Membership.user_id == user.id)
        )
    ).all()
    org_roles: dict[str, Role] = {}
    project_roles: dict[str, Role] = {}
    member_of: dict[str, str] = {}
    creates_in: set[str] = set()
    for membership, org_slug, project_slug, org_settings in rows:
        if project_creation_of(org_settings) == "members":
            creates_in.add(org_slug)
        try:
            role = Role(membership.role)
        except ValueError:
            # A row no release reads any more (a former role written by an older replica during an
            # upgrade, ADR 0181 C1): it grants nothing, and says so, instead of failing every request.
            _run_log.warning("membership_role_unknown", membership=membership.id, role=membership.role)
            continue
        member_of[membership.org_id] = org_slug
        if role is Role.SPACE_OWNER:
            # The spaces module gives it, never a membership row (ADR 0348 §4): such a row grants nothing.
            _run_log.warning("membership_role_space_owner", membership=membership.id)
            continue
        if project_slug:
            project_roles[f"{org_slug}/{project_slug}"] = role
        else:
            org_roles[org_slug] = role
    # The person's own space in each organisation they are a member of, where they hold `space_owner` (ADR
    # 0348 §4): from the spaces module, never from a membership row. A machine account has none.
    owned = {} if user.is_service else await spaces_owned_by(session, user.id, member_of)
    confidential_projects = await confidential.marked(session, member_of)
    principal = Principal(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        confidential=confidential_projects,
        # A machine account (ADR 0131) is never a person: every gate that asks for one refuses it.
        kind="machine" if user.is_service else "user",
        org_roles=org_roles,
        project_roles=project_roles,
        spaces={member_of[org_id]: slug for org_id, slug in owned.items()},
        creates_projects_in=frozenset(creates_in),
        # The identity provider's claim, then the organisation's own groups as
        # `tranibor:<org>:<group>` (ADR 0160): one more query, in the platform scope set above.
        groups=await groups_of(session, user),
    )
    # THIS request's session sees only the principal's organisations: this is where RLS arms,
    # because this is where we know who is speaking.
    orgs = set(org_roles) | {qualified.split("/", 1)[0] for qualified in project_roles}
    if narrow:
        await limit_to_organisations(session, sorted(orgs))
        await name_the_user(session, user.id)
    return principal


async def principal_for_user(session: AsyncSession, user: User, *, narrow: bool = True) -> Principal:
    """The principal of a known user, for code that acts on their behalf outside a sign-in.

    `narrow=False` leaves the session's scope and attribution untouched: a webhook that handles several
    events must not end up scoped to, or attributed to, the first member it resolved (S47-14)."""
    return await _principal_from_user(session, user, narrow=narrow)


#: What the REST API, the MCP door and the A2A door answer a request that carries an outpost's signature.
OUTPOST_REFUSAL = (
    "an outpost's signature opens the outposts' door only: this request carries one "
    f"(`{SIGNATURE_HEADER}`), and an outpost holds no session, no API token and no permission"
)


def presents_outpost_signature(request: HTTPConnection) -> bool:
    """Whether the request says it is an outpost's (ADR 0147 §3).

    A request signed by an instance resolves to a principal of kind `outpost`, and only the outposts'
    door reads that signature (ADR 0148 §4). The REST API, the MCP door and the A2A door do not verify
    it: they refuse whatever presents it, before they read a session or a token, so that a request is
    never an outpost's and a person's at once."""
    return SIGNATURE_HEADER in request.headers


def is_rest_token(token: ApiToken) -> bool:
    """Does this token open the REST API? A token older than scopes (empty list) counts as `*`."""
    return "*" in (token.scopes or ["*"])


def record_usage(token: ApiToken, request: HTTPConnection) -> None:
    """The last use and the client that made it: the Integrations page says "connected"."""
    token.last_used_at = utcnow()
    client = request.headers.get("user-agent", "").strip()
    token.last_client = client[:200] or None


async def current_principal(
    # A connection, not a request: the realtime WebSocket (S41-10) authenticates the same way.
    request: HTTPConnection,
    session: Db,
    settings: Config,
    authorization: Annotated[str | None, Header()] = None,
) -> Principal:
    """Identity of the caller: OIDC session cookie, or bearer API token.

    The token and the user are read in PLATFORM scope: `api_tokens` and `users` are under RLS since
    0.11, and we do not yet know who is speaking. `_principal_from_user` narrows afterwards.
    """
    if presents_outpost_signature(request):
        raise forbidden(OUTPOST_REFUSAL)
    await limit_to_organisations(session, ALL_ORGS)
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization.split(" ", 1)[1].strip()
        if raw.startswith(APP_PREFIX):
            if not _opens_to_an_app(request):
                raise app_session_refusal()
            value = read_session(raw[len(APP_PREFIX) :], settings, purpose=APP_PURPOSE)
            return _reading(request, session, await _app_principal(request, session, settings, value))
        if raw.startswith(SURFACE_PREFIX):
            return _reading(request, session, await _surface_principal(request, session, settings, raw))
        token = (
            await session.execute(select(ApiToken).where(ApiToken.hash == hash_api_token(raw)))
        ).scalar_one_or_none()
        if token is None:
            raise unauthorized("unknown or revoked API token")
        # `expires_at` existed in the database without anyone reading it: an expired token stayed
        # valid for life (inventory of 2026-09-24).
        if token.expires_at is not None and _aware(token.expires_at) <= utcnow():
            raise unauthorized("expired API token")
        if not is_rest_token(token):
            # ADR 0030: a token with MCP scope serves ONLY the MCP door. Stolen from a client's
            # configuration, it must neither mint another token, nor decide, nor read anything
            # outside the door.
            raise forbidden(
                "this token is reserved for the MCP door or the A2A door (scope mcp:* or a2a); "
                "the REST API needs the `*` scope"
            )
        user = await session.get(User, token.user_id)
        if user is None:
            raise unauthorized("orphaned API token: its user no longer exists")
        # Its owner's last sign-in through the IdP must be recent enough (ADR 0321): a person removed there
        # never signs in again, and their tokens stop holding.
        idp_recheck.check_token(user, settings)
        record_usage(token, request)
        principal = await _principal_from_user(session, user)
        principal.kind = "user"
        principal.credential = "api_token"
        _came_through(session, user, API)
        return _reading(request, session, principal)

    frame = read_header(request.headers, embed_frame.HEADER_NAME)
    if frame:
        return _reading(request, session, await _frame_principal(request, session, settings, frame))

    # On an app's route its own cookie speaks, before the console's: a partner has both in one browser. A dead
    # one is refused and never replaced by the console's. Elsewhere the app's cookie is not read at all.
    if APP_COOKIE in request.cookies and _opens_to_an_app(request):
        value = read_app_cookie(request, settings, purpose=APP_PURPOSE)
        return _reading(request, session, await _app_principal(request, session, settings, value))

    # On a personal installation, the cookie of the request's door, issued for that door (ADR 0242 §5).
    payload = read_session_cookie(request, settings)
    if payload is None:
        raise unauthorized()
    user = await session.get(User, str(payload.get("sub", "")))
    if user is None:
        raise unauthorized("expired session")
    from .browser_sessions import check_session

    sid = await check_session(session, user, payload, request, settings)
    await _validate_session(session, user, payload)
    principal = await _principal_from_user(session, user)
    principal.session_id = sid
    principal.credential = "cookie"
    # The authentication time at the IdP (`auth_time`) when the session carries it; otherwise the
    # time the session was opened (`iat`), which overestimates it after a silent SSO reconnection.
    when = payload.get("auth_time", payload.get("iat"))
    principal.authenticated_at = int(when) if isinstance(when, int | float) else None
    door = payload.get("door")
    principal.door = door if isinstance(door, str) else None
    _came_through(session, user, CONSOLE)
    return _reading(request, session, principal)


def _reading(request: HTTPConnection, session: AsyncSession, principal: Principal) -> Principal:
    """A request leaves out the confidential projects its principal has no role on, whatever it lists and
    whatever its method (ADR 0372 §4), but the few that maintain every project (`confidential.MAINTAINS`)."""
    route = getattr(request.scope.get("route"), "path", None)
    confidential.read_as(session, principal, request.scope.get("method", "GET"), route)
    return principal


def _came_through(session: AsyncSession, user: User, door: str | None) -> None:
    """The door a person's activity is counted at (ADR 0383). A machine account is never a person, whatever
    token it holds."""
    if not user.is_service:
        state_door(session, user.id, door)


#: The door of each developer surface's session. A runner's is absent: its daemon enrols a machine.
_SURFACE_DOORS = {"cli": CLI, "editor": EDITOR}


async def _surface_principal(
    request: HTTPConnection, session: AsyncSession, settings: Settings, raw: str
) -> Principal:
    """The principal of a developer surface's session (ADR 0154 §6): the person, and the sign-in's time.

    Its credential is a signed value of its own purpose (a cookie is not accepted here, nor this as one), and
    the `user_sessions` row says whether it still holds: ended from My account, expired, or idle too long."""
    payload = read_session(raw[len(SURFACE_PREFIX) :], settings, purpose=SURFACE_PURPOSE)
    sid = payload.get("sid") if payload else None
    if payload is None or not isinstance(sid, str):
        raise unauthorized("unknown or expired session: run `tranibor login`")
    user = await session.get(User, str(payload.get("sub", "")))
    if user is None:
        raise unauthorized("expired session")
    row = await check_surface_session(session, user, sid, request, settings)
    if row.kind == RUNNER_KIND:
        refuse_outside_the_runner_routes(request)
    await _validate_session(session, user, {"sub": user.id, "iat": payload.get("iat"), "sid": sid})
    principal = await _principal_from_user(session, user)
    principal.session_id = row.id
    principal.credential = RUNNER_CREDENTIAL if row.kind == RUNNER_KIND else "surface"
    principal.authenticated_at = int(_aware(row.auth_time).timestamp()) if row.auth_time else None
    _came_through(session, user, _SURFACE_DOORS.get(row.kind))
    return principal


#: The credential of a personal runner's daemon enrolling through the device flow (ADR 0248 §10). It is no
#: person's session for a decision (`decision_session.PERSON_CREDENTIALS` does not hold it).
RUNNER_CREDENTIAL = "runner"
#: The operations a runner session opens, and no other: its enrolment token, then its instance's approval.
RUNNER_OPERATIONS: frozenset[str] = frozenset({"createMyRunnerEnrolment", "approveMyRunnerInstance"})
#: The `code` of every refusal a runner session meets, here and on the two routes it opens.
RUNNER_SESSION = "runner_session"


def runner_session_refusal(detail: str) -> ApiError:
    """The 403 a runner session meets, with its `code`."""
    return ApiError(403, "Forbidden", detail, extra={"code": RUNNER_SESSION})


def refuse_outside_the_runner_routes(request: HTTPConnection) -> None:
    """A runner session opens `RUNNER_OPERATIONS` only: every other route, a socket included, answers 403.

    The route is the one the router matched (`scope["route"]`), never a path read from the request: what is
    allowed is named by its operation, which the contract fixes."""
    route = request.scope.get("route")
    if getattr(route, "operation_id", None) not in RUNNER_OPERATIONS:
        raise runner_session_refusal(
            "a runner session enrols one machine into its owner's runner and opens nothing else: its "
            "enrolment token, then the approval of that machine (ADR 0248 §10)"
        )


#: The credential of an app's session (ADR 0392). It is not of `decision_session.PERSON_CREDENTIALS`: the
#: console's gestures ask for those, an app's ask `app_sessions.AppCtx`.
APP_CREDENTIAL = "app"
#: The `code` of the refusal an app's session meets on a route that is not an app's.
APP_SESSION = "app_session"
#: The operations an app's session opens, and no other: every one of the contract's under
#: `/me/apps/{org}/{app}` (a test compares both). A new route is closed until someone writes it here, and then
#: it depends on `app_sessions.AppCtx`, which a test checks.
APP_OPERATIONS: frozenset[str] = frozenset(
    {
        "answerMyAppQuestion",
        "claimPhoneMessages",
        "decideInApp",
        "deleteMyAppPushSubscription",
        "endMyAppSession",
        "getMyApp",
        "listMyAppPushSubscriptions",
        "listMyAppQuestions",
        "openAppPage",
        "readAppBlock",
        "readAppConversation",
        "readAppItem",
        "readAppItemFile",
        "readAppScreen",
        "readMyAppAccount",
        "registerMyAppDevice",
        "registerMyAppPushSubscription",
        "reportPhoneEvents",
        "reportPhoneMessage",
        "sendAppMessage",
        "signOutOfApp",
        "startAppConversation",
        "startFromApp",
        "streamAppEvents",
        "transcribeInApp",
        "uploadToApp",
    }
)


def _opens_to_an_app(request: HTTPConnection) -> bool:
    """Whether the route the router matched is one of `APP_OPERATIONS`. A socket has no operation: never."""
    return getattr(request.scope.get("route"), "operation_id", None) in APP_OPERATIONS


def app_session_refusal() -> ApiError:
    """The 403 an app's session meets outside its routes, with its `code`."""
    return ApiError(
        403,
        "Forbidden",
        "a session of an app opens that app's routes and nothing else",
        extra={"code": APP_SESSION},
    )


async def _app_principal(
    request: HTTPConnection, session: AsyncSession, settings: Settings, value: dict[str, Any] | None
) -> Principal:
    """The principal of an app's session: the person, and no role anywhere (ADR 0392 §4).

    No membership is read, no group, no space. No identity provider vouches for these people, so neither its
    recheck (ADR 0321) nor the extensions' session validations run (`_validate_session`): the person's account
    and the session's row say whether it holds. The session then sees no organisation at all, until
    `app_sessions.AppCtx` names the installation's."""
    sid = value.get("sid") if value else None
    if value is None or not isinstance(sid, str):
        raise unauthorized("unknown or expired app session: sign in again")
    user = await session.get(User, str(value.get("sub", "")))
    if user is None:
        raise unauthorized("expired session")
    row = await check_app_session(session, user, sid, request, settings)
    signed_in = value.get("iat")
    principal = Principal(
        user_id=user.id,
        email=user.email,
        display_name=user.display_name,
        kind="machine" if user.is_service else "user",
        session_id=row.id,
        credential=APP_CREDENTIAL,
        authenticated_at=int(signed_in) if isinstance(signed_in, int | float) else None,
    )
    # The session's row is written while its person is named (`user_sessions` is its owner's).
    await name_the_user(session, user.id)
    await session.flush()
    await limit_to_organisations(session, [])
    return principal


async def _frame_principal(
    request: HTTPConnection, session: AsyncSession, settings: Settings, raw: str
) -> Principal:
    """The principal of the embedded component's frame token (S63-12): see `embed_frame`. It holds a role in
    ONE organisation, opens a handful of routes, and the conversation it names must be its installation's."""
    from .browser_sessions import check_session

    token = embed_frame.read(raw, settings)
    if token is None:
        raise unauthorized("unknown or expired embed token")
    allowed, conversation_id = embed_frame.route_of(request.scope["method"], request.url.path, token)
    if not allowed:
        raise forbidden("an embed token opens only the routes of the embedded assistant")
    user = await session.get(User, token.user_id)
    if user is None:
        raise unauthorized("expired session")
    payload: dict[str, Any] = {"sub": user.id, "iat": token.issued_at}
    if token.sid is not None:
        payload["sid"] = token.sid
    sid = await check_session(session, user, payload, request, settings)
    await _validate_session(session, user, payload)
    principal = await _principal_from_user(session, user)
    role = principal.org_roles.get(token.org)
    principal.org_roles = {token.org: role} if role is not None else {}
    principal.project_roles = {}
    principal.spaces = {org: slug for org, slug in principal.spaces.items() if org == token.org}
    principal.session_id = sid
    principal.credential = "frame"
    principal.authenticated_at = token.issued_at or None
    _came_through(session, user, EMBED)
    await limit_to_organisations(session, sorted(principal.org_roles))
    await name_the_user(session, user.id)
    if conversation_id is not None:
        record = await session.get(AgentSessionRecord, conversation_id)
        if record is not None and record.installation_id != token.installation_id:
            raise forbidden("this conversation is not that of the embedded assistant")
    return principal


async def principal_of_session(session: AsyncSession, user_id: str, sid: str) -> Principal | None:
    """Who a browser session is, where its cookie is not sent: the content host (ADR 0301 point 6), whose
    address names both in a signed token. `None` once the session ended or expired, or the person is gone.

    As a request's, the session then sees the person's organisations only and names them for row-level
    security."""
    from .browser_sessions import live_session

    await limit_to_organisations(session, ALL_ORGS)
    user = await session.get(User, user_id)
    row = await live_session(session, user_id, sid)
    if user is None or row is None:
        return None
    issued = int(_aware(row.created_at).timestamp())
    await _validate_session(session, user, {"sub": user.id, "iat": issued, "sid": sid})
    principal = await _principal_from_user(session, user)
    principal.session_id = sid
    confidential.arm(session, principal)
    return principal


async def _validate_session(session: AsyncSession, user: User, payload: dict[str, Any]) -> None:
    """Every session's last checks: its person's word from the IdP is recent enough (ADR 0321), then the
    validations declared by the extensions (`edition.declare_session_validation`)."""
    import inspect

    from .edition import SessionRefused, session_validations

    idp_recheck.check_session(user, get_settings(), "session")
    for validation in session_validations():
        try:
            result = validation(session, user, payload)
            if inspect.isawaitable(result):
                await result
        except SessionRefused as refusal:
            raise unauthorized(str(refusal)) from refusal


Me = Annotated[Principal, Depends(current_principal)]


async def require_platform_admin(session: AsyncSession, principal: Principal) -> None:
    """Administering the PLATFORM is a right on the instance, not on an organisation.

    `Principal.is_platform_admin()` is true as soon as one is `org_admin` of ANY organisation. On an
    installation with a single organisation, the community edition (ADR 0024), that is exact: the
    administrator of that organisation IS the administrator of the instance. As soon as there are
    two, it no longer is, and the predicate then granted the `/platform/*` routes (backend
    catalogue, executors, model profiles, gateway keys) to the administrator of any tenant.

    So we demand to be `org_admin` of ALL the organisations of the instance. In single-org, nothing
    changes. In multi-org, it is true of nobody until the enterprise edition has defined a real
    platform role: a refusal, and that is the right default: better a route nobody can reach than a
    route open to the wrong tenant.
    """
    from .db.models import Organization

    # On the WHOLE instance: under the RLS of `organizations`, the count made from the scope of the
    # administrator of a single organisation would be 1, and they would pass for administrator of all.
    async with in_platform_scope(session):
        slugs = set((await session.execute(select(Organization.slug))).scalars().all())
    administered = {org for org, role in principal.org_roles.items() if role == Role.ORG_ADMIN}
    if not slugs or not slugs <= administered:
        if await _granted_by_an_extension(session, principal):
            return
        missing = sorted(slugs - administered)
        raise forbidden(
            "reserved for platform administrators: this right covers the whole instance, and you "
            f"do not administer {missing or 'any organisation'}."
        )


async def is_instance_admin(session: AsyncSession, principal: Principal) -> bool:
    """`require_platform_admin` as a predicate, for a right that changes what a route accepts
    rather than whether it opens."""
    try:
        await require_platform_admin(session, principal)
    except ApiError:
        return False
    return True


async def _granted_by_an_extension(session: AsyncSession, principal: Principal) -> bool:
    """`edition.declare_platform_administrator`: additive, it takes nothing away."""
    import inspect

    from .edition import platform_administrators

    for authority in platform_administrators():
        verdict = authority(session, principal)
        if inspect.isawaitable(verdict):
            verdict = await verdict
        if verdict is True:
            return True
    return False


@dataclass(slots=True)
class ProjectContext:
    """A resolved project, with the organisation and the caller's role."""

    project: Project
    org_slug: str
    principal: Principal

    def require(self, permission: Permission) -> None:
        if not self.principal.can(permission, self.org_slug, self.project.slug):
            raise forbidden(
                f"insufficient rights: `{permission}` needs a higher role on "
                f"{self.org_slug}/{self.project.slug}"
            )

    @property
    def slug(self) -> str:
        return self.project.slug

    @property
    def id(self) -> str:
        return self.project.id


async def resolve_project(session: AsyncSession, identifier: str) -> tuple[Project, str]:
    """Accepts a UUID, `org/slug` (or `org:slug` in a URL segment), or a bare slug if it exists in
    only ONE organisation.

    The bare slug used to drop the `org/` part and take the first project of that name, across all
    organisations: a reader of `a/billing` could land on `b/billing`. A slug present in two
    organisations is now ambiguous, and says so. The `org:slug` form exists because a `/` does not
    fit in `/projects/{id}`.
    """
    project = await session.get(Project, identifier)
    if project is not None:
        org = await session.get(Organization, project.org_id)
        return project, org.slug if org else ""
    separator = "/" if "/" in identifier else ":" if ":" in identifier else ""
    if separator:
        org_slug, slug = identifier.split(separator, 1)
        # A former slug of the organisation resolves to it: an MCP address or a qualified id copied
        # before a rename keeps working, and the caller gets the CURRENT slug (ADR 0090).
        org_slug = await current_slug(session, org_slug)
        project = (
            await session.execute(
                select(Project)
                .join(Organization, Project.org_id == Organization.id)
                .where(Organization.slug == org_slug, Project.slug == slug)
            )
        ).scalar_one_or_none()
        if project is None:
            raise not_found("Project", identifier)
        return project, org_slug
    candidates = (await session.execute(select(Project).where(Project.slug == identifier))).scalars().all()
    if not candidates:
        raise not_found("Project", identifier)
    if len(candidates) > 1:
        raise not_found("Project", f"{identifier} (ambiguous: specify `org/{identifier}`)")
    org = await session.get(Organization, candidates[0].org_id)
    return candidates[0], org.slug if org else ""


async def _project_context(
    id: str, session: AsyncSession, principal: Principal, *, serves_a_space: bool
) -> ProjectContext:
    project, org_slug = await resolve_project(session, id)
    context = ProjectContext(project=project, org_slug=org_slug, principal=principal)
    if is_space(project) and not serves_a_space:
        # The project frame is not a space's (ADR 0348 §5): its members, settings, connectors, routing and
        # danger zone mean nothing there. Answered like a project that does not exist, owner included.
        raise not_found("Project", id)
    if principal.role_for(org_slug, project.slug) is None:
        # No role at all on it, nor one of its organisation that reaches it (ADR 0372): the project does not
        # exist for this caller. A 403 naming `org/slug` told whoever held an id (a log, a shared link) that
        # it was a project of another organisation, and which. Row-level security hides it the same way on
        # PostgreSQL; this holds on every backend, and for a bare slug or `org/slug` that resolved to
        # another organisation's project.
        raise not_found("Project", id)
    context.require(Permission.PROJECT_READ)
    bind(project=f"{org_slug}/{project.slug}")
    return context


async def project_context(id: str, session: Db, principal: Me) -> ProjectContext:
    """The project frame of `/projects/{id}/...`: a team's project, 404 for a member's space."""
    return await _project_context(id, session, principal, serves_a_space=False)


async def space_capable_project_context(id: str, session: Db, principal: Me) -> ProjectContext:
    """The project frame of a route declared able to serve a member's space as well (ADR 0348 §5): what a
    notice or the console links to for a space's work (its work items, its actions, its live events). The
    space's own row-level security and roles still decide who reads it."""
    return await _project_context(id, session, principal, serves_a_space=True)


ProjectCtx = Annotated[ProjectContext, Depends(project_context)]
#: `ProjectCtx` on a route that serves a member's space too; every other route of the frame 404s for one.
SpaceCapableProjectCtx = Annotated[ProjectContext, Depends(space_capable_project_context)]


async def run_claims(
    id: str,
    session: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> RunClaims:
    """Authenticates a runner: the JWT must carry **this** run and not be expired."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized("missing run token")
    try:
        claims = verify_run_token(authorization.split(" ", 1)[1].strip())
    except jwt.PyJWTError as exc:
        raise forbidden(f"invalid run token: {exc}") from exc
    if claims.run_id != id:
        raise forbidden("this token belongs to another run")
    bind(run_id=claims.run_id, project=claims.project_slug, work_item=claims.work_item_key)
    # A run token is minted by the platform for ONE run: the scope is already in the token
    # (`claims.run_id`, checked by every route), not in an organisation.
    await limit_to_organisations(session, ALL_ORGS)
    return claims


RunAuth = Annotated[RunClaims, Depends(run_claims)]


def _network_token(id: str, authorization: str | None) -> tuple[RunClaims, bool]:
    """The run's claims from its run token or its egress token, and whether it was the egress one."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized("missing run token")
    token = authorization.split(" ", 1)[1].strip()
    egress = False
    try:
        claims = verify_run_token(token)
    except jwt.PyJWTError:
        try:
            claims, egress = verify_egress_token(token), True
        except jwt.PyJWTError as exc:
            raise forbidden(f"invalid run or egress token: {exc}") from exc
    if claims.run_id != id:
        raise forbidden("this token belongs to another run")
    return claims, egress


async def network_claims(
    id: str,
    session: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> RunClaims:
    """A run's network routes (ADR 0115): its run token, or its egress token — the one the proxy
    variables carry, which the agent inherits. Every other internal route takes the run token only."""
    claims, _ = _network_token(id, authorization)
    bind(run_id=claims.run_id, project=claims.project_slug, work_item=claims.work_item_key)
    await limit_to_organisations(session, ALL_ORGS)
    return claims


NetworkAuth = Annotated[RunClaims, Depends(network_claims)]


async def report_claims(
    id: str,
    session: Db,
    authorization: Annotated[str | None, Header()] = None,
    x_tranibor_egress_key: Annotated[str | None, Header()] = None,
    x_choregos_egress_key: Annotated[str | None, Header()] = None,
) -> RunClaims:
    """The proxy's report (ADR 0145): the run token, or the egress token WITH the proxy's own key.

    The agent inherits the egress token, not the key: without this, it could post its own run's
    counters. A deployment that configured no key accepts the egress token alone, as before. The key
    comes in `X-Tranibor-Egress-Key` (the former name is not read since 0.34.0, ADR 0226)."""
    claims, egress = _network_token(id, authorization)
    key = get_settings().egress_report_key
    sent = x_tranibor_egress_key or x_choregos_egress_key or ""
    if egress and key and not hmac.compare_digest(sent.encode(), key.encode()):
        raise forbidden("a report made with the egress token needs the egress proxy's key")
    bind(run_id=claims.run_id, project=claims.project_slug, work_item=claims.work_item_key)
    await limit_to_organisations(session, ALL_ORGS)
    return claims


ReportAuth = Annotated[RunClaims, Depends(report_claims)]


async def refuse_closed_run(session: AsyncSession, run_id: str) -> None:
    """A closed run's API writes, mints and serves nothing more (ADR 0143): one typed 409.

    A run token cannot be revoked before it expires, so a process that outlives its run — a cancel
    that failed, a pod slow to die, a queued pod that starts late — still authenticates. What it
    finds is its run, closed. The refusal is logged (`run.closed_refused`): a pod replayed after its
    result is routine, a process still knocking long after the end is something an operator wants
    to find. A run that does not exist is the route's own 404, and a hosted session's pod
    (`session-…`) is not a run.
    """
    run = await session.get(Run, run_id)
    if run is not None and run_is_closed(run):
        _run_log.info("run.closed_refused", run_id=run_id, status=run.status)
        raise run_closed(run_id)


async def open_run_claims(id: str, session: Db, claims: RunAuth) -> RunClaims:
    """A runner authenticated for THIS run, which is still open. Authentication comes first: a
    caller without the run's token learns nothing of the run's state."""
    await refuse_closed_run(session, id)
    return claims


#: The run token of a run that is still open: every route of the run's API takes this one, except
#: the journals a late process may still append to and the result's own idempotent answer.
OpenRunAuth = Annotated[RunClaims, Depends(open_run_claims)]


async def open_network_claims(id: str, session: Db, claims: NetworkAuth) -> RunClaims:
    """The run's network, read with its run token or its egress token, while the run is open: a
    closed run loses its network (ADR 0143)."""
    await refuse_closed_run(session, id)
    return claims


OpenNetworkAuth = Annotated[RunClaims, Depends(open_network_claims)]


async def gateway_run(
    id: str,
    session: Db,
    authorization: Annotated[str | None, Header()] = None,
) -> str:
    """The gateway's callback, for ONE run (S64-08b): its bearer is the run id signed with the gateway's
    master key (`gateway_context_signature`). A run token, an API token or another run's signature is
    refused; without a master key, every caller is."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise unauthorized("missing gateway signature")
    expected = gateway_context_signature(id)
    if expected is None or not hmac.compare_digest(authorization.split(" ", 1)[1].strip(), expected):
        raise forbidden("invalid gateway signature for this run")
    bind(run_id=id)
    # Signed for ONE run: the scope is the run id, checked above, not an organisation.
    await limit_to_organisations(session, ALL_ORGS)
    return id


GatewayAuth = Annotated[str, Depends(gateway_run)]


@dataclass(slots=True)
class Page:
    cursor: str | None = None
    limit: int = 50


async def pagination(
    cursor: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page:
    return Page(cursor=cursor, limit=limit)


Pagination = Annotated[Page, Depends(pagination)]
