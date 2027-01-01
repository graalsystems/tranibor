# SPDX-License-Identifier: Apache-2.0
"""An organisation's customers (S112-24, ADR 0393): making one, reading them, changing and removing one.

**Who sees what.** Every function here is for the organisation's administrator (`app:manage`, checked by the
routes). They see every customer, those whose project they hold no role on too: the reads are made in
`confidential.unfiltered`. What is read of a project is its configuration, names and counts; never a work
item, a message or a secret.

**All or nothing.** `install` commits nothing and talks to nobody: the caller commits, then sends the mails
(`Installed.mails`) and starts the project's provisioning (`provision`)."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStoreError
from tranibor_contracts import EventType, ProjectConfig, Role
from tranibor_core import utcnow
from tranibor_core.domain import Message
from tranibor_core.plugins import app_personal
from tranibor_core.plugins.apps import secret_properties
from tranibor_core.temporal_connection import organisation_scope

from ... import audit
from ...browser_sessions import APP_KIND
from ...config import Settings
from ...db.models import (
    Action,
    Agent,
    AgentVersion,
    AppDevice,
    AppExport,
    AppGrant,
    AppInstallation,
    AppInvitation,
    AppRollout,
    AppRolloutStep,
    AppSignInCode,
    AppUpload,
    AuditLog,
    HumanRequest,
    Membership,
    Organization,
    OrgPlugin,
    Project,
    ProjectAgent,
    PushSubscription,
    User,
    UserSession,
    WorkflowDef,
    WorkItem,
)
from ...db.session import in_platform_scope, session_scope
from ...decision_session import PERSON_CREDENTIALS
from ...errors import ApiError, conflict, forbidden, not_found, unprocessable, upstream
from ...extensions import GestureRequest, check_gesture
from ...logging import get_logger
from ...object_store import object_store
from ...rbac import Principal
from ...schemas import ProjectCreate
from ...theme import contrast_ratio, load_defaults
from .. import confidential, project_roles
from ..agent_catalogue import named_agents
from ..definitions import workflow_model
from ..installation import bring_template_knowledge
from ..memberships import after_membership_ended, after_role_changed
from ..organisations import organisation_by_slug
from ..plugin_files import AppFiles, app_at
from ..project_creation import create_project_as
from ..schedule_windows import with_time_zone
from ..spaces import is_space
from ..template_knowledge import drop_project_bases
from ..tickets import tracker_is_internal
from ..usage_activity import month_of
from . import mail, people, readiness, usage, versions
from .addresses import app_url

log = get_logger("tranibor.apps.installations")

#: The most characters of JSON the settings of one customer may take.
SETTINGS_CHARS: Final = 65_536
LOGO_BYTES: Final = 65_536
_LOGO: Final = re.compile(r"data:image/(?:png|svg\+xml);base64,([A-Za-z0-9+/]+={0,2})")
#: The contrast a partner's colour must have with the page it is drawn on: the theme's minimum for what is
#: not text (`nontext.ring`, WCAG 1.4.11). The words on the colour are black or white, one of which always
#: reads.
COLOUR_CONTRAST: Final = 3.0
#: The statuses of a rollout that still moves customers (`versions._LIVE`).
_LIVE_ROLLOUT: Final = ("planned", "running", "waiting")


# ───────────────────────────── the apps that can be installed ─────────────────────────────


async def installable(session: AsyncSession, org_id: str) -> list[dict[str, Any]]:
    rows = (
        await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == org_id).order_by(OrgPlugin.name))
    ).scalars()
    found: list[dict[str, Any]] = []
    for row in list(rows):
        for name in sorted((row.contents or {}).get("apps") or []):
            files = await app_at(session, org_id, row.digest, str(name))
            # A personal app is installed by its person, never for a customer (ADR 0401).
            if files is not None and not app_personal.is_personal(files.document):
                found.append(_installable(row, str(name), files.document))
    return found


def _installable(row: OrgPlugin, name: str, document: Mapping[str, Any]) -> dict[str, Any]:
    metadata = document["metadata"]
    needs = document.get("needs") or {}
    return {
        "plugin": row.name,
        "app": name,
        "display": metadata["display"],
        "description": metadata.get("description"),
        "version": row.version,
        "language": metadata.get("language") or "en",
        "currency": metadata.get("currency") or "EUR",
        "settings": document.get("settings") or {"type": "object", "properties": {}},
        "roles": [
            {"name": role, "display": (declared or {}).get("display") or role}
            for role, declared in (document.get("roles") or {}).items()
        ],
        "needs": {
            "connectors": [
                {
                    "name": need["name"],
                    "server": need.get("server"),
                    "profile": need.get("profile"),
                    "operations": list(need.get("operations") or []),
                    "optional": bool(need.get("optional")),
                    "why": need.get("why"),
                }
                for need in needs.get("connectors") or []
            ],
            "features": list(needs.get("features") or []),
        },
    }


# ───────────────────────────── what is filled in ─────────────────────────────


def _secret_settings(schema: Mapping[str, Any]) -> set[str]:
    """The settings the app marks as secret, never read back: a version installed before the validator
    refused them."""
    return secret_properties(schema)


def _said(validator: str, value: Any) -> str:
    """What a setting does not meet, never repeating what was typed."""
    if validator == "type":
        return f"must be of type {value}"
    if validator == "enum":
        return "must be one of " + ", ".join(str(v) for v in value)
    return f"does not meet `{validator}`: {value}"[:200]


def checked_settings(
    document: Mapping[str, Any], given: Mapping[str, Any], *, missing_ok: bool = False
) -> dict[str, Any]:
    """`given` with the schema's defaults, or a 422 with the path of each thing wrong. `missing_ok`: a
    required setting that is absent is no error (a version change: the customer becomes `incomplete`)."""
    schema = document.get("settings") or {"type": "object"}
    settings = dict(given)
    for name, declared in (schema.get("properties") or {}).items():
        if name not in settings and isinstance(declared, Mapping) and "default" in declared:
            settings[name] = declared["default"]
    if len(json.dumps(settings)) > SETTINGS_CHARS:
        raise unprocessable(f"the settings take more than {SETTINGS_CHARS} characters")
    errors: list[dict[str, Any]] = []
    try:
        for error in Draft202012Validator(schema).iter_errors(settings):
            path = [str(part) for part in error.absolute_path]
            if error.validator == "required":
                if missing_ok:
                    continue
                missing = [str(n) for n in error.validator_value if n not in error.instance]
                errors += [
                    {"loc": ["body", "settings", *path, name], "msg": "is required", "code": "required"}
                    for name in missing
                    if f"'{name}'" in error.message
                ]
                continue
            errors.append(
                {
                    "loc": ["body", "settings", *path],
                    "msg": _said(str(error.validator), error.validator_value),
                    "code": str(error.validator),
                }
            )
    except Exception as broken:  # a schema that cannot be followed (a reference to nowhere)
        log.warning("apps.settings_schema", error=type(broken).__name__)
        raise conflict("the app's settings cannot be checked: its schema cannot be read") from broken
    if errors:
        said = "; ".join(f"{'.'.join(e['loc'][2:]) or 'settings'} {e['msg']}" for e in errors[:5])
        raise unprocessable(f"the settings are not what the app asks: {said}", errors)
    return settings


def checked_look(look: Mapping[str, Any] | None) -> dict[str, str]:
    """The colour and the logo, or a 422; a colour too pale says its ratio."""
    kept: dict[str, str] = {}
    if not look:
        return kept
    if colour := look.get("colour"):
        ratio = contrast_ratio(str(colour), load_defaults()["light"]["background"])
        if ratio < COLOUR_CONTRAST:
            said = f"`{colour}` contrasts {ratio:.2f}:1 with the page: the theme asks {COLOUR_CONTRAST:g}:1"
            raise unprocessable(said, [{"loc": ["body", "look", "colour"], "msg": said, "code": "contrast"}])
        kept["colour"] = str(colour)
    if logo := look.get("logo"):
        found = _LOGO.fullmatch(str(logo))
        try:
            size = len(base64.b64decode(found.group(1), validate=True)) if found else 0
        except (binascii.Error, ValueError):
            size = 0
        if not 0 < size <= LOGO_BYTES:
            raise unprocessable(
                "the logo is a PNG or an SVG as a base64 data address, 64 KiB at most",
                [{"loc": ["body", "look", "logo"], "msg": "not a logo", "code": "logo"}],
            )
        kept["logo"] = str(logo)
    return kept


def checked_time_zone(zone: str) -> str:
    try:
        ZoneInfo(zone)
    except (KeyError, ValueError, OSError) as unknown:
        raise unprocessable(
            f"`{zone[:64]}` is not a time zone",
            [{"loc": ["body", "time_zone"], "msg": "not a time zone", "code": "time_zone"}],
        ) from unknown
    return zone


async def lock(session: AsyncSession, name: str) -> None:
    """Requests that would make the same thing queue until the transaction ends (PostgreSQL; SQLite has one
    writer)."""
    if session.get_bind().dialect.name == "postgresql":
        await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(name, 0))))


# ───────────────────────────── making a customer ─────────────────────────────


@dataclass(frozen=True, slots=True)
class Invited:
    invitation: AppInvitation
    link: str
    #: The message to send after the commit, or None.
    message: Message | None


@dataclass(frozen=True, slots=True)
class Installed:
    installation: AppInstallation
    #: False: the same request made it before.
    new: bool
    invitations: list[Invited] = field(default_factory=list)
    send: mail.Sender | None = None


@dataclass(frozen=True, slots=True)
class Request:
    """`AppInstall`, as the route read it."""

    plugin: str
    app: str
    slug: str
    customer: str
    reference: str | None
    language: str | None
    time_zone: str | None
    settings: Mapping[str, Any]
    look: Mapping[str, Any] | None
    project: str | None
    #: (user id, project role); None: the caller, as owner.
    team: Sequence[tuple[str, str]] | None
    #: (address, display name, role, send the mail)
    people: Sequence[tuple[str, str | None, str, bool]]


async def install(
    session: AsyncSession,
    principal: Principal,
    org: str,
    body: Request,
    *,
    key: str,
    digest: str,
    settings: Settings,
) -> Installed:
    """The customer's project, its installation and its first invitations, in the caller's transaction."""
    organisation = await organisation_by_slug(session, org)
    key_digest = hashlib.sha256(key.encode()).hexdigest()
    await lock(session, f"app-install:{organisation.id}:key:{key_digest}")
    async with confidential.unfiltered(session):
        earlier = (
            await session.execute(
                select(AppInstallation).where(
                    AppInstallation.org_id == organisation.id, AppInstallation.request_key == key_digest
                )
            )
        ).scalar_one_or_none()
        if earlier is not None:
            if earlier.request_digest != digest:
                raise conflict(
                    "this `Idempotency-Key` was used for another request: send a new one",
                    extra={"code": "key_reused"},
                )
            return Installed(earlier, new=False)
        for name in sorted({f"slug:{body.slug}", f"project:{body.project or body.slug}"}):
            await lock(session, f"app-install:{organisation.id}:{name}")
        await _refuse_taken(session, organisation, body.slug)
        row, files = await _app_of(session, organisation.id, body.plugin, body.app)
        document = files.document
        if app_personal.is_personal(document):
            raise conflict(
                "this app works with a person's own account: each member installs it for themselves",
                extra={"code": "personal_app"},
            )
        values = checked_settings(document, body.settings)
        look = checked_look(body.look)
        zone = checked_time_zone(body.time_zone or "UTC")
        invitees = _checked_people(document, body.people)
        await _checked_team(session, organisation.id, body.team)
        template = f"plugin:{row.name}/{document['template']}"
        await check_gesture(
            session,
            GestureRequest(
                "app.install",
                organisation.slug,
                principal,
                {"app": f"{row.name}/{body.app}", "project": body.project or body.slug},
            ),
        )

        if body.project is None:
            made = await create_project_as(
                session,
                principal,
                org,
                ProjectCreate(
                    slug=body.slug,
                    name=body.customer,
                    template_ref=template,
                    config=ProjectConfig.model_validate({"slug": body.slug, "org": org}),
                    inputs=values,
                ),
                customer=True,
            )
            project = (await session.execute(select(Project).where(Project.id == made.id))).scalar_one()
            project.confidential = True
            await _refuse_external(session, project)
        else:
            project = await _given_project(session, organisation, body.project, template, app=body.slug)
            project.provision_state = {**(project.provision_state or {}), "inputs": values}
            # The bases a customer removed from it took away, or that its template did not ship at its birth.
            await bring_template_knowledge(session, project)

        installation = AppInstallation(
            org_id=organisation.id,
            project_id=project.id,
            slug=body.slug,
            plugin=row.name,
            app_name=body.app,
            plugin_version=row.version,
            plugin_digest=row.digest,
            customer=body.customer,
            reference=body.reference,
            settings=values,
            look=look or None,
            language=body.language or document["metadata"].get("language") or "en",
            time_zone=zone,
            created_by=principal.user_id,
            request_key=key_digest,
            request_digest=digest,
        )
        session.add(installation)
        await session.flush()
        # What the project pinned before this customer: removing the customer leaves those.
        held_pins = await _pinned(session, organisation.id, project.id)
        installation.pins = await pin_agents(session, principal, organisation, project, row.name)
        _set_time_zone(project, zone, former=None)
        if body.project is None:
            await _team_of_new_project(session, principal, organisation, project, body.team)
        else:
            await _team_of_given_project(session, principal, organisation, project, body.team)
        invited, send = await _invite(
            session, principal, organisation, installation, files, invitees, settings
        )
        from . import rollouts  # it imports this module

        # While customers move to a version, a new one is given that version.
        await rollouts.follow_live(session, principal, organisation, project, installation)
        await refresh(session, installation)
        await _record(
            session,
            principal,
            "app.install",
            installation,
            app=f"{row.name}/{body.app}",
            version=installation.plugin_version,
            project=project.slug,
            project_id=project.id,
            new_project=body.project is None,
            held_pins=held_pins,
        )
        await session.flush()
    return Installed(installation, new=True, invitations=invited, send=send)


# ───────────────────────────── a member's own app (ADR 0401) ─────────────────────────────


@dataclass(frozen=True, slots=True)
class PersonalRequest:
    """`AppPersonalInstall`, as the route read it."""

    plugin: str
    app: str
    slug: str
    language: str | None
    time_zone: str | None
    settings: Mapping[str, Any]


async def require_member(session: AsyncSession, principal: Principal, organisation: Organization) -> User:
    """The caller, a person in their own session and a member of the organisation itself."""
    if principal.kind != "user" or principal.credential not in PERSON_CREDENTIALS:
        raise forbidden("your own apps are yours in your own session: a token does nothing with them")
    member = await session.scalar(
        select(Membership.id).where(
            Membership.user_id == principal.user_id,
            Membership.org_id == organisation.id,
            Membership.project_id.is_(None),
        )
    )
    user = await session.get(User, principal.user_id)
    if member is None or user is None:
        raise forbidden(f"installing an app for oneself takes being a member of {organisation.slug}")
    return user


def refuse_when_off(organisation: Organization) -> None:
    """403 `personal_apps_off` when the organisation turned personal apps off (ADR 0401)."""
    if app_personal.personal_apps_of(organisation.settings) == app_personal.OFF:
        raise ApiError(
            403,
            "Forbidden",
            f"{organisation.slug} turned personal apps off",
            extra={"code": "personal_apps_off"},
        )


async def install_for_oneself(
    session: AsyncSession,
    principal: Principal,
    org: str,
    body: PersonalRequest,
    *,
    key: str,
    digest: str,
) -> Installed:
    """A new confidential project whose one person, and only reader, is the caller: their role on it, their
    grant of the app. Nobody else is named, invited or given a role."""
    organisation = await organisation_by_slug(session, org)
    user = await require_member(session, principal, organisation)
    refuse_when_off(organisation)
    key_digest = hashlib.sha256(f"{principal.user_id}:{key}".encode()).hexdigest()
    await lock(session, f"app-install:{organisation.id}:key:{key_digest}")
    async with confidential.unfiltered(session):
        earlier = (
            await session.execute(
                select(AppInstallation).where(
                    AppInstallation.org_id == organisation.id, AppInstallation.request_key == key_digest
                )
            )
        ).scalar_one_or_none()
        if earlier is not None:
            if earlier.request_digest != digest:
                raise conflict(
                    "this `Idempotency-Key` was used for another request: send a new one",
                    extra={"code": "key_reused"},
                )
            return Installed(earlier, new=False)
        for name in sorted({f"slug:{body.slug}", f"project:{body.slug}"}):
            await lock(session, f"app-install:{organisation.id}:{name}")
        await _refuse_taken(session, organisation, body.slug)
        row, files = await _app_of(session, organisation.id, body.plugin, body.app)
        document = files.document
        if not app_personal.is_personal(document) or len(document["roles"]) != 1:
            raise conflict(
                "this app is installed for a customer, by an administrator of the organisation",
                extra={"code": "not_a_personal_app"},
            )
        values = checked_settings(document, body.settings)
        zone = checked_time_zone(body.time_zone or "UTC")
        name = mail.one_line(principal.display_name or "") or principal.email
        template = f"plugin:{row.name}/{document['template']}"
        await check_gesture(
            session,
            GestureRequest(
                "app.install",
                organisation.slug,
                principal,
                {"app": f"{row.name}/{body.app}", "project": body.slug},
            ),
        )
        made = await create_project_as(
            session,
            principal,
            org,
            ProjectCreate(
                slug=body.slug,
                name=name[:120],
                template_ref=template,
                config=ProjectConfig.model_validate({"slug": body.slug, "org": org}),
                inputs=values,
            ),
            customer=True,
            for_oneself=True,
        )
        project = (await session.execute(select(Project).where(Project.id == made.id))).scalar_one()
        project.confidential = True
        project.app_person_id = user.id
        project.app_agreed = app_personal.agreement(document)
        config = project.config or {}
        if config.get("schedules") or config.get("triggers"):
            raise conflict(
                "the app's template starts work by itself, which nobody is behind",
                extra={"code": "opening_not_allowed"},
            )
        await _refuse_external(session, project)
        installation = AppInstallation(
            org_id=organisation.id,
            project_id=project.id,
            slug=body.slug,
            plugin=row.name,
            app_name=body.app,
            plugin_version=row.version,
            plugin_digest=row.digest,
            customer=name[:120],
            settings=values,
            language=body.language or document["metadata"].get("language") or "en",
            time_zone=zone,
            created_by=principal.user_id,
            request_key=key_digest,
            request_digest=digest,
        )
        session.add(installation)
        await session.flush()
        held_pins = await _pinned(session, organisation.id, project.id)
        installation.pins = await pin_agents(session, principal, organisation, project, row.name)
        _set_time_zone(project, zone, former=None)
        (role,) = document["roles"]
        session.add(
            AppGrant(org_id=organisation.id, installation_id=installation.id, user_id=user.id, role=role)
        )
        await session.flush()
        await refresh(session, installation)
        await _record(
            session,
            principal,
            "app.install",
            installation,
            app=f"{row.name}/{body.app}",
            version=installation.plugin_version,
            project=project.slug,
            project_id=project.id,
            new_project=True,
            held_pins=held_pins,
            for_oneself=True,
        )
        await session.flush()
    return Installed(installation, new=True)


async def own(session: AsyncSession, principal: Principal, org: str, app: str) -> AppInstallation:
    """The caller's own installation; 404 for every other."""
    organisation = await organisation_by_slug(session, org)
    await require_member(session, principal, organisation)
    async with confidential.unfiltered(session):
        found = (
            await session.execute(
                select(AppInstallation)
                .join(Project, Project.id == AppInstallation.project_id)
                .where(
                    AppInstallation.org_id == organisation.id,
                    AppInstallation.slug == app,
                    Project.app_person_id == principal.user_id,
                )
            )
        ).scalar_one_or_none()
    if found is None:
        raise not_found("App", app)
    return found


