# SPDX-License-Identifier: Apache-2.0
"""Catalogue rights: who sees, installs, configures and enables an MCP server or a connector (ADR 0074).

One function decides, the routers ask it, the DTOs carry its answers as `can` and `cannot_reason`:
the console never guesses a right from a role (same pattern as ADR 0061, `agent_governance`).

| Gesture                                   | Organisation admin | Project owner of P | Member (any role) |
| :---------------------------------------- | :----------------- | :----------------- | :---------------- |
| SEE the catalogue and its instances       | yes                | yes                | yes               |
| INSTALL an organisation-scope entry       | yes                | no                 | no                |
| CONFIGURE a project-scope type in P       | yes                | yes, in P          | no                |
| SET_AVAILABILITY of an org connector      | yes                | no                 | no                |
| ENABLE / disable an org connector for P   | yes, any project   | yes, in P          | no                |

"Member" is any role in the organisation or in one of its projects. USE is not a catalogue gesture:
a run of P calls an operation only when the connector is enabled for P (`connector_enabled_for`; for a
member's space, when the connector is available in spaces, ADR 0348 §6),
the effective policy is not forbidden, the groups match and the agent version selects it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import OrgConnector, OrgConnectorProject, Project
from ..errors import ApiError
from ..rbac import Permission, Principal
from .agent_governance import is_member
from .spaces import is_space

ALL_PROJECTS = "all_projects"
SELECTED_PROJECTS = "selected_projects"


class CatalogueAction(StrEnum):
    SEE = "see"
    INSTALL = "install"
    CONFIGURE = "configure"
    SET_AVAILABILITY = "set_availability"
    ENABLE = "enable"


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    reason: str | None = None


_ALLOWED = Decision(True)


def decide(
    principal: Principal, org: str, action: CatalogueAction, *, project_slug: str | None = None
) -> Decision:
    """The answer to "may this person do this here", with the sentence that says why not."""
    if action is CatalogueAction.SEE:
        if is_member(principal, org):
            return _ALLOWED
        return Decision(False, f"the catalogue is visible to the members of {org}")
    if action in (CatalogueAction.INSTALL, CatalogueAction.SET_AVAILABILITY):
        if principal.can(Permission.TOOLS_GRANT, org):
            return _ALLOWED
        what = "installed" if action is CatalogueAction.INSTALL else "made available to projects"
        return Decision(False, f"connectors of {org} are {what} by its administrator")
    # CONFIGURE and ENABLE: the project's own lock.
    if project_slug is None:
        return Decision(False, "name the project")
    if principal.can(Permission.CONNECTOR_WRITE, org, project_slug):
        return _ALLOWED
    verb = "configures connectors" if action is CatalogueAction.CONFIGURE else "turns connectors on"
    return Decision(False, f"only the owner of {project_slug} or an administrator {verb} for it")


def projects_where(
    principal: Principal, org: str, action: CatalogueAction, visible_projects: list[str]
) -> list[str]:
    """The projects, among those the caller sees, where `decide` lets `action` through."""
    return [p for p in visible_projects if decide(principal, org, action, project_slug=p).allowed]


async def visible_projects(session: AsyncSession, principal: Principal, org_id: str, org: str) -> list[str]:
    """Slugs of the organisation's projects the caller may read (an organisation role: all)."""
    slugs = (await session.execute(select(Project.slug).where(Project.org_id == org_id))).scalars()
    return sorted(s for s in slugs if principal.can(Permission.PROJECT_READ, org, s))


# ── A connector reserved to one project (ADR 0393) ──────────────────────────────────────────────────────


def serves(connector: OrgConnector, project: Project) -> bool:
    """False when the instance is reserved to another project, or when the project is a person's own app
    (ADR 0401) and they did not agree to this connector. Asked FIRST, before availability, a binding's lift
    or the read Ask makes: none of them opens such a connector."""
    if project.app_person_id is not None and agreed_of(project, connector) is None:
        return False
    return connector.exclusive_project_id is None or connector.exclusive_project_id == project.id


def agreed_of(project: Project, connector: OrgConnector) -> Mapping[str, Any] | None:
    """What the person of a personal app agreed the app may do with `connector`: `reads`, `operations`,
    `unshown`, `as`. None: they agreed to nothing of it, which is every connector of a project that holds no
    agreement."""
    return (project.app_agreed or {}).get(name_in(connector, project))


