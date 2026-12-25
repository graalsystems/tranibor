# SPDX-License-Identifier: Apache-2.0
"""A project kept to its own members (ADR 0372): no organisation role opens it, on any read.

The walk calls every `GET` route of the application with the identifiers of a confidential project and of
what it holds, as an organisation contributor and as an organisation administrator who have no role on it,
and looks for what the project holds in every answer. A new route is walked the day it is added.
"""

from __future__ import annotations

import ast
import itertools
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import tranibor_api
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from tranibor_contracts import Role
from tranibor_core import utcnow

from .conftest import login

ORG = "northwind"
ADMIN = "admin@northwind.dev"
KEEPER = "keeper@northwind.dev"
CONTRIBUTOR = "contributor@northwind.dev"
#: Owns every team project by a role on the organisation, and administers nothing.
OWNER = "owner@northwind.dev"
SLUG = "payroll"
KEY = f"{ORG}/{SLUG}"
#: In everything the project holds, and in no address the walk asks: any answer that carries it has read it.
MARK = "quokka"
#: What an administrator keeps without a role on the project (ADR 0372 §3): the audit journal, the amounts of
#: the organisation's cost report, and who is on it.
KEPT_BY_AN_ADMINISTRATOR = re.compile(r"^/api/v1/(audit|orgs/\{org\}/(costs|members))")
#: What whoever may audit the organisation keeps: the journal alone, which is whole or proves nothing.
KEPT_BY_AN_AUDITOR = re.compile(r"^/api/v1/audit")


@pytest.fixture
async def clients(app: Any, admin: str) -> AsyncIterator[dict[str, AsyncClient]]:
    made: dict[str, AsyncClient] = {}
    try:
        for email in (ADMIN, KEEPER, CONTRIBUTOR, OWNER):
            made[email] = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
            await login(made[email], email)
        for email, role in ((KEEPER, "viewer"), (CONTRIBUTOR, "contributor"), (OWNER, "project_owner")):
            added = await made[ADMIN].post(f"/api/v1/orgs/{ORG}/members", json={"email": email, "role": role})
            assert added.status_code in (200, 201), added.text
            await login(made[email], email)
        yield made
    finally:
        for one in made.values():
            await one.aclose()


async def _leave(email: str, project_id: str) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = select(User.id).where(User.email == email).scalar_subquery()
        await session.execute(
            delete(Membership).where(Membership.project_id == project_id, Membership.user_id == user)
        )


@pytest.fixture
async def payroll(clients: dict[str, AsyncClient]) -> dict[str, str]:
    """A confidential project with a work item, a run, a question, an event, a finding and a cost, all of
    whose words carry `MARK`. `keeper` owns it; nobody else has a role on it."""
    from tranibor_api.db.models import (
        CostLedger,
        Event,
        Finding,
        HumanRequest,
        KnowledgeBase,
        Organization,
        Run,
        User,
        WorkItem,
    )
    from tranibor_api.db.session import session_scope

    boss = clients[ADMIN]
    created = await boss.post(
        f"/api/v1/orgs/{ORG}/projects",
        json={
            "slug": SLUG,
            "name": f"The {MARK} ledger",
            "config": {
                "slug": SLUG,
                "org": ORG,
                "delivery": {"repo": {"url": f"https://github.com/{ORG}/{SLUG}.git"}},
            },
        },
    )
    assert created.status_code == 201, created.text
    project_id = created.json()["id"]
    owner = {"email": KEEPER, "role": "project_owner", "project_slug": SLUG}
    assert (await boss.post(f"/api/v1/orgs/{ORG}/members", json=owner)).status_code in (200, 201)
    await _leave(ADMIN, project_id)  # whoever creates a project owns it: the administrator steps out
    await login(clients[KEEPER], KEEPER)
    marked = await clients[KEEPER].patch(f"/api/v1/projects/{project_id}", json={"confidential": True})
    assert marked.status_code == 200, marked.text
    assert marked.json()["confidential"] is True

    async with session_scope(orgs="*") as session:
        item = WorkItem(project_id=project_id, tracker_key="PAY-1", title=f"{MARK} bonus", state="inbox")
        session.add(item)
        await session.flush()
        run = Run(
            id="PAY-1-t-1",
            work_item_id=item.id,
            project_id=project_id,
            stage_role="developer",
            status="succeeded",
            actor=f"{MARK}-agent",
        )
        session.add(run)
        await session.flush()
        asked = HumanRequest(
            work_item_id=item.id,
            project_id=project_id,
            kind="question",
            payload={"question": f"{MARK}?"},
            requested_at=utcnow(),
        )
        finding = Finding(
            project_id=project_id,
            origin_work_item_id=item.id,
            origin_run_id=run.id,
            title=f"{MARK} finding",
            type="bug",
            severity="low",
            evidence=f"{MARK} evidence",
        )
        event = Event(
            project_id=project_id,
            work_item_id=item.id,
            type="tranibor.work_item.created",
            subject=f"{MARK} subject",
            payload={"title": f"{MARK} bonus"},
            ts=utcnow(),
        )
        cost = CostLedger(
            project_id=project_id,
            work_item_id=item.id,
            run_id=run.id,
            kind="llm",
            cost_eur=12.5,
            model=f"{MARK}-model",
            ts=utcnow(),
        )
        base = KnowledgeBase(
            org_id=(await session.execute(select(Organization.id))).scalar_one(),
            slug=SLUG,
            name=f"{MARK} handbook",
            scope="projects",
            projects=[SLUG],
            owner_project=SLUG,
        )
        session.add_all([asked, finding, event, cost, base])
        await session.flush()
        return {
            "project": project_id,
            "item": item.id,
            "run": run.id,
            "request": asked.id,
            "finding": finding.id,
            "person": (await session.execute(select(User.id).where(User.email == KEEPER))).scalar_one(),
        }