async def _refuse_taken(session: AsyncSession, organisation: Organization, slug: str) -> None:
    taken = await session.execute(
        select(AppInstallation.id).where(
            AppInstallation.org_id == organisation.id, AppInstallation.slug == slug
        )
    )
    if taken.first() is not None:
        raise conflict(f"a customer `{slug}` already exists", extra={"code": "app_exists"})


async def _app_of(session: AsyncSession, org_id: str, plugin: str, app: str) -> tuple[OrgPlugin, AppFiles]:
    """The installed plugin, held at this version until the transaction ends, and its app. `versions.pin`
    keeps the files whose digest is about to be written."""
    row = (
        await session.execute(
            select(OrgPlugin)
            .where(OrgPlugin.org_id == org_id, OrgPlugin.name == plugin)
            .with_for_update(read=True)
        )
    ).scalar_one_or_none()
    if row is None or app not in ((row.contents or {}).get("apps") or []):
        raise not_found("App", f"{plugin}/{app}")
    await versions.pin(session, org_id, row.digest)
    files = await app_at(session, org_id, row.digest, app)
    if files is None:
        raise conflict("this version of the app cannot be read", extra={"code": "plugin_version_gone"})
    return row, files


def _checked_people(
    document: Mapping[str, Any], invitees: Sequence[tuple[str, str | None, str, bool]]
) -> list[tuple[str, str | None, str, bool]]:
    found: list[tuple[str, str | None, str, bool]] = []
    for email, display_name, role, send_mail in invitees:
        address = people.address_of(email)
        if address is None:
            raise unprocessable("not an e-mail address", extra={"code": "email_invalid"})
        if any(address == other for other, *_ in found):
            raise unprocessable("the same address is invited twice", extra={"code": "email_twice"})
        people.role_of_the_app(list(document["roles"]), role)
        found.append((address, mail.one_line(display_name or "") or None, role, send_mail))
    return found


