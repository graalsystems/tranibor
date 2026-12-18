# SPDX-License-Identifier: Apache-2.0
"""A recipe's script calls the operations its recipe names through the bridge, and nothing else (ADR 0334 §1,
§2, §8; S102-02).

The API's half: a make whose fields name `tools` starts only when each is a read its person may call in Ask;
its job step lists and calls exactly those (no catalogue tool, no web tool, no other operation of the same
connector); each call is journaled with the origin `recipe` and the digest of the script the work item
holds, whatever the call claims; a run makes `MAX_TOOL_CALLS` calls at most; a read goes out as the person
who started the run, and a run nobody started by hand (a schedule's) reads nothing, never under the
connector's identity. The recipe delivered keeps its tools, and a run again names them again. The connector
and its data are the broker tests' invented supplier.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from .kits.ask_sources import SUPPLIER, _open_to_ask
from .kits.conversations import ME
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.make_jobs import (
    MAKE_REF,
    PAGE,
    QUESTION,
    SCRIPT,
    _conversation,
    _deliver,
    _job,
    _makes,
    _read_in_discussion,
    _revisions,
    checker,  # noqa: F401
    store,  # noqa: F401
)
from .kits.task_inputs import _actions, _call
from .kits.user_exchange import (  # noqa: F401
    SUBJECT,
    _calls,
    _declare,
    _sign_in_sealed,
    idp,
    source,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

INTERNAL = "/api/v1/internal/runs"
ARTIFACTS = "/api/v1/artifacts"
READ = f"{SUPPLIER}__suivi_commande"
TOOLS = [{"connector": SUPPLIER, "operations": ["suivi_commande"]}]
#: What the bridge sends with each call: the script's digest as the client computed it. The API keeps its own.
CLAIMED = {"X-Tranibor-Tool-Origin": "script", "X-Tranibor-Script": "5c" * 32}


async def _ready(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> str:
    """The house assistant, the supplier opened to Ask and called as the person, a discussion."""
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "job_images", {"make": MAKE_REF})
    await _house(client)
    await _declare(client)
    await _open_to_ask(client)
    await _sign_in_sealed()
    return await _conversation(client)


async def _confirmed(client: AsyncClient, conversation: str, tools: Any) -> Any:
    """The assistant read the supplier in the discussion and proposes a make with `tools`; the person confirms
    its card."""
    await _read_in_discussion(conversation, READ)
    told = await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": tools}}
    )
    assert "NOTHING was started" in told, told
    (action,) = [a for a in await _actions(conversation) if a.status == "proposed"]
    return await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")


async def _recipe_run(
    client: AsyncClient, conversation: str, *, initiated_by: str | None = None
) -> tuple[str, dict[str, str]]:
    """The confirmed make, its job step in the `make` image, and its run's token."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    confirmed = await _confirmed(client, conversation, TOOLS)
    assert confirmed.status_code == 200, confirmed.text
    (item,) = await _makes()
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
        if initiated_by is not None:
            row.initiated_by = initiated_by
        project = await session.get(Project, row.project_id)
        assert project is not None
        slug, key = project.slug, row.tracker_key
    token = mint_run_token(run_id, project_slug=slug, work_item_key=key, ttl_minutes=30)
    return run_id, {"Authorization": f"Bearer {token}"}


async def _journal(run_id: str) -> tuple[list[dict[str, Any]], list[Any]]:
    from sqlalchemy import select
    from tranibor_api.db.models import CostLedger, Event
    from tranibor_api.db.session import session_scope
    from tranibor_core.tool_ledger import IN_FLIGHT

    async with session_scope(orgs="*") as session:
        events = (await session.execute(select(Event).where(Event.type == "tranibor.tool.called"))).scalars()
        lines = await session.execute(
            select(CostLedger).where(
                CostLedger.run_id == run_id, CostLedger.kind == "tool", CostLedger.provider != IN_FLIGHT
            )
        )
        return [dict(e.payload) for e in events if e.subject == run_id], list(lines.scalars())


async def test_a_recipe_run_is_offered_and_calls_exactly_its_reads_as_the_person(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_adapters.token_exchange import claims_of

    conversation = await _ready(client, monkeypatch)
    run_id, auth = await _recipe_run(client, conversation)

    listed = await client.get(f"{INTERNAL}/{run_id}/tools", headers=auth)
    assert listed.status_code == 200, listed.text
    assert [t["name"] for t in listed.json()["tools"]] == [READ], "its read only: no web, no catalogue tool"

    source.received.clear()
    called = await client.post(
        f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "42"}, headers={**auth, **CLAIMED}
    )
    assert called.status_code == 200 and called.json()["status_code"] == 200, called.text
    assert called.json()["remaining"] == 1999, "a recipe run makes 2,000 calls at most"
    (headers,) = _calls(source)
    assert claims_of(headers["authorization"].removeprefix("Bearer "))["sub"] == SUBJECT, "as the person"

    for other in (f"{SUPPLIER}__stock", f"{SUPPLIER}__commander_poste", "web_fetch"):
        refused = await client.post(f"{INTERNAL}/{run_id}/tools/{other}", json={}, headers=auth)
        assert refused.status_code == 404, (other, refused.text)
    assert len(_calls(source)) == 1, "nothing else left"

    digest = hashlib.sha256(SCRIPT.encode()).hexdigest()
    events, lines = await _journal(run_id)
    (event,) = [e for e in events if e["status_code"] == 200]
    assert (event["origin"], event["script_sha256"]) == ("recipe", digest), "the recipe's own digest"
    (line,) = lines
    assert (line.origin, line.script_sha256) == ("recipe", digest)


