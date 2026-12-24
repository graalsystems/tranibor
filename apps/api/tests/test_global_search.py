# SPDX-License-Identifier: Apache-2.0
"""The organisation's search (OR-1204-23, ADR 0266): each kind found under the rule of its own list route.

An administrator finds every kind; a contributor of another project finds neither this project, nor its work
items and workflows, nor a project agent of it, nor what only the organisation's readers read (skills,
connectors, members); an assistant is found by its audience only, a knowledge base by whom it reaches; a
stranger gets 403; each group is cut to the limit and says there is more.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from httpx import ASGITransport, AsyncClient

from .conftest import login

SEARCH = "/api/v1/orgs/northwind/search"


async def _checkout(client: AsyncClient) -> None:
    payload = {
        "slug": "checkout-web",
        "name": "Checkout web",
        "config": {
            "slug": "checkout-web",
            "org": "northwind",
            "delivery": {
                "repo": {"url": "https://github.com/northwind/checkout-web.git", "default_branch": "main"}
            },
        },
    }
    created = await client.post("/api/v1/orgs/northwind/projects", json=payload)
    assert created.status_code == 201, created.text


async def _seed(project: dict[str, Any]) -> None:
    """One item of every kind whose name says `invoice`, most of them in or about billing-api."""
    from sqlalchemy import select
    from tranibor_api.db.models import (
        Agent,
        AssistantInstallation,
        KnowledgeBase,
        Organization,
        OrgConnector,
        Skill,
        User,
        WorkflowDef,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        admin = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        admin.display_name = "Ines Invoice"
        session.add_all(
            [
                WorkItem(project_id=project["id"], tracker_key="BIL-7", title="Invoice rounding"),
                WorkItem(project_id=project["id"], tracker_key="BIL-8", title="Invoice trial", state="trial"),
                WorkflowDef(
                    project_id=project["id"], name="invoice-flow", yaml="name: invoice-flow", checksum="c1"
                ),
                Agent(org_id=org.id, slug="invoice-reviewer", display_name="Invoice reviewer", scope="org"),
                Agent(
                    org_id=org.id,
                    slug="invoice-billing",
                    display_name="Invoice billing",
                    scope="project",
                    project_id=project["id"],
                ),
                Skill(org_id=org.id, slug="invoice-skill", description="Reads invoices"),
                KnowledgeBase(org_id=org.id, slug="invoices", name="Invoices", scope="org"),
                KnowledgeBase(
                    org_id=org.id,
                    slug="invoice-archive",
                    name="Invoice archive",
                    scope="projects",
                    projects=["billing-api"],
                ),
                OrgConnector(
                    org_id=org.id, name="invoice-erp", kind="mcp", type="mcp", availability="all_projects"
                ),
                AssistantInstallation(
                    org_id=org.id,
                    slug="invoice-helper",
                    plugin="finance",
                    plugin_version="1.0.0",
                    manifest_digest="d",
                    assistant_name="invoice-helper",
                    audience_groups=["@members"],
                ),
                AssistantInstallation(
                    org_id=org.id,
                    slug="invoice-finance",
                    plugin="finance",
                    plugin_version="1.0.0",
                    manifest_digest="d",
                    assistant_name="invoice-finance",
                    audience_groups=["finance"],
                ),
            ]
        )


async def _shape(email: str, org_role: str | None, projects: dict[str, str], groups: list[str]) -> None:
    """Gives the user exactly these memberships (the development sign-in adds a role of its own)."""
    from sqlalchemy import delete, select
    from tranibor_api.db.models import Membership, Organization, Project, User
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        user.groups = groups
        await session.execute(delete(Membership).where(Membership.user_id == user.id))
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        if org_role:
            session.add(Membership(user_id=user.id, org_id=org.id, role=org_role))
        for slug, role in projects.items():
            project_id = (
                await session.execute(
                    select(Project.id).where(Project.org_id == org.id, Project.slug == slug)
                )
            ).scalar_one()
            session.add(Membership(user_id=user.id, org_id=org.id, project_id=project_id, role=role))


@asynccontextmanager
async def _as(
    client: AsyncClient,
    email: str,
    *,
    org_role: str | None = None,
    projects: dict[str, str] | None = None,
    groups: list[str] | None = None,
) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=client._transport.app)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        await login(c, email)
        await _shape(email, org_role, projects or {}, groups or [])
        yield c


def _found(body: dict[str, Any]) -> dict[str, set[str]]:
    return {group["kind"]: {hit["key"] for hit in group["items"]} for group in body["groups"]}


async def test_an_administrator_finds_every_kind(client: AsyncClient, project: dict[str, Any]) -> None:
    await _seed(project)
    answer = await client.post(SEARCH, json={"q": "INVOICE"})
    assert answer.status_code == 200, answer.text
    found = _found(answer.json())
    assert list(found) == [
        "work_item",
        "agent",
        "assistant",
        "workflow",
        "skill",
        "knowledge_base",
        "connector",
        "member",
    ]
    items = {hit["key"]: hit for group in answer.json()["groups"] for hit in group["items"]}
    # A trial's work item is not on the board: the search does not find it either.
    assert [(items[k]["title"], items[k]["project"]) for k in found["work_item"]] == [
        ("Invoice rounding", "billing-api")
    ]
    assert found["agent"] == {"invoice-reviewer", "invoice-billing"}
    # An administrator who is not in the audience does not converse with an assistant: listMyAssistants' rule.
    assert found["assistant"] == {"invoice-helper"}
    assert found["workflow"] == {"invoice-flow"}
    assert found["knowledge_base"] == {"invoices", "invoice-archive"}
    assert found["connector"] == {"invoice-erp"}
    assert [items[k]["detail"] for k in found["member"]] == ["admin@northwind.dev"]
    projects = _found((await client.post(SEARCH, json={"q": "billing"})).json())
    assert projects["project"] == {"billing-api"}


async def test_a_contributor_of_another_project_finds_only_what_its_lists_show(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _checkout(client)
    await _seed(project)
    async with _as(client, "dev@northwind.dev", projects={"checkout-web": "contributor"}) as c:
        found = _found((await c.post(SEARCH, json={"q": "invoice"})).json())
        # An organisation agent only: the assistants and the organisation's bases are its members', and a
        # project role is not an organisation role (`holds`, `visible_to`).
        assert found == {"agent": {"invoice-reviewer"}}
        assert _found((await c.post(SEARCH, json={"q": "web"})).json()) == {"project": {"checkout-web"}}
    async with _as(client, "fin@northwind.dev", org_role="viewer", groups=["finance"]) as c:
        found = _found((await c.post(SEARCH, json={"q": "invoice"})).json())
        assert found["assistant"] == {"invoice-helper", "invoice-finance"}
        assert found["skill"] == {"invoice-skill"} and found["connector"] == {"invoice-erp"}
        assert found["work_item"] and found["workflow"] == {"invoice-flow"}
        assert "invoice-billing" in found["agent"]


async def test_a_stranger_is_refused_and_a_group_is_cut_to_the_limit(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _seed(project)
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        session.add_all(
            WorkItem(project_id=project["id"], tracker_key=f"BIL-{n}", title=f"Invoice {n}")
            for n in range(20, 26)
        )
    cut = await client.post(SEARCH, json={"q": "invoice", "limit": 3})
    group = next(g for g in cut.json()["groups"] if g["kind"] == "work_item")
    assert len(group["items"]) == 3 and group["more"] is True
    assert next(g for g in cut.json()["groups"] if g["kind"] == "workflow")["more"] is False
    assert (await client.post(SEARCH, json={"q": ""})).status_code == 422
    assert (await client.post(SEARCH, json={"q": "x", "limit": 21})).status_code == 422
    async with _as(client, "outsider@globex.dev") as c:
        refused = await c.post(SEARCH, json={"q": "invoice"})
        assert refused.status_code == 403, refused.text


async def test_what_is_searched_never_travels_in_the_address(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The box searches while the person types, a question for the assistant included, and an ingress or a
    proxy logs the query string of every request: what is searched comes in the body, the address takes
    nothing."""
    await _seed(project)
    assert (await client.get(SEARCH, params={"q": "invoice"})).status_code == 405
    found = await client.post(SEARCH, json={"q": "invoice"})
    assert found.status_code == 200, found.text
    assert found.json()["q"] == "invoice"
    # A field the search does not know is refused, not ignored: nothing rides along unseen.
    assert (await client.post(SEARCH, json={"q": "invoice", "page": 2})).status_code == 422