async def _checked_team(session: AsyncSession, org_id: str, team: Sequence[tuple[str, str]] | None) -> None:
    if team is None:
        return
    users = [user for user, _ in team]
    if len(set(users)) != len(users):
        raise unprocessable("`team` names the same person twice", extra={"code": "team_twice"})
    if not any(role == Role.PROJECT_OWNER for _, role in team):
        raise unprocessable(
            "`team` holds one `project_owner` at least: somebody must be able to approve what waits",
            extra={"code": "team_without_owner"},
        )
    members = set(
        (
            await session.execute(
                select(Membership.user_id)
                .join(User, User.id == Membership.user_id)
                .where(Membership.org_id == org_id, Membership.user_id.in_(users), User.is_service.is_(False))
            )
        ).scalars()
    )
    if set(users) - members:
        raise unprocessable(
            "`team` names somebody who is not a member of the organisation", extra={"code": "not_a_member"}
        )


async def _refuse_external(session: AsyncSession, project: Project) -> None:
    if not await tracker_is_internal(session, project):
        raise conflict(
            f"the tracker of `{project.slug}` is external: an app needs the internal one",
            extra={"code": "tracker_external"},
        )


async def _given_project(
    session: AsyncSession, organisation: Organization, slug: str, template: str, *, app: str
) -> Project:
    """An existing project that may hold the app: never one that held another customer."""
    project = (
        await session.execute(
            select(Project).where(Project.org_id == organisation.id, Project.slug == slug).with_for_update()
        )
    ).scalar_one_or_none()
    if project is None:
        raise not_found("Project", f"{organisation.slug}/{slug}")
    if project.app_person_id is not None:
        raise conflict(
            f"`{slug}` holds what a member did with their own account: no customer is given it",
            extra={"code": "project_of_a_person"},
        )
    if is_space(project):
        raise conflict("a member's space cannot hold a customer", extra={"code": "project_is_a_space"})
    if project.status == "archived":
        raise conflict(f"`{slug}` is archived", extra={"code": "project_archived"})
    if not project.confidential:
        raise conflict(
            f"`{slug}` is not confidential: a customer's project is",
            extra={"code": "project_not_confidential"},
        )
    if str(project.template_ref or "").partition("@")[0] != template:
        raise conflict(
            f"`{slug}` was not made from the app's template", extra={"code": "project_other_template"}
        )
    bound = await session.execute(select(AppInstallation.id).where(AppInstallation.project_id == project.id))
    if bound.first() is not None:
        raise conflict(f"`{slug}` already holds a customer", extra={"code": "project_bound"})
    # A removed customer leaves its work in its project, for the day it comes back under the same name.
    removed = await session.execute(
        select(AuditLog.payload).where(AuditLog.org_id == organisation.id, AuditLog.action == "app.remove")
    )
    former = {
        payload.get("customer_slug")
        for payload in removed.scalars()
        if payload and payload.get("project_id") == project.id
    }
    if former - {app}:
        raise conflict(
            f"`{slug}` holds the work of a customer who was removed: another customer needs a project of "
            "their own",
            extra={"code": "project_of_another_customer"},
        )
    await _refuse_external(session, project)
    return project


