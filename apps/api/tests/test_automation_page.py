# SPDX-License-Identifier: Apache-2.0
"""The console's page of an automation reads its recipe (S102-06, ADR 0334 §1, §3, §6).

Each guard has its test. `GET /artifacts/{id}/recipe` lists the recipe's revisions (the versions one
script made in a row), says which one runs by hand and which one the schedule runs, and what a scheduled run
does with each operation, by the rules that judge each call (a read it reaches only with nobody needed behind
it, a write it proposes, a name no run calls now); a schedule is set on a revision and runs it until its owner
moves it,
whatever revision the house assistant writes since; an earlier revision run by hand is made current again; the
last batch is named; nobody but the owner reads any of it (404). The data and the connectors are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .agent_scopes_kit import add_member, as_user
from .kits.ask_sources import SUPPLIER
from .kits.conversations import ME
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, PAGE_2, _made_once, _next_seven, _pass
from .kits.make_jobs import (  # noqa: F401
    PAGE,
    QUESTION,
    _deliver,
    _job,
    _makes,
    _read_in_discussion,
    _revisions,
    checker,
    store,
)
from .kits.recipe_tools import READ
from .kits.task_inputs import _actions
from .kits.task_inputs import _call as propose
from .kits.user_exchange import EMAIL, idp, source  # noqa: F401
from .kits.write_batches import CAROL, TOOLS, WRITE, _policy, _waiting, ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

SCRIPT_2 = "open('out/totals.html', 'w').write('<h1>Totals, the second way</h1>')\n"
SCRIPT_3 = "open('out/totals.html', 'w').write('<h1>Totals, the third way</h1>')\n"


async def _recipe(client: AsyncClient, artifact: str) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}/recipe")
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _made_with(client: AsyncClient, conversation: str, script: str, page: bytes) -> None:
    """A make of `script` the discussion asks for, writing the same artifact's next version."""
    from .kits.make_jobs import _started

    item = await _started(client, conversation, script, only=False)
    await _job(item.id, {"totals.html": ("html", page)})
    await _deliver()
    await _deliver()


async def test_a_schedule_runs_the_revision_it_was_set_on_until_its_owner_moves_it(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from .kits.make_jobs import SCRIPT

    conversation, _, artifact = await _made_once(client)
    await _made_with(client, conversation, SCRIPT_2, PAGE_2)
    recipe = await _recipe(client, artifact)
    assert [(r["version"], r["last_version"]) for r in recipe["revisions"]] == [(2, 2), (1, 1)]
    assert recipe["current_version"] == 2 and recipe["scheduled_version"] is None
    first, second = recipe["revisions"][1]["script_digest"], recipe["revisions"][0]["script_digest"]
    assert first != second and recipe["revisions"][0]["question"] == QUESTION

    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert set_.status_code == 200 and set_.json()["version"] == 2, "a new schedule takes the newest revision"
    moved = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 1})
    assert moved.status_code == 200 and moved.json()["version"] == 1, moved.text
    assert (await _recipe(client, artifact))["scheduled_version"] == 1

    # The house assistant writes a newer revision: it does not run on the schedule until the owner moves it.
    await _made_with(client, conversation, SCRIPT_3, PAGE_2.replace(b"140", b"150"))
    kept = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "enabled": True})
    assert kept.json()["version"] == 1, "set again without a version, it keeps its revision"
    before = {i.id for i in await _makes()}
    started = await _pass(_next_seven())
    assert list(started) == [artifact], started
    (item,) = [i for i in await _makes() if i.id not in before]
    assert item.fields["script"] == SCRIPT, "the schedule runs the revision it was set on, not the newest"
    assert item.documents["make"]["again"]["version"] == 1

    refused = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 99})
    assert refused.status_code == 409 and refused.json()["code"] == "revision_not_a_recipe", refused.text


