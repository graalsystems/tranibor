# SPDX-License-Identifier: Apache-2.0
"""What a customer's installation lacks before it is `ready` (S112-24, ADR 0393), by code.

Everything read here is configuration: the settings, the connectors and their policies, the names of the
workflows, who is invited. Never a work item, a message or a secret. It is read for an administrator who may
hold no role on the customer's project, hence `confidential.unfiltered`; what it returns names settings,
connectors, operations, workflows and roles, and nothing else.

`says` is an English sentence; the console has its own words by `code`."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import utcnow
from tranibor_core.dsl.groups import group_for

from ...db.models import (
    AppGrant,
    AppInstallation,
    AppInvitation,
    Organization,
    OrgConnector,
    Project,
    WorkflowDef,
)
from ...db.session import in_platform_scope
from .. import confidential
from ..action_identity import person_only
from ..catalogue_rights import connector_enabled_for, connector_named
from ..connected_accounts import CONNECTED, account_state, connect_url
from ..connectors import policy_for_project
from ..human_groups import groups_known_in
from ..identity_exchange import USER_CONSENT, supports_identity
from ..plugin_files import app_at
from . import mail, speech

#: What does not keep an installation from being `ready`: the app works, one thing of it does not.
NOT_BLOCKING: Final = frozenset({"transcription", "mail_sender"})
#: What the name of a reserved instance may be (`PluginServerInstanceCreate`).
_INSTANCE: Final = re.compile(r"[a-z][a-z0-9-]{1,47}")


@dataclass(frozen=True, slots=True)
class Missing:
    code: str
    says: str
    name: str | None = None
    operation: str | None = None
    server: str | None = None
    profile: str | None = None
    #: For `account_not_connected`: the console's page that connects the person's account (ADR 0401).
    connect_url: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


def instance_name(installation_slug: str, need: str) -> str:
    """`<app-slug>-<need>`: the customer's own instance of a need. A name no instance may take (too long, or
    starting with a digit) is shortened in a way that stays the same and stays this customer's."""
    name = f"{installation_slug}-{need}"
    if not name[0].isalpha():
        name = f"c-{name}"
    if _INSTANCE.fullmatch(name):
        return name
    return f"{name[:39].rstrip('-')}-{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def ready(missing: list[Missing]) -> bool:
    return all(item.code in NOT_BLOCKING for item in missing)


async def missing(session: AsyncSession, installation: AppInstallation) -> list[Missing]:
    """What `installation` lacks now, in the order a partner would do it."""
    async with confidential.unfiltered(session):
        project = (
            await session.execute(select(Project).where(Project.id == installation.project_id))
        ).scalar_one()
        organisation = await session.get(Organization, installation.org_id)
        assert organisation is not None
        files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
        document: Mapping[str, Any] = files.document if files is not None else {}
        needs = document.get("needs") or {}
        found = _settings(document, installation.settings)
        for need in needs.get("connectors") or []:
            if need.get("as") == "person":
                found += await _own_account(session, organisation, project, installation, need)
            else:
                found += await _connector(session, project, installation, need)
        found += await _workflows(session, project, document)
        found += await _people(session, project, installation, document)
        if "transcription" in (needs.get("features") or []) and not await speech.transcription_on(
            session, organisation, project
        ):
            found.append(Missing("transcription", "no model is chosen to turn a dictated note into text"))
        # The person of a personal app signs in as a member: no code is mailed to them.
        if project.app_person_id is None and await mail.sender(session, organisation) is None:
            found.append(Missing("mail_sender", "no connector of the organisation can mail a sign-in code"))
    return found


def _settings(document: Mapping[str, Any], settings: Mapping[str, Any]) -> list[Missing]:
    schema = document.get("settings") or {}
    return [
        Missing("setting", f"the setting `{name}` is empty", name=str(name))
        for name in schema.get("required") or []
        if (value := settings.get(name)) is None or (isinstance(value, str) and not value.strip())
    ]


async def _connector(
    session: AsyncSession, project: Project, installation: AppInstallation, need: Mapping[str, Any]
) -> list[Missing]:
    """The instance the project's workflows reach under the need's name, and the policy of what a person's
    gesture releases on it."""
    name = str(need["name"])
    own = instance_name(installation.slug, name)
    make = {"server": need.get("server"), "profile": need.get("profile")}
    reached = await connector_named(session, project, name)
    found: list[Missing] = []
    if reached is None or reached.exclusive_project_id != project.id:
        shared = (
            await session.execute(
                select(OrgConnector).where(OrgConnector.org_id == project.org_id, OrgConnector.name == own)
            )
        ).scalar_one_or_none()
        if shared is None and reached is not None and await connector_enabled_for(session, reached, project):
            shared = reached
        if shared is not None and shared.exclusive_project_id is None:
            found.append(
                Missing(
                    "connector_shared",
                    f"`{shared.name}` is not reserved to this customer: create `{own}` for it",
                    name=shared.name,
                )
            )
        if (not found or found[0].name != own) and not need.get("optional"):
            found.append(Missing("connector", f"create the connector `{own}`", name=own, **make))
        return found
    if reached.status != "ok":
        return [Missing("connector", f"`{reached.name}` is not connected", name=reached.name, **make)]
    for operation in need.get("operations") or []:
        policy = await policy_for_project(session, project, name, str(operation), by_transition=True)
        said = {"name": reached.name, "operation": str(operation)}
        if policy == "approval":
            found.append(
                Missing(
                    "operation_waits",
                    f"`{operation}` of `{reached.name}` waits for an approval after the person decided",
                    **said,
                )
            )
        elif policy == "allowed":
            found.append(
                Missing("sends_alone", f"`{operation}` of `{reached.name}` runs with nobody deciding", **said)
            )
        elif policy == "forbidden":
            found.append(
                Missing(
                    "connector",
                    f"`{operation}` of `{reached.name}` is closed to this customer",
                    name=reached.name,
                    **make,
                )
            )
    return found