def version_to_pin(agent: Agent, written: Sequence[tuple[int, str | None]], plugin: str) -> int | None:
    """The revision the plugin ships now; never one that is kept out of production (above `stable`)."""
    ours = [
        version
        for version, by in written
        if (by or "").startswith(f"plugin:{plugin}/")
        and (agent.stable_version is None or version <= agent.stable_version)
    ]
    return max(ours, default=agent.stable_version or max((v for v, _ in written), default=None))


async def _pinned(session: AsyncSession, org_id: str, project_id: str) -> list[str]:
    """The slugs of the agents the project pins."""
    found = await session.execute(
        select(Agent.slug)
        .join(ProjectAgent, ProjectAgent.agent_id == Agent.id)
        .where(Agent.org_id == org_id, ProjectAgent.project_id == project_id)
        .order_by(Agent.slug)
    )
    return list(found.scalars())


async def pin_agents(
    session: AsyncSession, principal: Principal, organisation: Organization, project: Project, plugin: str
) -> dict[str, int]:
    """Pin every agent the project's workflows name, and return what this customer runs. A pin the project
    already holds is kept."""
    workflows = (
        await session.execute(
            select(WorkflowDef).where(WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True))
        )
    ).scalars()
    slugs = sorted(set().union(*(named_agents(workflow_model(row)) for row in list(workflows)), set()))
    pins: dict[str, int] = {}
    for slug in slugs:
        agent = (
            await session.execute(select(Agent).where(Agent.org_id == organisation.id, Agent.slug == slug))
        ).scalar_one_or_none()
        if agent is None:
            continue
        held = (
            await session.execute(
                select(ProjectAgent).where(
                    ProjectAgent.project_id == project.id, ProjectAgent.agent_id == agent.id
                )
            )
        ).scalar_one_or_none()
        if held is not None:
            if held.version is not None:
                pins[slug] = held.version
            continue
        written = await session.execute(
            select(AgentVersion.version, AgentVersion.created_by).where(AgentVersion.agent_id == agent.id)
        )
        version = version_to_pin(agent, written.tuples().all(), plugin)
        if version is None:
            continue
        session.add(
            ProjectAgent(
                project_id=project.id,
                org_id=organisation.id,
                agent_id=agent.id,
                version=version,
                overrides={},
            )
        )
        pins[slug] = version
        await audit.record(
            session,
            principal,
            "agent.pin",
            org_id=organisation.id,
            target_type="agent",
            target_id=agent.id,
            project=project.slug,
            version=version,
            channel=None,
        )
    await session.flush()
    return pins