def refused_in(project: Project, connector: OrgConnector, operation: str) -> bool:
    """A project that is a person's own app calls the operations they agreed to and no other (ADR 0401)."""
    if project.app_person_id is None:
        return False
    agreed = agreed_of(project, connector)
    return agreed is None or operation not in (*agreed.get("reads", ()), *agreed.get("operations", ()))


def waits_for_the_person(project: Project, connector: OrgConnector, operation: str) -> bool:
    """A write of a person's own app: it waits for their press or their approval, whatever allows it."""
    agreed = agreed_of(project, connector) if project.app_person_id is not None else None
    return agreed is not None and operation in agreed.get("operations", ())


def personal_floor(project: Project, connector: OrgConnector, operation: str, policy: str) -> str:
    """`policy`, as a person's own app holds it: forbidden beyond what they agreed to, and a write no press
    released is never played on `allowed` alone (ADR 0401). Every other project: `policy`."""
    if refused_in(project, connector, operation):
        return "forbidden"
    if policy == "allowed" and waits_for_the_person(project, connector, operation):
        return "approval"
    return policy


def name_in(connector: OrgConnector, project: Project) -> str:
    """The name `project` calls the instance by: `serves_as` when it is reserved to it, else its own."""
    if connector.exclusive_project_id == project.id and connector.serves_as:
        return connector.serves_as
    return connector.name


def not_reserved() -> Any:
    """The query clause of the instances anybody of the organisation may name: what is asked for the
    organisation or a person (Ask, an assistant, a member's secret or account, a knowledge source)."""
    return OrgConnector.exclusive_project_id.is_(None)


async def connectors_named(
    session: AsyncSession, project: Project, names: Iterable[str]
) -> Mapping[str, OrgConnector]:
    """For each of `names` that means an instance in `project`: the instance reserved to it whose `serves_as`
    is the name; else the one reserved to it whose own name is; else the organisation's instance of that
    name, when it is not reserved. A name that means nothing here is left out."""
    wanted = list(names)
    if not wanted:
        return {}
    rows = list(
        (
            await session.execute(
                select(OrgConnector).where(
                    OrgConnector.org_id == project.org_id,
                    or_(
                        OrgConnector.name.in_(wanted),
                        and_(
                            OrgConnector.exclusive_project_id == project.id,
                            OrgConnector.serves_as.in_(wanted),
                        ),
                    ),
                )
            )
        ).scalars()
    )
    reserved = [c for c in rows if c.exclusive_project_id == project.id]
    by_alias = {c.serves_as: c for c in reserved if c.serves_as}
    own = {c.name: c for c in rows if serves(c, project)}
    found: dict[str, OrgConnector] = {}
    for name in wanted:
        instance = by_alias.get(name) or own.get(name)
        if instance is not None:
            found[name] = instance
    return found


async def connector_named(session: AsyncSession, project: Project, name: str) -> OrgConnector | None:
    """The instance `name` means in `project` (`connectors_named`): the one lookup of a connector by name for
    a project."""
    return (await connectors_named(session, project, [name])).get(name)


#: The key of a stored `connector.call` effect (and of its `compensate`) that names, by id, the instance the
#: action was proposed for: the tool's, else what the project called by the written name. The platform alone
#: writes it (`actions.propose`). An action stored before the key was written has none: `chosen_instance` says
#: what it means.
INSTANCE_KEY = "instance"
#: What a tool's effect stored without the key means: the instance of the OWN name it wrote, no `serves_as`.
BY_OWN_NAME = "own-name"


def chosen_instance(
    spec: Mapping[str, Any], origin: str, proposed_by: Mapping[str, Any] | None
) -> str | None:
    """Which instance a stored effect of an action was built for: its id; `BY_OWN_NAME` for a tool's action
    proposed before the key was written (the API's own proposals have the origin of a tool too, and are
    written by name); None for one written by name."""
    if spec.get(INSTANCE_KEY):
        return str(spec[INSTANCE_KEY])
    if origin == "tool" and (proposed_by or {}).get("via") != "api":
        return BY_OWN_NAME
    return None


async def instance_meant(
    session: AsyncSession, project: Project, name: str, chosen: str | None = None
) -> OrgConnector | None:
    """The instance a call of `name` reaches in `project`. `chosen` (`chosen_instance`): that instance and no
    other, while it still serves the project and `name` is still its own or the one the project calls it by;
    else what the project calls `name`."""
    if chosen is None:
        return await connector_named(session, project, name)
    query = select(OrgConnector).where(OrgConnector.org_id == project.org_id)
    if chosen == BY_OWN_NAME:
        query = query.where(OrgConnector.name == name)
    else:
        query = query.where(OrgConnector.id == chosen)
    found = (await session.execute(query)).scalar_one_or_none()
    if found is None or not serves(found, project):
        return None
    return found if name in (found.name, name_in(found, project)) else None