def _get_routes(app: Any) -> list[str]:
    paths = app.openapi()["paths"]
    return sorted(path for path, operations in paths.items() if "get" in operations)


def _identifiers(path: str, ids: dict[str, str]) -> list[str]:
    """What `{id}` of this path may name."""
    for prefix, names in (
        ("/api/v1/projects/", ("project",)),
        ("/api/v1/work-items/", ("item",)),
        ("/api/v1/runs/", ("run",)),
    ):
        if path.startswith(prefix):
            return [ids[name] for name in names] + ([f"{ORG}:{SLUG}"] if names == ("project",) else [])
    return list(ids.values())


def _addresses(path: str, ids: dict[str, str]) -> list[str]:
    """The path with each of its parameters given what names the project or something in it."""
    names = re.findall(r"\{(\w+)\}", path)
    candidates = {
        "org": [ORG],
        "id": _identifiers(path, ids),
        "project": [SLUG],
        "slug": [SLUG],
        "key": ["PAY-1"],
        "run_id": [ids["run"]],
        "item_id": [ids["item"]],
        "work_item_id": [ids["item"]],
        "user_id": [ids["person"]],
    }
    addresses = []
    for values in itertools.product(*[candidates.get(name, [ids["item"], SLUG]) for name in names]):
        address = path
        for name, value in zip(names, values, strict=True):
            address = address.replace("{" + name + "}", value, 1)
        addresses.append(address)
    return addresses


async def _walk(
    app: Any, client: AsyncClient, ids: dict[str, str], *, kept: re.Pattern[str] | None
) -> dict[str, str]:
    """`route → answer` of every `GET` whose answer carries the mark."""
    read: dict[str, str] = {}
    held = [value for name, value in ids.items() if name != "person"]
    for path in sorted(p for p, operations in app.openapi()["paths"].items() if "get" in operations):
        # A stream never ends; the sign-in's routes call an identity provider and have no principal.
        if path.endswith("/stream") or path.startswith("/api/v1/auth/"):
            continue
        if kept and kept.match(path):
            continue
        # A list of the organisation names nothing that was asked for: its slug or an id of its rows there
        # is a read too (a total, a count by project).
        listing = not re.search(r"\{(?!org\})", path)
        for address in _addresses(path, ids):
            for params in ({}, {"q": MARK, "org": ORG} if listing else {"q": MARK, "project": SLUG}):
                answer = await client.get(address, params=params)
                # The search says back the words it was asked for.
                said = answer.text.lower().replace(f'"q":"{MARK}"', "")
                named = listing and answer.status_code == 200 and any(x in said for x in (SLUG, *held))
                if MARK in said or named:
                    read[path] = f"{address} {params} {answer.status_code} {answer.text[:300]}"
    return read