def _set_time_zone(project: Project, zone: str, *, former: str | None) -> None:
    """The customer's zone in the project's schedules that name none, or name the customer's former one."""
    config = ProjectConfig.model_validate(project.config)
    if not config.schedules:
        return
    mine = [
        s.model_copy(update={"time_zone": None}) if former is not None and s.time_zone == former else s
        for s in config.schedules
    ]
    schedules = [s.model_dump(mode="json", exclude_none=True) for s in with_time_zone(mine, zone)]
    project.config = {**project.config, "schedules": schedules}


async def _audit_member(
    session: AsyncSession, principal: Principal, project: Project, action: str, user_id: str, role: str
) -> None:
    await audit.record(
        session,
        principal,
        action,
        org_id=project.org_id,
        target_type="user",
        target_id=user_id,
        role=role,
        project=project.slug,
    )


async def _give(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    user_id: str,
    role: str,
    reason: project_roles.Reason,
    held: Membership | None,
) -> Membership:
    """A role on the customer's project, through the one door."""
    async with in_platform_scope(session):
        address = (await session.execute(select(User.email).where(User.id == user_id))).scalar_one()
    return await project_roles.give(
        session,
        principal,
        organisation,
        project,
        user_id=user_id,
        address=address,
        role=role,
        reason=reason,
        held=held,
    )


async def _team_of_new_project(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    team: Sequence[tuple[str, str]] | None,
) -> None:
    """`create_project_as` made the caller the owner: `team` says who holds what instead."""
    own = (
        await session.execute(
            select(Membership).where(
                Membership.user_id == principal.user_id, Membership.project_id == project.id
            )
        )
    ).scalar_one_or_none()
    # None when an extension refused the creator's role (`create_project_as`): the team, when given, still
    # says who holds what; without one the customer's project has no member.
    wanted = (
        dict(team)
        if team is not None
        else ({principal.user_id: str(Role.PROJECT_OWNER)} if own is not None else {})
    )
    role = wanted.get(principal.user_id)
    if own is None:
        pass
    elif role is None:
        await session.delete(own)
        await after_membership_ended(
            session, principal, organisation, principal.user_id, project_id=project.id
        )
        await _audit_member(
            session, principal, project, "member.remove", principal.user_id, str(Role.PROJECT_OWNER)
        )
    else:
        await _give(session, principal, organisation, project, principal.user_id, str(role), "team", own)
    for user_id, given in wanted.items():
        if user_id != principal.user_id or own is None:
            await _give(session, principal, organisation, project, user_id, str(given), "team", None)
        await _audit_member(session, principal, project, "member.add", user_id, str(given))
    await session.flush()


async def _team_of_given_project(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    team: Sequence[tuple[str, str]] | None,
) -> None:
    """An existing project keeps its members; `team`, when given, adds to them or changes their role."""
    held = {
        m.user_id: m
        for m in (
            await session.execute(select(Membership).where(Membership.project_id == project.id))
        ).scalars()
    }
    lowered: list[str] = []
    for user_id, role in team or ():
        membership = held.get(user_id)
        if membership is None:
            held[user_id] = await _give(
                session, principal, organisation, project, user_id, str(role), "team", None
            )
        elif membership.role != str(role):
            await _give(session, principal, organisation, project, user_id, str(role), "changed", membership)
            lowered.append(user_id)
        await _audit_member(session, principal, project, "member.add", user_id, str(role))
    if not any(m.role == Role.PROJECT_OWNER for m in held.values()):
        raise unprocessable(
            "the project has no `project_owner`: name one in `team`", extra={"code": "team_without_owner"}
        )
    await session.flush()
    for user_id in lowered:
        await after_role_changed(session, principal, organisation, user_id, project_id=project.id)