async def test_a_tool_the_person_may_not_call_in_ask_is_refused_at_the_start(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.db.models import ConversationAction
    from tranibor_api.db.session import session_scope

    conversation = await _ready(client, monkeypatch)
    tools = [
        {"connector": SUPPLIER, "operations": ["suivi_commande", "commander_poste", "absent"]},
        {"connector": "unopened", "operations": ["read"]},
    ]
    refused_names = {f"{SUPPLIER}__commander_poste", f"{SUPPLIER}__absent", "unopened__read"}

    told = await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": tools}}
    )
    assert told.startswith("task not proposed") and all(n in told for n in refused_names), told
    assert await _actions(conversation) == [], "no card for the assistant's proposal"

    # A card confirmed after the person's reach changed: refused at the start, nothing started.
    confirmed = await _confirmed(client, conversation, TOOLS)
    assert confirmed.status_code == 200, confirmed.text
    (action,) = await _actions(conversation)
    async with session_scope(orgs="*") as session:
        row = await session.get(ConversationAction, action.id)
        assert row is not None
        row.status = "proposed"
        row.arguments = {"inputs": {"question": QUESTION, "script": SCRIPT, "tools": tools}}
    again = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert again.status_code == 422 and again.json()["code"] == "recipe_tools_refused", again.text
    errors = {tuple(e["loc"])[-1]: e for e in again.json()["errors"]}
    assert set(errors) == refused_names
    assert all(e["code"] == "recipe_tool_not_offered" for e in errors.values())
    assert "batch" in errors[f"{SUPPLIER}__commander_poste"]["msg"], "a write is proposed, never called"
    assert len(await _makes()) == 1, "only the first card started one"


async def test_a_recipe_run_stops_at_its_cap(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import recipe_tools

    conversation = await _ready(client, monkeypatch)
    run_id, auth = await _recipe_run(client, conversation)
    assert recipe_tools.call_cap(0, recipe_tools.RecipeRun((READ,), "0" * 64)) == 2_000
    assert recipe_tools.call_cap(5_000, recipe_tools.RecipeRun((READ,), "0" * 64)) == 2_000
    assert recipe_tools.call_cap(5_000, None) == 5_000, "another run keeps its policy's cap"
    monkeypatch.setattr(recipe_tools, "MAX_TOOL_CALLS", 1)

    first = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "1"}, headers=auth)
    second = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "2"}, headers=auth)

    assert first.status_code == 200 and first.json()["remaining"] == 0, first.text
    assert second.status_code == 429, second.text


async def test_a_run_nobody_started_by_hand_reads_nothing_and_never_as_the_connector(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from .kits.user_exchange import EMAIL

    conversation = await _ready(client, monkeypatch)
    run_id, auth = await _recipe_run(client, conversation, initiated_by=f"subscriber:{EMAIL}")
    source.received.clear()

    called = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "42"}, headers=auth)

    assert called.status_code == 200, called.text
    assert called.json()["status_code"] == 422 and called.json()["result"]["type"] == "identity_unavailable"
    assert _calls(source) == [], "nothing left, under no identity"


async def test_a_scheduled_job_step_follows_the_one_rule_of_a_recipe_s_reads_and_stops_its_schedule(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The job step's bridge and any other step of a recipe's work item are judged by one rule (S102-03's
    # `task_reads.acting_for_read`): a scheduled run that would read as its owner without a delegation is
    # refused AND stops the schedule whose latest run it is, saying which operation and why.
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactHead, ArtifactSchedule, Project, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_again import schedule_of

    from .kits.user_exchange import EMAIL

    conversation = await _ready(client, monkeypatch)
    run_id, auth = await _recipe_run(client, conversation, initiated_by=f"subscriber:{EMAIL}")
    async with session_scope(orgs="*") as session:
        (row,) = await _makes()
        item = await session.get(WorkItem, row.id)
        assert item is not None
        owner = (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()
        space = await session.get(Project, item.project_id)
        assert space is not None
        head = ArtifactHead(org_id=space.org_id, owner_user_id=owner.id, name="totals.html", origin="gone")
        session.add(head)
        await session.flush()
        documents = dict(item.documents or {})
        documents["make"] = {
            **(documents.get("make") or {}),
            "again": {"artifact": head.id, "output": "totals.html", "by": "on_schedule", "window": "w1"},
        }
        item.documents = documents
        session.add(
            ArtifactSchedule(
                org_id=head.org_id,
                artifact_id=head.id,
                owner_user_id=owner.id,
                cron="0 7 * * *",
                last_work_item_id=item.id,
            )
        )
        artifact = head.id
    source.received.clear()

    called = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "42"}, headers=auth)

    assert called.json()["status_code"] == 422 and called.json()["result"]["type"] == "identity_unavailable"
    assert _calls(source) == []
    async with session_scope(orgs="*") as session:
        stopped = await schedule_of(session, artifact)
        assert stopped is not None and stopped.enabled is False, "the schedule goes on running a refused run"
        assert READ in str(stopped.stopped), stopped.stopped


async def test_the_recipe_delivered_keeps_its_tools_and_a_run_again_names_them(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services.make_jobs import recipe_of

    conversation = await _ready(client, monkeypatch)
    confirmed = await _confirmed(client, conversation, TOOLS)
    assert confirmed.status_code == 200, confirmed.text
    (item,) = await _makes()
    await _job(item.id, {"totals.html": ("html", PAGE)})
    await _deliver()
    await _deliver()
    page = (await _revisions(conversation))["totals.html"]
    recipe = recipe_of(page)
    assert recipe is not None and [t.model_dump() for t in recipe.tools] == TOOLS

    again = await client.post(f"{ARTIFACTS}/{page.head_id}/again")
    assert again.status_code == 201, again.text
    newest = [i for i in await _makes() if i.id != item.id]
    assert [i.fields["tools"] for i in newest] == [TOOLS], "the run again calls the same operations"