async def test_an_earlier_revision_run_by_hand_is_made_current_again(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from .kits.make_jobs import SCRIPT

    conversation, _, artifact = await _made_once(client)
    await _made_with(client, conversation, SCRIPT_2, PAGE_2)
    first = (await _recipe(client, artifact))["revisions"][1]["script_digest"]
    newest = await client.post(f"{API}/artifacts/{artifact}/again")
    assert newest.status_code == 201
    (by_default,) = [i for i in await _makes() if i.id == newest.json()["work_item_id"]]
    assert by_default.fields["script"] == SCRIPT_2, "by hand, the newest revision runs"

    made = await client.post(f"{API}/artifacts/{artifact}/again", json={"version": 1})
    assert made.status_code == 201, made.text
    (item,) = [i for i in await _makes() if i.id == made.json()["work_item_id"]]
    assert item.fields["script"] == SCRIPT and item.documents["make"]["again"]["version"] == 1
    await _job(item.id, {"totals.html": ("html", PAGE.replace(b"120", b"125"))})
    await _deliver()
    await _deliver()
    recipe = await _recipe(client, artifact)
    assert recipe["current_version"] == 3 and recipe["revisions"][0]["script_digest"] == first, (
        "what the earlier revision made is the newest version: it is current again"
    )
    assert [r["version"] for r in recipe["revisions"]] == [3, 2, 1]
    missing = await client.post(f"{API}/artifacts/{artifact}/again", json={"version": 42})
    assert missing.status_code == 409 and missing.json()["code"] == "revision_not_a_recipe"
    assert (await _revisions(conversation))["totals.html"].version == 3


async def _binding(identity: str) -> None:
    """The house installation binds the supplier as a need in `identity`."""
    from sqlalchemy import select
    from tranibor_api.db.models import AssistantInstallation, AssistantToolBinding, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))
        ).scalar_one()
        for row in (await session.execute(select(AssistantInstallation))).scalars():
            session.add(
                AssistantToolBinding(
                    org_id=row.org_id,
                    installation_id=row.id,
                    need="supplier",
                    connector_id=connector.id,
                    operations=[],
                    identity=identity,
                )
            )


async def _made_with_tools(client: AsyncClient, conversation: str) -> str:
    await _read_in_discussion(conversation, READ)  # a recipe names only the reads its discussion called
    told = await propose(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT_2, "tools": TOOLS}}
    )
    assert "NOTHING was started" in told, told
    (action,) = [a for a in await _actions(conversation) if a.status == "proposed"]
    assert (await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")).status_code == 200
    (item,) = await _makes()
    await _job(item.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    return str((await _revisions(conversation))["totals.html"].head_id)


async def test_the_page_says_what_a_scheduled_run_reaches_by_the_rules_of_its_calls(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made_with_tools(client, ready)
    (revision,) = (await _recipe(client, artifact))["revisions"]
    reach = {f"{t['connector']}__{t['operation']}": t for t in revision["tools"]}
    assert reach[READ]["access"] == "read" and reach[READ]["on_schedule"] == "needs_you", reach
    assert "user_exchange" in reach[READ]["sentence"] and "by hand" in reach[READ]["sentence"]
    assert reach[WRITE]["access"] == "write" and reach[WRITE]["on_schedule"] == "proposes"
    assert "until you confirm the batch" in reach[WRITE]["sentence"]

    # Bound in the connector's own identity, a server that asks no member secret is read by a scheduled run.
    await _binding("service")
    (revision,) = (await _recipe(client, artifact))["revisions"]
    reach = {f"{t['connector']}__{t['operation']}": t for t in revision["tools"]}
    assert reach[READ]["on_schedule"] == "reaches", reach[READ]

    # A write the organisation's policy forbids now is called by no run.
    await _policy(client, "forbidden")
    (revision,) = (await _recipe(client, artifact))["revisions"]
    reach = {f"{t['connector']}__{t['operation']}": t for t in revision["tools"]}
    assert reach[WRITE]["on_schedule"] == "not_offered" and "forbids" in reach[WRITE]["sentence"]


async def test_the_last_batch_is_named_and_another_member_reads_nothing(
    client: AsyncClient, ready: str
) -> None:
    batch, _ = await _waiting(client, ready, "A1")
    (artifact,) = {str(r.head_id) for r in (await _revisions(ready)).values()}
    assert (await _recipe(client, artifact))["last_batch_id"] == batch

    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe")).status_code == 404
    assert (await client.post(f"{API}/artifacts/{artifact}/again", json={"version": 1})).status_code == 404
    moved = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "version": 1})
    assert moved.status_code == 404
    await as_user(client, EMAIL)
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe")).status_code == 200