async def _invite(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    installation: AppInstallation,
    files: AppFiles,
    invitees: Sequence[tuple[str, str | None, str, bool]],
    settings: Settings,
) -> tuple[list[Invited], mail.Sender | None]:
    if not invitees:
        return [], None
    name = await mail_name(session, installation, files)
    send = await mail.sender(session, organisation) if any(p[3] for p in invitees) else None
    invited: list[Invited] = []
    async with in_platform_scope(session):
        for address, display_name, role, send_mail in invitees:
            row, token = await people.invite(
                session,
                installation,
                address=address,
                display_name=display_name,
                role=role,
                by=principal,
                org=organisation.slug,
            )
            # After `#`: the token reaches no server's log and no `Referer`.
            link = f"{await app_url(organisation.slug, installation.slug, 'join', settings)}#{token}"
            message = None
            if send_mail and send is not None:
                await people.check_mail_limit(session, installation)
                message = mail.invitation(
                    language=installation.language, partner=organisation.name, app=name, link=link
                )
            await _record(
                session,
                principal,
                "app.invitation.create",
                installation,
                email=address,
                role=role,
                mail=message is not None,
            )
            invited.append(Invited(row, link, message))
    return invited, send


async def mail_name(session: AsyncSession, installation: AppInstallation, files: AppFiles) -> str:
    display = str(files.document["metadata"]["display"])
    return str((files.texts.get(installation.language) or {}).get(display, display))


async def _record(
    session: AsyncSession,
    principal: Principal,
    action: str,
    installation: AppInstallation,
    **payload: Any,
) -> None:
    await audit.record(
        session,
        principal,
        action,
        org_id=installation.org_id,
        target_type="app_installation",
        target_id=installation.id,
        **payload,
    )


async def refresh(session: AsyncSession, installation: AppInstallation) -> None:
    """What is missing now, stored for the list. `suspended_at` is not this function's."""
    found = await readiness.missing(session, installation)
    stored = [item.as_dict() for item in found]
    status = "ready" if readiness.ready(found) else "incomplete"
    if stored != installation.missing or status != installation.status:
        installation.missing, installation.status = stored, status
        await session.flush()


# ───────────────────────────── after the commit ─────────────────────────────


async def provision(principal: Principal, org: str, project_id: str) -> None:
    """Start the provisioning of a project `install` made, as `provisionProject` does: a project's schedules
    run once it is active, and nobody of the organisation may hold a role to ask for it. Never raises: the
    customer is made, and the project's page can provision it again."""
    from ...temporal import get_temporal, provisioning_id
    from ..events import persist_event

    try:
        async with session_scope(orgs=[org]) as session:
            project = await session.get(Project, project_id)
            if project is None or project.status != "draft":
                return
            workflow_id = provisioning_id(org, project.slug)
            payload = {
                "project_id": project.id,
                "project_slug": project.slug,
                "org": org,
                "template_ref": project.template_ref,
                "inputs": dict((project.provision_state or {}).get("inputs") or {}),
                "dry_run": False,
                "resume": False,
            }
            org_id = project.org_id
            project.status = "provisioning"
            project.provision_state = {
                **(project.provision_state or {}),
                "status": "running",
                "workflow_id": workflow_id,
                "started_at": utcnow().isoformat(),
            }
            await persist_event(
                session,
                EventType.PROVISIONING_STEP,
                project_id=project.id,
                project_slug=project.slug,
                subject=project.slug,
                step="start",
                status="running",
            )
            await audit.record(
                session,
                principal,
                "project.provision",
                org_id=org_id,
                target_type="project",
                target_id=project_id,
            )
        # Committed BEFORE the workflow starts (S62-13): it may end before this request does.
        try:
            with organisation_scope(org_id):
                await get_temporal().start_provisioning(workflow_id, payload)
        except Exception:
            async with session_scope(orgs=[org]) as session:
                again = await session.get(Project, project_id)
                if again is not None:
                    again.status = "draft"
                    again.provision_state = {**(again.provision_state or {}), "status": "pending"}
            raise
    except Exception as error:
        log.warning("apps.provisioning_not_started", org=org, error=type(error).__name__)


# ───────────────────────────── reading ─────────────────────────────


async def _person_of(session: AsyncSession, installation: AppInstallation) -> str | None:
    """The person of a personal installation; None for a customer's."""
    async with confidential.unfiltered(session):
        return (
            await session.execute(select(Project.app_person_id).where(Project.id == installation.project_id))
        ).scalar_one_or_none()


async def _erase(session: AsyncSession, principal: Principal, installation: AppInstallation) -> None:
    """A personal app is removed with its project (ADR 0401): its person alone could read what stayed, and
    nobody could erase it."""
    from ..project_erasure import erase_project  # it reads this module

    project = (
        await session.execute(select(Project).where(Project.id == installation.project_id))
    ).scalar_one()
    await _record(
        session,
        principal,
        "app.remove",
        installation,
        app=f"{installation.plugin}/{installation.app_name}",
        customer_slug=installation.slug,
        project_id=installation.project_id,
    )
    project.status = "archived"
    await session.flush()
    await erase_project(session, principal, project, confirm=project.slug)


async def one(session: AsyncSession, org_id: str, app: str, *, held: bool = False) -> AppInstallation:
    query = select(AppInstallation).where(AppInstallation.org_id == org_id, AppInstallation.slug == app)
    if held:
        # Not the strongest lock: whoever joins writes a row that refers to this one.
        query = query.with_for_update(key_share=True)
    async with confidential.unfiltered(session):
        found = (await session.execute(query)).scalar_one_or_none()
    if found is None:
        raise not_found("App", app)
    return found


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


async def _grouped(session: AsyncSession, query: Any) -> dict[str, Any]:
    return dict((await session.execute(query)).tuples().all())