async def test_no_get_route_reads_a_confidential_project_without_a_role_on_it(
    app: Any, clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    # The walk finds what it looks for when the reader may: otherwise it would prove nothing.
    theirs = await _walk(app, clients[KEEPER], payroll, kept=None)
    assert {"/api/v1/projects/{id}", "/api/v1/work-items/{id}", "/api/v1/orgs/{org}/projects"} <= set(theirs)
    assert await _walk(app, clients[CONTRIBUTOR], payroll, kept=None) == {}
    assert await _walk(app, clients[OWNER], payroll, kept=KEPT_BY_AN_AUDITOR) == {}
    assert await _walk(app, clients[ADMIN], payroll, kept=KEPT_BY_AN_ADMINISTRATOR) == {}


async def test_the_administrator_keeps_the_amounts_and_the_members(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    report = await clients[ADMIN].get(f"/api/v1/orgs/{ORG}/costs", params={"group_by": "project"})
    assert report.status_code == 200, report.text
    assert 12.5 in [row["cost_eur"] for row in report.json()["rows"]], report.text
    mine = await clients[CONTRIBUTOR].get(f"/api/v1/orgs/{ORG}/costs", params={"group_by": "project"})
    assert 12.5 not in [row["cost_eur"] for row in mine.json()["rows"]], mine.text


async def test_the_organisation_s_usage_counts_a_confidential_project_before_and_after_the_month_closes(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    """The loop that closes a month reads every project (ADR 0383): the open month an administrator reads must
    count the same ones, or the figure would jump on the day it is frozen."""
    from tranibor_api.db.models import CostLedger, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.usage_months import figures_of, open_months

    now = utcnow()
    async with session_scope(orgs="*") as session:
        session.add(CostLedger(project_id=payroll["project"], cost_usd=7.25, ts=now))
        await open_months(session, now)
    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id).where(Organization.slug == ORG))).scalar_one()
        frozen = await figures_of(session, org_id, now.date().replace(day=1), utcnow())
    assert frozen.spend_usd >= 7.25
    for route in (f"/api/v1/orgs/{ORG}/usage", "/api/v1/platform/usage"):
        answer = await clients[ADMIN].get(route, params={"months": 1})
        assert answer.status_code == 200, answer.text
        body = answer.json()
        report = body if "months" in body else next(o for o in body["organisations"] if o["org"] == ORG)
        assert report["months"][-1]["figures"]["spend_usd"] == frozen.spend_usd, route
        assert MARK not in answer.text
    members = await clients[ADMIN].get(f"/api/v1/orgs/{ORG}/members", params={"q": KEEPER})
    assert {(m["project_slug"], m["role"]) for m in members.json()["items"]} == {
        (None, "viewer"),
        (SLUG, "project_owner"),
    }
    others = await clients[CONTRIBUTOR].get(f"/api/v1/orgs/{ORG}/members", params={"q": KEEPER})
    assert [m["project_slug"] for m in others.json()["items"]] == [None]


