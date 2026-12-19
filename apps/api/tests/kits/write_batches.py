# SPDX-License-Identifier: Apache-2.0
"""What the tests of a recipe's batch of writes share (S102-04, S102-06, S102-08): the supplier's write, a run
that calls it, its end, and the batch it proposes. The connector and its data are the broker tests' invented
supplier."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from ..test_agent_sessions import Upstream
from .ask_sources import SUPPLIER
from .make_jobs import MAKE_REF, PAGE, _deliver, _job, _makes
from .recipe_tools import INTERNAL, _confirmed, _ready

ORG = "/api/v1/orgs/northwind"
BATCHES = "/api/v1/me/write-batches"
WRITE = f"{SUPPLIER}__commander_poste"
TOOLS = [{"connector": SUPPLIER, "operations": ["suivi_commande", "commander_poste"]}]
CAROL = "carol@northwind.dev"


async def _policy(client: AsyncClient, policy: str) -> None:
    patched = await client.patch(
        f"{ORG}/connectors/{SUPPLIER}/operations/commander_poste", json={"policy": policy}
    )
    assert patched.status_code == 200, patched.text


async def _run(client: AsyncClient, conversation: str) -> tuple[str, str, dict[str, str]]:
    """A confirmed make whose recipe reads and writes, its job step running in the `make` image, its run
    token."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    before = {i.id for i in await _makes()}
    confirmed = await _confirmed(client, conversation, TOOLS)
    assert confirmed.status_code == 200, confirmed.text
    (item,) = [i for i in await _makes() if i.id not in before]
    run_id = f"run-recipe-{item.id[-12:]}"
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item.id)
        assert row is not None
        session.add(
            Run(
                id=run_id,
                work_item_id=row.id,
                project_id=row.project_id,
                stage_role="make",
                status="running",
                backend="job",
                stage_input={"job": {"command": ["tranibor-make"], "image": MAKE_REF}},
            )
        )
        project = await session.get(Project, row.project_id)
        assert project is not None
        slug, key = project.slug, row.tracker_key
    token = mint_run_token(run_id, project_slug=slug, work_item_key=key, ttl_minutes=30)
    return item.id, run_id, {"Authorization": f"Bearer {token}"}


async def _call(
    client: AsyncClient, run_id: str, auth: dict[str, str], body: dict[str, Any]
) -> dict[str, Any]:
    answered = await client.post(f"{INTERNAL}/{run_id}/tools/{WRITE}", json=body, headers=auth)
    assert answered.status_code == 200, answered.text
    return dict(answered.json())


async def _ended(item_id: str, *, error: str | None = None) -> None:
    """The make's job ends and its delivery runs: the run's writes become its batch."""
    await _job(item_id, {} if error else {"totals.html": ("html", PAGE)}, error=error)
    await _deliver()
    await _deliver()


async def _batches(client: AsyncClient) -> list[dict[str, Any]]:
    listed = await client.get(BATCHES)
    assert listed.status_code == 200, listed.text
    return list(listed.json()["items"])


async def _all_actions() -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(Action).order_by(Action.created_at))).scalars())
        for row in rows:
            session.expunge(row)
        return rows


async def _settle(action_id: str, status: str, error: str | None = None) -> None:
    """What the `ActionWorkflow` leaves once it closed the action."""
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        action = await session.get(Action, action_id)
        assert action is not None
        action.status, action.error = status, error


@pytest.fixture
async def ready(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> str:
    conversation = await _ready(client, monkeypatch)
    await _policy(client, "allowed")
    return conversation


async def _waiting(client: AsyncClient, conversation: str, *keys: str) -> tuple[str, str]:
    item_id, run_id, auth = await _run(client, conversation)
    for key in keys:
        await _call(client, run_id, auth, {"modele": f"model-{key}", "key": key})
    await _ended(item_id)
    batch = next(b for b in await _batches(client) if b["run_id"] == run_id)
    assert batch["state"] == "waiting"
    return str(batch["id"]), run_id