async def describe(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    rows: Sequence[AppInstallation],
    settings: Settings,
) -> list[dict[str, Any]]:
    """`AppInstallation` for each row, with a fixed number of queries. Counts and configuration only."""
    if not rows:
        return []
    ids = [row.id for row in rows]
    project_ids = [row.project_id for row in rows]
    async with confidential.unfiltered(session):
        projects = {
            found.id: found
            for found in (
                await session.execute(
                    select(
                        Project.id,
                        Project.slug,
                        Project.name,
                        Project.confidential,
                        Project.app_person_id,
                    ).where(Project.id.in_(project_ids))
                )
            ).all()
        }
        held = await _grouped(
            session,
            select(Action.project_id, func.count(Action.id))
            .where(Action.project_id.in_(project_ids), Action.status == "pending_approval")
            .group_by(Action.project_id),
        )
        waiting = await _grouped(
            session,
            select(HumanRequest.project_id, func.min(HumanRequest.requested_at))
            .join(WorkItem, WorkItem.id == HumanRequest.work_item_id)
            .where(
                HumanRequest.project_id.in_(project_ids),
                HumanRequest.decided_at.is_(None),
                WorkItem.closed_at.is_(None),
            )
            .group_by(HumanRequest.project_id),
        )
        mine = set(
            (
                await session.execute(
                    select(Membership.project_id).where(
                        Membership.user_id == principal.user_id, Membership.project_id.in_(project_ids)
                    )
                )
            ).scalars()
        )
        plugins = await _grouped(
            session,
            select(OrgPlugin.name, OrgPlugin.version).where(OrgPlugin.org_id == organisation.id),
        )
        digests = await _grouped(
            session,
            select(OrgPlugin.name, OrgPlugin.digest).where(OrgPlugin.org_id == organisation.id),
        )
        async with in_platform_scope(session):
            granted = await _grouped(
                session,
                select(AppGrant.installation_id, func.count(AppGrant.id))
                .where(AppGrant.installation_id.in_(ids), AppGrant.ended_at.is_(None))
                .group_by(AppGrant.installation_id),
            )
            seen = await _grouped(
                session,
                select(UserSession.app_installation_id, func.max(UserSession.last_seen_at))
                .where(UserSession.app_installation_id.in_(ids), UserSession.kind == APP_KIND)
                .group_by(UserSession.app_installation_id),
            )
            owners: dict[str, list[str]] = {}
            named = await session.execute(
                select(Membership.project_id, User.display_name, User.email)
                .join(User, User.id == Membership.user_id)
                .where(Membership.project_id.in_(project_ids), Membership.role == str(Role.PROJECT_OWNER))
                .order_by(User.email)
            )
            for project_id, display_name, email in named.tuples():
                owners.setdefault(str(project_id), []).append(display_name or email)
    now = utcnow()
    used = await usage.of_installations(session, organisation, rows, [month_of(now)], now=now)
    described: list[dict[str, Any]] = []
    for row in rows:
        project = projects[row.project_id]
        files = await app_at(session, row.org_id, row.plugin_digest, row.app_name)
        document: Mapping[str, Any] = files.document if files is not None else {}
        secret = _secret_settings(document.get("settings") or {})
        newer = digests.get(row.plugin) not in (None, row.plugin_digest)
        described.append(
            {
                "slug": row.slug,
                "plugin": row.plugin,
                "app": row.app_name,
                "version": row.plugin_version,
                "available_version": plugins.get(row.plugin) if newer else None,
                "customer": row.customer,
                "reference": row.reference,
                "status": "suspended" if row.suspended_at is not None else row.status,
                "may_open": row.project_id in mine
                if project.confidential
                else principal.role_for(organisation.slug, project.slug) is not None,
                "project": {"id": project.id, "slug": project.slug, "name": project.name},
                "owners": owners.get(row.project_id, []),
                "address": (await app_url(organisation.slug, row.slug, settings=settings)).rstrip("/"),
                "look": row.look or {},
                "language": row.language,
                "time_zone": row.time_zone,
                "currency": (document.get("metadata") or {}).get("currency") or "EUR",
                "personal": project.app_person_id is not None,
                # A person's own app (ADR 0401): what they filled in is theirs alone.
                "settings": {k: v for k, v in row.settings.items() if k not in secret}
                if project.app_person_id in (None, principal.user_id)
                else {},
                "missing": row.missing,
                "people": granted.get(row.id, 0),
                "held": held.get(row.project_id, 0),
                "waiting_since": _aware(waiting.get(row.project_id)),
                "last_seen_at": _aware(seen.get(row.id)),
                "created_at": _aware(row.created_at),
                "usage": next(iter(used[row.id]), None),
            }
        )
    return described


async def version_counts(session: AsyncSession, org_id: str) -> list[dict[str, Any]]:
    """Over all the organisation's customers."""
    async with confidential.unfiltered(session):
        rows = await session.execute(
            select(
                AppInstallation.plugin,
                AppInstallation.app_name,
                AppInstallation.plugin_version,
                func.count(AppInstallation.id),
            )
            .where(AppInstallation.org_id == org_id)
            .group_by(AppInstallation.plugin, AppInstallation.app_name, AppInstallation.plugin_version)
            .order_by(AppInstallation.plugin, AppInstallation.app_name, AppInstallation.plugin_version)
        )
        return [
            {"app": f"{plugin}/{app}", "version": version, "installations": count}
            for plugin, app, version, count in rows.tuples()
        ]


# ───────────────────────────── changing and removing ─────────────────────────────


