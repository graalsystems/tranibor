# SPDX-License-Identifier: Apache-2.0
"""A revision is replayed on a previous run's trace (ADR 0341 §3, S102-18).

Each guard has its test: a replay's calls are answered from the trace of the run it replays and never
reach the source; a call that run did not make, with the same arguments, is refused with a sentence naming
it; a write is answered `proposed` and goes nowhere, no batch; its outputs are never a version of the tool,
never what is shared or scheduled; its figures are compared with that run's (before, after, difference) on
its page and in the discussion; a revision proposed in the discussion is replayed from its card; nobody but
the owner replays. The connectors and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import add_member, as_user
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_jobs import MAKE_REF, PAGE, _deliver, _job, _messages, _revisions, checker, store  # noqa: F401
from .kits.recipe_tools import INTERNAL, READ
from .kits.run_traces import _read_trace, _traced
from .kits.task_inputs import _actions
from .kits.task_inputs import _call as propose
from .kits.user_exchange import EMAIL, idp, source  # noqa: F401
from .kits.write_batches import CAROL, TOOLS, WRITE, ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

API = "/api/v1"
REVISED = "import json\nprint('revised')\n"


async def _replay_run(item_id: str) -> tuple[str, dict[str, str]]:
    """The replay's job step in the `make` image, and its run's token, as the orchestrator would start it."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    run_id = f"run-replay-{item_id[-12:]}"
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
                stage_input={"job": {"command": ["tranibor-make"], "image": MAKE_REF}},
            )
        )
        project = await session.get(Project, row.project_id)
        assert project is not None
        slug, key = project.slug, row.tracker_key
    token = mint_run_token(run_id, project_slug=slug, work_item_key=key, ttl_minutes=30)
    return run_id, {"Authorization": f"Bearer {token}"}


async def _replay(client: AsyncClient, artifact: str, **body: Any) -> tuple[str, str, dict[str, str]]:
    started = await client.post(f"{API}/artifacts/{artifact}/replay", json=body or None)
    assert started.status_code == 201, started.text
    item_id = str(started.json()["work_item_id"])
    run_id, auth = await _replay_run(item_id)
    return item_id, run_id, auth


async def _batches_of(item_id: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import WriteBatch
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (await session.execute(select(WriteBatch).where(WriteBatch.work_item_id == item_id))).scalars()
        )


AFTER = {
    "printed": "read 2 orders\ntotal 1200",
    "figures": {
        "total": {"value": 1200, "unit": "EUR", "from": [1, 2]},
        "orders": {"value": 2, "from": [1, 2]},
        "late": {"value": 1},
    },
    "figures_refused": None,
}


async def test_a_replay_answers_its_calls_from_the_trace_and_reads_no_source(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, previous = await _traced(client, ready, source)
    recorded = (await client.get(f"{API}/artifacts/{artifact}/runs/{previous}/calls")).json()["items"]
    sent = len(source.calls)

    item_id, run_id, auth = await _replay(client, artifact)
    for position, order in ((1, "N-7731"), (2, "N-7732")):
        read = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": order}, headers=auth)
        assert read.status_code == 200, read.text
        assert read.json()["status_code"] == 200
        assert read.json()["result"] == recorded[position - 1]["result"], "the recorded answer, as kept"
    write = await client.post(
        f"{INTERNAL}/{run_id}/tools/{WRITE}", json={"key": "N-7731", "qty": 1}, headers=auth
    )
    assert write.status_code == 200, write.text
    assert write.json()["status_code"] == 202
    assert write.json()["result"]["status"] == "proposed" and write.json()["result"]["replay"] is True
    assert len(source.calls) == sent, "nothing reached the source, neither a read nor a write"
    assert await _batches_of(item_id) == [], "a replay proposes nothing"
    replayed = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}/calls")).json()["items"]
    assert [c["operation"] for c in replayed] == ["suivi_commande", "suivi_commande", "commander_poste"]


async def test_a_call_the_trace_does_not_hold_is_refused_naming_it(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, previous = await _traced(client, ready, source)
    sent = len(source.calls)
    item_id, run_id, auth = await _replay(client, artifact, run=previous)

    other = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "N-9999"}, headers=auth)
    assert other.status_code == 409, other.text
    problem = other.json()
    assert problem["code"] == "not_in_trace"
    assert f"`{READ}` with these arguments was not called by run" in problem["detail"]
    assert "reads no source" in problem["detail"]
    assert len(source.calls) == sent, "never falls back on the source"
    (kept,) = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}/calls")).json()["items"]
    assert kept["status_code"] == 409 and kept["arguments"] == {"numero": "N-9999"}


