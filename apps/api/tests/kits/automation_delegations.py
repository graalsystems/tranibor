# SPDX-License-Identifier: Apache-2.0
"""Helpers shared by the tests of an automation's delegation (S102-12, S102-25) and of a schedule's
rehearsal (S102-27): a make that writes the artifact's next version, the owner's agreement, a scheduled
run's job step and the owner's sign-in forgotten."""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .conversations import ME
from .make_again import API
from .make_jobs import PAGE, QUESTION, _deliver, _job, _makes, _read_in_discussion, _revisions
from .recipe_tools import READ
from .task_inputs import _actions
from .task_inputs import _call as propose
from .write_batches import TOOLS

SCRIPT_A = "open('out/totals.html', 'w').write('<h1>Totals, read in your name</h1>')\n"


async def _made(client: AsyncClient, conversation: str, script: str) -> str:
    """A make of `script` naming the supplier's read and write, proposed in the discussion, confirmed by the
    person and delivered: it writes the artifact's next version. The artifact's id."""
    before = {i.id for i in await _makes()}
    await _read_in_discussion(conversation, READ)
    told = await propose(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": script, "tools": TOOLS}}
    )
    assert "NOTHING was started" in told, told
    (action,) = [a for a in await _actions(conversation) if a.status == "proposed"]
    assert (await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")).status_code == 200
    (item,) = [i for i in await _makes() if i.id not in before]
    await _job(item.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    return str((await _revisions(conversation))["totals.html"].head_id)


async def _agree(client: AsyncClient, artifact: str, agree_to: list[str] | None = None, **extra: Any) -> Any:
    body = {"agree_to": [READ] if agree_to is None else agree_to, **extra}
    return await client.post(f"{API}/artifacts/{artifact}/delegation", json=body)


async def _the_run(item_id: str) -> tuple[str, dict[str, str]]:
    """The job step of a scheduled make, in the `make` image, and its run token."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    from .make_jobs import MAKE_REF

    run_id = f"run-scheduled-{item_id[-12:]}"
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        session.add(
            Run(
                id=run_id,
                work_item_id=row.id,
                project_id=row.project_id,
                stage_role="make",
                status="running",
                backend="job",
                initiated_by=row.initiated_by,
                stage_input={"job": {"command": ["tranibor-make"], "image": MAKE_REF}},
            )
        )
        project = await session.get(Project, row.project_id)
        assert project is not None
        slug, key = project.slug, row.tracker_key
    token = mint_run_token(run_id, project_slug=slug, work_item_key=key, ttl_minutes=30)
    return run_id, {"Authorization": f"Bearer {token}"}


async def _forget_sign_in() -> None:
    """The owner is away: their sign-in token is not there any more."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.identity_exchange import forget_refresh_token

    from .user_exchange import _person

    user_id, org_id = await _person()
    async with session_scope(orgs="*") as session:
        await forget_refresh_token(session, [org_id], user_id)