def gone(name: str) -> str:
    """The refusal of a call whose instance, the one it was proposed for, is not there for the project."""
    return (
        f"no connector `{name}` for this project any more: the instance this action was proposed for is gone "
        "or no longer serves it; propose it again"
    )


def exclusive_refusal(name: str) -> ApiError:
    return ApiError(
        409,
        "State conflict",
        f"`{name}` is reserved to one project: it is not turned on, bound or offered anywhere else",
        extra={"code": "connector_exclusive"},
    )


CONNECTORS_ENABLING_SETTING = "connectors_enabling"
OWNERS = "owners"
ADMINISTRATORS = "administrators"


def connectors_enabling_of(settings: Mapping[str, Any] | None) -> str:
    """Who turns an organisation connector on for a project: `owners` (the default) or `administrators`."""
    value = (settings or {}).get(CONNECTORS_ENABLING_SETTING)
    return ADMINISTRATORS if value == ADMINISTRATORS else OWNERS


async def hidden_from(session: AsyncSession, principal: Principal, org_id: str, org: str) -> set[str]:
    """The ids of the reserved connectors this reader is not told of: those of projects they have no role
    on. An administrator of the organisation's connectors sees every one."""
    if principal.can(Permission.TOOLS_GRANT, org):
        return set()
    seen = set(await visible_projects(session, principal, org_id, org))
    rows = await session.execute(
        select(OrgConnector.id, Project.slug)
        .outerjoin(Project, Project.id == OrgConnector.exclusive_project_id)
        .where(OrgConnector.org_id == org_id, OrgConnector.exclusive_project_id.is_not(None))
    )
    return {connector_id for connector_id, slug in rows.all() if slug not in seen}


async def connector_enabled_for(session: AsyncSession, connector: OrgConnector, project: Project) -> bool:
    """A reserved instance: its own project only, which needs no row (ADR 0393).
    `all_projects`: true. `selected_projects`: true when a row turns it on for this project; for a member's
    space, when the connector is available in spaces (ADR 0348 §6), whatever rows say."""
    if not serves(connector, project):
        return False
    if connector.exclusive_project_id == project.id:
        return True
    if connector.availability != SELECTED_PROJECTS:
        return True
    if is_space(project):
        return bool(connector.available_in_spaces)
    row = (
        await session.execute(
            select(OrgConnectorProject.id).where(
                OrgConnectorProject.connector_id == connector.id, OrgConnectorProject.project_id == project.id
            )
        )
    ).first()
    return row is not None


async def enabled_ids(session: AsyncSession, project: Project) -> set[str]:
    """The ids of the connectors turned on for this project (one query, for the broker loop); for a member's
    space, the organisation's connectors available in spaces (ADR 0348 §6)."""
    if is_space(project):
        return set(
            (
                await session.execute(
                    select(OrgConnector.id).where(
                        OrgConnector.org_id == project.org_id,
                        OrgConnector.available_in_spaces.is_(True),
                        not_reserved(),
                    )
                )
            ).scalars()
        )
    rows = (
        await session.execute(
            select(OrgConnectorProject.connector_id).where(OrgConnectorProject.project_id == project.id)
        )
    ).scalars()
    reserved = (
        await session.execute(select(OrgConnector.id).where(OrgConnector.exclusive_project_id == project.id))
    ).scalars()
    return set(rows) | set(reserved)


async def enabled_projects_of(
    session: AsyncSession, connectors: list[OrgConnector], visible: list[str], org_id: str
) -> dict[str, list[str]]:
    """For each `selected_projects` connector id, the visible project slugs it is on for."""
    ids = [c.id for c in connectors if c.availability == SELECTED_PROJECTS]
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(OrgConnectorProject.connector_id, Project.slug)
            .join(Project, Project.id == OrgConnectorProject.project_id)
            .where(OrgConnectorProject.connector_id.in_(ids), Project.org_id == org_id)
        )
    ).all()
    seen = set(visible)
    out: dict[str, list[str]] = {i: [] for i in ids}
    for connector_id, slug in rows:
        if slug in seen:
            out[connector_id].append(slug)
    return {k: sorted(v) for k, v in out.items()}
