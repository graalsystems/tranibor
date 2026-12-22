# SPDX-License-Identifier: Apache-2.0
"""A member's space asks one table and passes one gate (ADR 0348 §2 and §5, S105-02).

`services.spaces.capabilities` says what a place offers; a space offers none of what a team's project does.
`deps.project_context` answers 404 for a space, its owner included, except on the routes declared able to
serve one (`SpaceCapableProjectCtx`): what a notice or the console opens for a space's work.
"""

from __future__ import annotations

import dataclasses
import importlib
import pkgutil
from typing import Any

import pytest
from fastapi import APIRouter
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy import select

from .kits.assistant_tasks import WORKFLOW

#: Every capability ADR 0348 §2 names, in its order.
CAPABILITIES = (
    "members",
    "routing",
    "default_workflow",
    "repositories",
    "project_triggers",
    "launches",
    "project_erasure",
    "project_grants",
    "hand_over",
    "separation_of_duties",
    "others_decide",
)
#: The routes of the project frame that serve a space as well: its work items (the list and a new one), the
#: live events a page of one of them listens to, the definition of the workflow it runs, its governed actions,
#: and its policy (a personal installation's owner edits their space's, ADR 0242, until S105-05 derives it
#: from the organisation's). A route added here is a deliberate choice: this set says so in review.
SPACE_CAPABLE = {
    ("GET", "/projects/{id}/work-items"),
    ("POST", "/projects/{id}/work-items"),
    ("GET", "/projects/{id}/events/stream"),
    ("GET", "/projects/{id}/workflows/{name}"),
    ("POST", "/projects/{id}/actions"),
    ("GET", "/projects/{id}/actions"),
    ("GET", "/projects/{id}/actions/{action_id}"),
    ("POST", "/projects/{id}/actions/{action_id}/decision"),
    ("POST", "/projects/{id}/actions/{action_id}/settlement"),
    ("GET", "/projects/{id}/policy"),
    ("PUT", "/projects/{id}/policy"),
}


async def _space(org_slug: str, email: str) -> Any:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == org_slug))
        ).scalar_one()
        return await space_of(session, organisation, user)


# -- the table ----------------------------------------------------------------------------------------------


def test_the_table_names_every_capability_of_the_decision() -> None:
    from tranibor_api.services.spaces import Capabilities

    assert tuple(f.name for f in dataclasses.fields(Capabilities)) == CAPABILITIES


@pytest.mark.parametrize("capability", CAPABILITIES)
def test_a_space_refuses_each_capability_a_team_project_offers(capability: str) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.services.spaces import capabilities

    space = Project(slug="personal-0123456789ab", kind="personal", owner_user_id="u-1")
    team = Project(slug="billing-api", kind="standard")
    assert getattr(capabilities(space), capability) is False
    assert getattr(capabilities(team), capability) is True


def test_a_row_not_flushed_and_a_bundle_s_project_read_as_a_team_project() -> None:
    from types import SimpleNamespace

    from tranibor_api.db.models import Project
    from tranibor_api.services.spaces import TEAM_PROJECT, capabilities, owner_of

    assert capabilities(Project(slug="new")) == TEAM_PROJECT  # the kind is the column's default, not set yet
    assert capabilities(SimpleNamespace(slug="x")) == TEAM_PROJECT
    assert owner_of(SimpleNamespace(kind="personal", owner_user_id="u-1")) == "u-1"
    assert owner_of(SimpleNamespace(kind="standard", owner_user_id=None)) is None


def test_the_table_is_frozen() -> None:
    from tranibor_api.services.spaces import SPACE

    with pytest.raises(dataclasses.FrozenInstanceError):
        SPACE.members = True  # type: ignore[misc]


# -- default workflow ---------------------------------------------------------------------------------------


async def test_publishing_into_a_space_never_sets_its_default_workflow(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The first task published in a space used to become what every other item of the space ran."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow

    space = await _space("northwind", admin)
    async with session_scope(orgs="*") as session:
        row = await session.get(Project, space.id)
        assert row is not None
        await publish_workflow(session, SYSTEM, row, WORKFLOW, source="template")
        await publish_workflow(session, SYSTEM, row, WORKFLOW, source="template", becomes_default=True)
    async with session_scope(orgs="*") as session:
        assert (await session.get(Project, space.id)).default_workflow is None  # type: ignore[union-attr]

    # A team's project still takes its first workflow as its default.
    async with session_scope(orgs="*") as session:
        team = await session.get(Project, project["id"])
        assert team is not None
        team.default_workflow = None
        await publish_workflow(session, SYSTEM, team, WORKFLOW, source="template")
        assert team.default_workflow == "morning-brief"


# -- the gate -----------------------------------------------------------------------------------------------


def _core_routes() -> list[APIRoute]:
    """The routes of every router of the core, read from the routers themselves: an included router is an
    opaque entry of `app.routes` since FastAPI 0.141 (`main._include_extension_routers`)."""
    import tranibor_api.routers as package

    found: list[APIRoute] = []
    for info in pkgutil.walk_packages(package.__path__, f"{package.__name__}."):
        router = getattr(importlib.import_module(info.name), "router", None)
        if isinstance(router, APIRouter):
            found.extend(r for r in router.routes if isinstance(r, APIRoute))
    return found


def test_the_routes_that_serve_a_space_are_declared_and_only_those() -> None:
    from tranibor_api.deps import project_context, space_capable_project_context

    declared: set[tuple[str, str]] = set()
    framed: set[tuple[str, str]] = set()
    for route in _core_routes():
        calls = {dependency.call for dependency in route.dependant.dependencies}
        for method in route.methods or ():
            if space_capable_project_context in calls:
                declared.add((method, route.path))
            if project_context in calls:
                framed.add((method, route.path))
    assert declared == SPACE_CAPABLE
    assert framed, "the project frame's other routes depend on `project_context`"
    assert not declared & framed


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/machine-accounts",
        "/workflow-routing",
        "/connectors",
        "/runs",
        "/workflows",
        "/triggers",
    ],
)
async def test_the_project_frame_answers_404_for_a_space_even_to_its_owner(
    client: AsyncClient, admin: str, path: str
) -> None:
    space = await _space("northwind", admin)
    answer = await client.get(f"/api/v1/projects/{space.id}{path}")
    assert answer.status_code == 404, answer.text
    # The same by its slug: no form of the address opens the frame.
    answer = await client.get(f"/api/v1/projects/northwind:{space.slug}{path}")
    assert answer.status_code == 404, answer.text


async def test_the_routes_of_a_space_s_work_serve_its_owner(client: AsyncClient, admin: str) -> None:
    space = await _space("northwind", admin)
    for path in ("/work-items", "/actions", "/policy"):
        answer = await client.get(f"/api/v1/projects/{space.id}{path}")
        assert answer.status_code == 200, (path, answer.text)


async def test_a_team_project_keeps_its_whole_frame(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    for path in ("", "/workflow-routing", "/connectors", "/runs", "/work-items"):
        answer = await client.get(f"/api/v1/projects/{project['id']}{path}")
        assert answer.status_code == 200, (path, answer.text)