async def test_a_replay_is_never_the_tool_s_version_nor_shared_nor_scheduled_and_compares_its_figures(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, previous = await _traced(client, ready, source)
    scheduled = await client.put(
        f"{API}/artifacts/{artifact}/schedule", json={"cron": "0 7 * * 1", "timezone": "Europe/Paris"}
    )
    assert scheduled.status_code == 200, scheduled.text
    recipe_before = (await client.get(f"{API}/artifacts/{artifact}/recipe")).json()

    item_id, _, _ = await _replay(client, artifact)
    await _job(item_id, {"totals.html": ("html", PAGE + b"<!-- replay -->")}, trace=AFTER, attempt=2)
    await _deliver()
    await _deliver()

    revisions = await _revisions(ready)
    assert revisions["totals.html"].version == 1, "no version: never the tool's current one"
    recipe_after = (await client.get(f"{API}/artifacts/{artifact}/recipe")).json()
    assert recipe_after["current_version"] == recipe_before["current_version"] == 1
    assert recipe_after["revisions"] == recipe_before["revisions"]
    schedule = (await client.get(f"{API}/artifacts/{artifact}/schedule")).json()
    assert schedule["version"] == 1, "the schedule still runs the revision it was set on"
    head = (await client.get(f"{API}/artifacts/{artifact}")).json()
    assert head.get("published_version") is None, "nothing of it is shared"

    detail = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")).json()
    assert detail["started"] == "replay" and detail["replay_of"] == previous
    assert detail["made_version"] is None
    assert detail["comparison"] == [
        {"name": "total", "before": 1150, "after": 1200, "unit": "EUR", "difference": 50, "changed": True},
        {"name": "orders", "before": 2, "after": 2, "unit": None, "difference": 0, "changed": False},
        {"name": "late", "before": None, "after": 1, "unit": None, "difference": None, "changed": True},
    ]
    read, _ = await _read_trace(ready, {"artifact": artifact, "run": item_id})
    assert "figures beside that run's" in read and f'"replay of run": "{previous}"' in read
    latest, _ = await _read_trace(ready, {"artifact": artifact})
    assert "figures beside that run's" not in latest, "the latest run read by default is no replay"
    listed = {
        run["work_item_id"]: run
        for run in (await client.get(f"{API}/artifacts/{artifact}/runs")).json()["items"]
    }
    assert listed[item_id]["started"] == "replay" and listed[previous]["started"] != "replay"

    said = "\n".join(str(m.get("content")) for m in await _messages(ready))
    assert "total: 1150 EUR -> 1200 EUR (+50)" in said
    assert "orders: 2 -> 2 (unchanged)" in said
    assert "It read no source, wrote nothing, proposed nothing and made no version of the tool." in said
    assert "2 of 3 figure(s) changed" in said
    # Delivered again, it tells nothing twice.
    await _deliver()
    assert "\n".join(str(m.get("content")) for m in await _messages(ready)).count("2 of 3 figure(s)") == 1


async def test_a_revision_proposed_in_the_discussion_is_replayed_from_its_card(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, previous = await _traced(client, ready, source)
    told = await propose(
        ready,
        {
            "task": "make",
            "inputs": {"question": "The totals, late orders apart", "script": REVISED, "tools": TOOLS},
        },
    )
    assert "NOTHING was started" in told, told
    (card,) = [a for a in await _actions(ready) if a.status == "proposed"]
    assert card.target["revises"] == {"artifact": artifact, "name": "totals.html"}, "the card knows its tool"

    item_id, run_id, auth = await _replay(client, artifact, action=card.id)
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        assert item.fields["script"] == REVISED, "the proposed script runs, unconfirmed"
    read = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "N-7731"}, headers=auth)
    assert read.json()["status_code"] == 200
    assert [a.status for a in await _actions(ready) if a.id == card.id] == ["proposed"], "still to confirm"
    detail = (await client.get(f"{API}/artifacts/{artifact}/runs/{item_id}")).json()
    assert detail["replay_of"] == previous and detail["version"] is None

    elsewhere = await client.post(f"{API}/artifacts/{artifact}/replay", json={"action": "not-a-proposal"})
    assert elsewhere.status_code == 422 and elsewhere.json()["code"] == "not_a_proposed_revision"


async def test_only_the_owner_replays_and_only_on_one_of_its_runs(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, _ = await _traced(client, ready, source)
    not_a_run = await client.post(f"{API}/artifacts/{artifact}/replay", json={"run": "not-a-run"})
    assert not_a_run.status_code == 422 and not_a_run.json()["code"] == "not_a_run"

    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    refused = await client.post(f"{API}/artifacts/{artifact}/replay")
    assert refused.status_code == 404
    await as_user(client, EMAIL)


def test_figures_are_compared_by_name_before_after_and_their_difference() -> None:
    from tranibor_api.services.recipe_replays import compared
    from tranibor_core.recipe_trace import Figure

    before = [
        Figure("total", 10.1, "EUR", []),
        Figure("label", "north", None, []),
        Figure("gone", 3, None, []),
    ]
    after = [Figure("total", 10.3, "EUR", []), Figure("label", "south", None, []), Figure("new", 4, None, [])]
    changes = compared(before, after)
    assert [(c.name, c.before, c.after, c.difference, c.changed) for c in changes] == [
        ("total", 10.1, 10.3, 0.2, True),
        ("label", "north", "south", None, True),
        ("gone", 3, None, None, True),
        ("new", None, 4, None, True),
    ]
    assert changes[0].said() == "total: 10.1 EUR -> 10.3 EUR (+0.2)"
    assert compared([Figure("n", True, None, [])], [Figure("n", 2, None, [])])[0].difference is None