async def change(
    session: AsyncSession, principal: Principal, installation: AppInstallation, changes: Mapping[str, Any]
) -> None:
    """`AppInstallationUpdate`: the fields sent, each checked before anything is written."""
    async with confidential.unfiltered(session):
        project = (
            await session.execute(select(Project).where(Project.id == installation.project_id))
        ).scalar_one()
        if set(changes) - {"status"}:
            # A person's own app: somebody else suspends it or removes it, and changes nothing of it.
            await refuse_unless_the_person(session, principal, installation, "its settings")
        if changes.get("settings") is not None:
            files = await app_at(
                session, installation.org_id, installation.plugin_digest, installation.app_name
            )
            if files is None:
                raise conflict(
                    "this version of the app cannot be read", extra={"code": "plugin_version_gone"}
                )
            schema = files.document.get("settings") or {}
            # A secret setting is never read back, so a form cannot send it again: absent, it is kept.
            kept = {k: v for k, v in installation.settings.items() if k in _secret_settings(schema)}
            values = checked_settings(files.document, {**kept, **changes["settings"]})
            installation.settings = values
            project.provision_state = {**(project.provision_state or {}), "inputs": values}
        if changes.get("look") is not None:
            installation.look = checked_look(changes["look"]) or None
        if changes.get("time_zone") is not None:
            zone = checked_time_zone(changes["time_zone"])
            _set_time_zone(project, zone, former=installation.time_zone)
            installation.time_zone = zone
        if changes.get("customer") is not None:
            if project.name == installation.customer:
                project.name = changes["customer"]
            installation.customer = changes["customer"]
        if "reference" in changes:
            installation.reference = changes["reference"]
        if changes.get("language") is not None:
            installation.language = changes["language"]
        if changes.get("status") == "suspended":
            installation.suspended_at = installation.suspended_at or utcnow()
        elif changes.get("status") == "ready":
            installation.suspended_at = None
        await session.flush()
        await refresh(session, installation)
    # The names of the fields, never their values: the journal is read by more people than the settings.
    await _record(
        session,
        principal,
        "app.update",
        installation,
        fields=sorted(changes),
        **({"status": changes["status"]} if changes.get("status") else {}),
    )


async def refuse_unless_the_person(
    session: AsyncSession, principal: Principal, installation: AppInstallation, what: str
) -> None:
    """403 `personal_app` for anybody but the person of a personal installation (ADR 0401)."""
    person = await _person_of(session, installation)
    if person is not None and person != principal.user_id:
        raise ApiError(
            403,
            "Forbidden",
            f"this is one person's own app: {what} are theirs alone",
            extra={"code": "personal_app"},
        )


async def stored_files(session: AsyncSession, installation_id: str) -> list[str]:
    """The keys of the bytes the object store holds for an installation: uploads and exports. The rows go
    with the installation (cascade); the bytes are deleted by whoever removes it. The rows are locked: a
    worker that finishes an export meanwhile waits, finds it gone and removes what it wrote."""
    uploads = (
        select(AppUpload.storage_key).where(AppUpload.installation_id == installation_id).with_for_update()
    )
    archives = (
        select(AppExport.storage_key)
        .where(AppExport.installation_id == installation_id, AppExport.storage_key.is_not(None))
        .with_for_update()
    )
    return [str(key) for query in (uploads, archives) for key in (await session.execute(query)).scalars()]


async def _delete_files(keys: Sequence[str]) -> None:
    """All of them, or the removal is refused and nothing of the database goes: asked again, it takes up
    where it stopped (deleting what is gone is not an error)."""
    kept = 0
    for key in keys:
        try:
            await object_store().delete(key)
        except ObjectStoreError as failed:
            kept += 1
            log.warning("apps.remove.file_kept", key=key, error=str(failed)[:200])
    if kept:
        raise upstream(
            "object-store",
            f"{kept} of this customer's stored files could not be deleted; the customer is not removed",
        )


async def remove(session: AsyncSession, principal: Principal, org_id: str, app: str) -> None:
    """The installation and everything of its people; the project stays, with its work and the pins it held
    before this customer."""
    async with confidential.unfiltered(session), in_platform_scope(session):
        installation = await one(session, org_id, app)
        if await _person_of(session, installation) is not None:
            await _erase(session, principal, installation)
            return
        # In the order `people.join` takes its locks (the invitation, then the installation).
        await session.execute(
            update(AppInvitation)
            .where(AppInvitation.installation_id == installation.id, AppInvitation.revoked_at.is_(None))
            .values(revoked_at=utcnow())
            .execution_options(synchronize_session=False)
        )
        await session.execute(
            select(AppInstallation.id).where(AppInstallation.id == installation.id).with_for_update()
        )
        moving = await session.execute(
            select(AppRollout.id)
            .join(AppRolloutStep, AppRolloutStep.rollout_id == AppRollout.id)
            .where(AppRolloutStep.installation_id == installation.id, AppRollout.status.in_(_LIVE_ROLLOUT))
            .limit(1)
        )
        if moving.first() is not None:
            raise conflict(
                "a version change includes this customer: wait for its end, or stop it",
                extra={"code": "rollout_running"},
            )
        journal = await session.execute(
            select(AuditLog.payload).where(
                AuditLog.org_id == org_id,
                AuditLog.action == "app.install",
                AuditLog.target_id == installation.id,
            )
        )
        held = {slug for payload in journal.scalars() for slug in (payload or {}).get("held_pins", [])}
        for slug, version in installation.pins.items():
            if slug in held:
                continue
            agent_id = select(Agent.id).where(Agent.org_id == org_id, Agent.slug == slug).scalar_subquery()
            await session.execute(
                delete(ProjectAgent).where(
                    ProjectAgent.project_id == installation.project_id,
                    ProjectAgent.agent_id == agent_id,
                    ProjectAgent.version == version,
                )
            )
        sessions = select(UserSession.id).where(UserSession.app_installation_id == installation.id)
        for theirs in (
            delete(PushSubscription).where(PushSubscription.session_id.in_(sessions)),
            delete(PushSubscription).where(PushSubscription.installation_id == installation.id),
            delete(AppDevice).where(AppDevice.installation_id == installation.id),
            delete(AppSignInCode).where(AppSignInCode.installation_id == installation.id),
            delete(UserSession).where(UserSession.app_installation_id == installation.id),
            delete(AppInvitation).where(AppInvitation.installation_id == installation.id),
            delete(AppGrant).where(AppGrant.installation_id == installation.id),
        ):
            await session.execute(theirs.execution_options(synchronize_session=False))
        await _record(
            session,
            principal,
            "app.remove",
            installation,
            app=f"{installation.plugin}/{installation.app_name}",
            customer_slug=installation.slug,
            project_id=installation.project_id,
        )
        keys = await stored_files(session, installation.id)
        # The customer's own knowledge goes with it (ADR 0393); the project stays.
        project = (
            await session.execute(select(Project).where(Project.id == installation.project_id))
        ).scalar_one()
        await drop_project_bases(session, project)
        await session.delete(installation)
        await session.flush()
        # After the rows, which stay locked until the commit, and before it.
        await _delete_files(keys)


def request_digest(body: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
