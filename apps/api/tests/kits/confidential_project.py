# SPDX-License-Identifier: Apache-2.0
"""The scene of the tests of a confidential project (ADR 0372): an organisation, the people who have no role
on the project, the one who has, and everything the project holds, under one word no address carries."""

from __future__ import annotations

import itertools
import re
from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from tranibor_core import utcnow

from ..conftest import login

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