async def test_a_members_page_names_it_to_its_people_and_the_administrator_only(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    named = {}
    for email, client in clients.items():
        page = await client.get(f"/api/v1/orgs/{ORG}/members/{payroll['person']}/profile")
        assert page.status_code == 200, page.text
        named[email] = [role["project_slug"] for role in page.json()["project_roles"]]
    assert named == {ADMIN: [SLUG], KEEPER: [SLUG], CONTRIBUTOR: [], OWNER: []}


async def test_a_read_that_names_the_memberships_is_filtered_like_any_other(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    """What the people of a project may read is asked through their memberships: naming them opens nothing."""
    from tranibor_api.db.models import Membership, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services import confidential

    outsider = Principal(
        user_id="someone",
        email=CONTRIBUTOR,
        org_roles={ORG: Role.CONTRIBUTOR},
        project_roles={},
        confidential={KEY: payroll["project"]},
    )
    items = select(WorkItem.id).where(WorkItem.project_id.in_(select(Membership.project_id)))
    async with session_scope(orgs="*") as session:
        assert payroll["item"] in (await session.execute(items)).scalars().all()
        confidential.arm(session, outsider)
        assert payroll["item"] not in (await session.execute(items)).scalars().all()


async def test_the_assistants_totals_name_it_to_the_administrator_only(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, CostLedger, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        talk = AgentSessionRecord(
            org_id=org_id,
            project_id=payroll["project"],
            user_id=payroll["person"],
            agent_slug="helper",
            agent_version=1,
            expires_at=utcnow(),
            scope_kind="project",
            scope_ref=payroll["project"],
        )
        session.add(talk)
        await session.flush()
        line = CostLedger(
            org_id=org_id,
            user_id=payroll["person"],
            session_id=talk.id,
            kind="model",
            cost_usd=1,
            ts=utcnow(),
        )
        session.add(line)
    seen = {}
    for email in (ADMIN, OWNER):
        usage = await clients[email].get(f"/api/v1/orgs/{ORG}/assistant-usage", params={"by": "project"})
        assert usage.status_code == 200, usage.text
        seen[email] = [row["key"] for row in usage.json()["rows"]]
    # Still counted for whoever may not read its name, under what belongs to no project.
    assert seen == {ADMIN: [SLUG], OWNER: ["—"]}


async def test_no_write_reaches_it_and_nobody_outside_opens_it(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    for email in (ADMIN, CONTRIBUTOR):
        one = clients[email]
        project = payroll["project"]
        started = await one.post(f"/api/v1/projects/{project}/work-items", json={"title": "x"})
        assert started.status_code == 404, started.text
        opened = await one.patch(f"/api/v1/projects/{project}", json={"confidential": False})
        assert opened.status_code == 404, opened.text
        control = await one.post(f"/api/v1/work-items/{payroll['item']}/pause", json={})
        assert control.status_code == 404, control.text
    # The administrator's hold on every knowledge base stops at this one, on a write as on a read.
    renamed = await clients[ADMIN].patch(f"/api/v1/orgs/{ORG}/knowledge-bases/{SLUG}", json={"name": "x"})
    assert renamed.status_code in (403, 404), renamed.text


async def test_only_a_member_of_a_project_keeps_it_to_its_members(
    clients: dict[str, AsyncClient], project: dict[str, Any]
) -> None:
    await _leave(ADMIN, project["id"])
    refused = await clients[ADMIN].patch(f"/api/v1/projects/{project['id']}", json={"confidential": True})
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "no_role_of_your_own"


async def test_the_mcp_door_reads_nothing_of_it(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    async def read(email: str) -> str:
        created = await clients[email].post(
            "/api/v1/me/tokens", json={"name": "client", "scopes": ["mcp:read"]}
        )
        assert created.status_code == 201, created.text
        headers = {"Authorization": f"Bearer {created.json()['token']}"}

        async def rpc(method: str, params: dict[str, Any]) -> Any:
            message = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
            answer = await clients[email].post("/mcp", json=message, headers=headers)
            assert answer.status_code == 200, answer.text
            return answer.json()

        tools = (await rpc("tools/list", {}))["result"]["tools"]
        said = ""
        values = {"project": f"{ORG}:{SLUG}", "work_item": payroll["item"], "run": payroll["run"]}
        for tool in tools:
            required = tool["inputSchema"].get("required", [])
            optional = tool["inputSchema"].get("properties", {})
            calls = [{name: values.get(name, "PAY-1") for name in required}]
            if "project" in optional or "query" in optional:
                calls.append(calls[0] | {k: v for k, v in (("query", MARK),) if k in optional})
            for arguments in calls:
                result = await rpc("tools/call", {"name": tool["name"], "arguments": arguments})
                said += str(result).replace(f"'{MARK}'", "")
        return said.lower()

    assert f"{MARK} bonus" in await read(KEEPER)
    for email in (ADMIN, CONTRIBUTOR):
        heard = await read(email)
        assert f"{MARK} bonus" not in heard and f"{MARK} ledger" not in heard, heard[:4000]


async def test_the_listing_the_search_and_the_totals_leave_it_out(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    listed = await clients[CONTRIBUTOR].get(f"/api/v1/orgs/{ORG}/projects")
    assert SLUG not in [p["slug"] for p in listed.json()["items"]]
    # Nothing was changed, only left out: a platform session still reads it.
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(WorkItem.title))).scalars().all() == [f"{MARK} bonus"]


async def _hold_what_carries_no_project_id(ids: dict[str, str]) -> None:
    """Rows that belong to the project through another row, or by its slug."""
    from tranibor_api.db.models import (
        AgentSessionEvent,
        AgentSessionRecord,
        ArtifactRecord,
        BudgetAlert,
        KnowledgeBase,
        KnowledgeChunk,
        KnowledgeDocument,
        RunEvent,
    )
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        base = (await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == SLUG))).scalar_one()
        org = base.org_id
        document = KnowledgeDocument(
            org_id=org,
            knowledge_base_id=base.id,
            filename=f"{MARK}.md",
            title=MARK,
            mime="text/markdown",
            size_bytes=1,
            digest="sha256:0",
        )
        talk = AgentSessionRecord(
            org_id=org,
            project_id=ids["project"],
            agent_slug="helper",
            agent_version=1,
            user_id=ids["person"],
            expires_at=utcnow(),
        )
        session.add_all([document, talk])
        await session.flush()
        made = ArtifactRecord(
            org_id=org,
            work_item_id=ids["item"],
            run_id=ids["run"],
            name=MARK,
            version=1,
            type="document",
            kind="file",
            media_type="text/plain",
            digest="sha256:0",
            size=1,
        )
        chunk = KnowledgeChunk(
            org_id=org, knowledge_base_id=base.id, document_id=document.id, ordinal=0, body=MARK, text=MARK
        )
        alert = BudgetAlert(
            org_id=org,
            scope="project",
            subject=SLUG,
            period_key="2026-12-25",
            threshold=80,
            spent_usd=9.0,
            budget_usd=10.0,
        )
        said = AgentSessionEvent(org_id=org, session_id=talk.id, seq=1, type="turn.started", ts=utcnow())
        line = RunEvent(run_id=ids["run"], seq=1, type="log", ts=utcnow())
        session.add_all([made, chunk, alert, said, line])


async def test_a_row_tied_to_the_project_by_another_row_is_left_out_too(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    from tranibor_api.db import models as m
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services import confidential

    await _hold_what_carries_no_project_id(payroll)
    outsider = Principal(
        user_id="u",
        email="u@n.dev",
        org_roles={ORG: Role.PROJECT_OWNER},
        confidential={KEY: payroll["project"]},
    )
    rows: list[Any] = [m.RunEvent, m.AgentSessionEvent, m.ArtifactRecord, m.KnowledgeDocument]
    rows += [m.KnowledgeChunk, m.BudgetAlert]

    async def count(session: Any) -> dict[str, int]:
        return {row.__name__: len((await session.execute(select(row))).scalars().all()) for row in rows}

    async with session_scope(orgs="*") as session:
        whole = await count(session)
        confidential.arm(session, outsider)
        read = await count(session)
    assert min(whole.values()) >= 1, whole
    assert set(read.values()) == {0}, read


async def test_a_budget_alert_names_it_to_its_people_only(
    clients: dict[str, AsyncClient], payroll: dict[str, str]
) -> None:
    await _hold_what_carries_no_project_id(payroll)
    path = f"/api/v1/orgs/{ORG}/budget-alerts"
    assert SLUG in (await clients[KEEPER].get(path)).text
    for email in (ADMIN, OWNER, CONTRIBUTOR):
        assert SLUG not in (await clients[email].get(path)).text


@pytest.mark.parametrize("org_role", [r for r in Role if r is not Role.SPACE_OWNER])
def test_no_organisation_role_counts_in_a_confidential_project(org_role: Role) -> None:
    from tranibor_api.rbac import ROLE_PERMISSIONS, Principal
    from tranibor_api.services.actions import rank

    principal = Principal(user_id="u", email="u@n.dev", org_roles={ORG: org_role}, confidential={KEY: "p-1"})
    assert principal.role_for(ORG, SLUG) is None
    assert principal.permissions(ORG, SLUG) == frozenset()
    assert rank(principal, ORG, SLUG) == -1
    viewer = Principal(
        user_id="u",
        email="u@n.dev",
        org_roles={ORG: org_role},
        project_roles={KEY: Role.VIEWER},
        confidential={KEY: "p-1"},
    )
    kept = ROLE_PERMISSIONS[Role.VIEWER]
    if org_role is Role.ORG_ADMIN:  # an administrator who is a member stays one
        kept = kept | ROLE_PERMISSIONS[Role.ORG_ADMIN]
    assert viewer.permissions(ORG, SLUG) == kept


def test_every_principal_built_with_roles_says_which_projects_are_confidential() -> None:
    """A principal built outside a request without `confidential` would let the organisation role in."""
    source = Path(tranibor_api.__file__).parent
    missing = []
    for file in sorted(source.rglob("*.py")):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", None) != "Principal":
                continue
            given = {keyword.arg for keyword in node.keywords}
            if given & {"org_roles", "project_roles"} and "confidential" not in given:
                missing.append(f"{file.relative_to(source)}:{node.lineno}")
    assert missing == []