async def _own_account(
    session: AsyncSession,
    organisation: Organization,
    project: Project,
    installation: AppInstallation,
    need: Mapping[str, Any],
) -> list[Missing]:
    """A need `as: person` (ADR 0401): the organisation's connector of that name, one that answers a person
    only, the person's account at it, and reads that do not wait."""
    name = str(need["name"])
    make = {"server": need.get("server"), "profile": need.get("profile")}
    reached = await connector_named(session, project, name)
    if reached is None or not await connector_enabled_for(session, reached, project):
        if need.get("optional"):
            return []
        return [Missing("connector", f"the organisation has no connector `{name}`", name=name, **make)]
    said = {"name": reached.name, **make}
    if reached.status != "ok":
        return [Missing("connector", f"`{reached.name}` is not connected", **said)]
    if not person_only(reached):
        return [Missing("connector", f"`{reached.name}` does not answer a person only", **said)]
    found: list[Missing] = []
    person = project.app_person_id
    if (
        person is not None
        and supports_identity(reached, USER_CONSENT)
        and await account_state(session, project.org_id, person, reached) != CONNECTED
    ):
        url = connect_url(organisation.slug, reached.name, back=f"/a/{organisation.slug}/{installation.slug}")
        found.append(
            Missing(
                "account_not_connected",
                f"your account at `{reached.name}` is not connected",
                name=reached.name,
                connect_url=url,
            )
        )
    reads, writes = list(need.get("reads") or []), list(need.get("operations") or [])
    for operation in [*reads, *writes]:
        policy = await policy_for_project(session, project, name, str(operation), by_transition=True)
        about = {"name": reached.name, "operation": str(operation)}
        if policy == "forbidden":
            said_so = f"`{operation}` of `{reached.name}` is closed to this project"
            found.append(Missing("connector", said_so, **about))
        elif operation in reads and policy != "allowed":
            said_so = f"the read `{operation}` of `{reached.name}` waits for an approval"
            found.append(Missing("operation_waits", said_so, **about))
    return found


def _named_workflows(document: Mapping[str, Any]) -> list[str]:
    """The workflows the app's screens and phone name, each once."""
    named: list[Any] = []
    for screen in document.get("screens") or []:
        for block in screen.get("blocks") or []:
            named += [(block.get(key) or {}).get("workflow") for key in ("source", "start")]
    phone = document.get("phone") or {}
    named += [(phone.get(key) or {}).get("workflow") for key in ("messages", "missed_calls")]
    return list(dict.fromkeys(str(name) for name in named if name))


async def _workflows(session: AsyncSession, project: Project, document: Mapping[str, Any]) -> list[Missing]:
    active = set(
        (
            await session.execute(
                select(WorkflowDef.name).where(
                    WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True)
                )
            )
        ).scalars()
    )
    return [
        Missing("workflow", f"the workflow `{name}` is absent or turned off", name=name)
        for name in _named_workflows(document)
        if name not in active
    ]


async def _holders(session: AsyncSession, installation_id: str) -> tuple[set[str], set[str]]:
    """The roles somebody holds, and the roles somebody is invited to."""
    async with in_platform_scope(session):
        held = set(
            (
                await session.execute(
                    select(AppGrant.role).where(
                        AppGrant.installation_id == installation_id, AppGrant.ended_at.is_(None)
                    )
                )
            ).scalars()
        )
        invited = set(
            (
                await session.execute(
                    select(AppInvitation.role).where(
                        AppInvitation.installation_id == installation_id,
                        AppInvitation.accepted_at.is_(None),
                        AppInvitation.revoked_at.is_(None),
                        AppInvitation.expires_at > utcnow(),
                    )
                )
            ).scalars()
        )
    return held, invited


async def _people(
    session: AsyncSession, project: Project, installation: AppInstallation, document: Mapping[str, Any]
) -> list[Missing]:
    """A role that answers a step, with nobody in it and no member in its groups; nobody at all."""
    held, invited = await _holders(session, installation.id)
    known = await groups_known_in(session, project.org_id)
    found = [
        Missing("group", f"nobody answers for the role `{role}`", name=str(role))
        for role, declared in (document.get("roles") or {}).items()
        if (groups := {group_for(str(g), project.slug) for g in (declared or {}).get("answers_for") or []})
        and role not in held | invited
        and not groups & known
    ]
    if not held and not invited:
        found.append(Missing("person", "nobody is invited or present"))
    return found


async def answered_groups(session: AsyncSession, project: Project) -> set[str]:
    """The groups of human actors that a person of the app installed on `project` answers for: an app's role
    counts as a member of its groups (the project's readiness, `services.readiness`)."""
    installation = (
        await session.execute(select(AppInstallation).where(AppInstallation.project_id == project.id))
    ).scalar_one_or_none()
    if installation is None:
        return set()
    files = await app_at(session, installation.org_id, installation.plugin_digest, installation.app_name)
    if files is None:
        return set()
    held, _ = await _holders(session, installation.id)
    roles = files.document.get("roles") or {}
    return {
        group_for(str(group), project.slug)
        for role in held
        for group in (roles.get(role) or {}).get("answers_for") or []
    }
