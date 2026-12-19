# SPDX-License-Identifier: Apache-2.0
"""A recipe's run proposes its writes as one batch, confirmed once, each write played once (ADR 0334 §4,
S102-04).

During the run a write the script calls is recorded and answered `proposed`, and never reaches the server; the
run's end makes one batch of them (none when it wrote nothing); its owner alone confirms it, once, in a
recently authenticated session; each line becomes a governed action approved by that confirmation and played
as the person who confirmed, once whatever is confirmed again or proposed again; a line refused at play does
not stop the others; an unconfirmed batch expires after 7 days. Each guard removed once turns a case below
red. The connector and its data are the broker tests' invented supplier.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import time
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from .agent_scopes_kit import add_member, as_user
from .kits.ask_sources import SUPPLIER
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_jobs import MAKE_REF, PAGE, QUESTION, SCRIPT, _deliver, _job, _makes, checker, store  # noqa: F401
from .kits.recipe_tools import INTERNAL, READ, _confirmed, _ready
from .kits.task_inputs import _call as propose
from .kits.user_exchange import EMAIL, SUBJECT, _calls, idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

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


# ───────────────────────── during the run ─────────────────────────


async def test_a_write_is_recorded_answered_proposed_and_never_sent_and_the_run_s_end_proposes_one_batch(
    client: AsyncClient, ready: str, source: Any
) -> None:
    item_id, run_id, auth = await _run(client, ready)
    listed = await client.get(f"{INTERNAL}/{run_id}/tools", headers=auth)
    assert {t["name"] for t in listed.json()["tools"]} == {READ, WRITE}, "the write is offered to the script"
    source.received.clear()

    first = await _call(client, run_id, auth, {"modele": "x14", "key": "A1"})
    second = await _call(client, run_id, auth, {"modele": "x15", "key": "A2"})

    assert first["status_code"] == 202 and first["result"]["status"] == "proposed", first
    assert "action" not in first["result"], "data, never an action the client would wait for"
    assert second["result"]["line"] == 2
    assert _calls(source) == [], "a write never reaches the server during the run"
    assert await _all_actions() == [], "nor becomes an action"
    missing = await _call(client, run_id, auth, {"modele": "x16"})
    assert missing["status_code"] == 422 and missing["result"]["type"] == "write_key_missing"
    assert await _batches(client) == [], "a run still running proposes nothing yet"

    await _ended(item_id)

    (batch,) = await _batches(client)
    assert batch["state"] == "waiting" and batch["run_id"] == run_id
    assert [(line["key"], line["arguments"], line["outcome"]) for line in batch["lines"]] == [
        ("A1", {"modele": "x14"}, "waiting"),
        ("A2", {"modele": "x15"}, "waiting"),
    ], "the key is the platform's, never sent to the operation"
    from datetime import datetime

    proposed = datetime.fromisoformat(batch["proposed_at"])
    assert datetime.fromisoformat(batch["expires_at"]) - proposed == timedelta(days=7)
    assert _calls(source) == []


async def test_a_run_that_writes_nothing_has_no_batch_and_one_that_fails_or_overflows_proposes_nothing(
    client: AsyncClient, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import write_batches

    item_id, _, _ = await _run(client, ready)
    await _ended(item_id)
    assert await _batches(client) == [], "a batch with no write is not created"

    failed_item, failed_run, auth = await _run(client, ready)
    await _call(client, failed_run, auth, {"modele": "x14", "key": "A1"})
    await _ended(failed_item, error="Traceback: the script failed")
    (void,) = await _batches(client)
    assert void["state"] == "void" and "failed" in void["reason"]

    monkeypatch.setattr(write_batches, "MAX_WRITES", 1)
    over_item, over_run, auth = await _run(client, ready)
    await _call(client, over_run, auth, {"modele": "x14", "key": "B1"})
    refused = await _call(client, over_run, auth, {"modele": "x15", "key": "B2"})
    assert refused["status_code"] == 422 and refused["result"]["type"] == "batch_full", refused
    await _ended(over_item)
    over = next(b for b in await _batches(client) if b["run_id"] == over_run)
    assert over["state"] == "void" and "more than" in over["reason"]


async def test_a_forbidden_write_is_never_offered(client: AsyncClient, ready: str) -> None:
    _, run_id, auth = await _run(client, ready)
    await _policy(client, "forbidden")

    listed = await client.get(f"{INTERNAL}/{run_id}/tools", headers=auth)
    assert [t["name"] for t in listed.json()["tools"]] == [READ]
    called = await client.post(f"{INTERNAL}/{run_id}/tools/{WRITE}", json={"key": "A1"}, headers=auth)
    assert called.status_code == 404, called.text

    # And a recipe naming it is refused at its start, nothing started.
    told = await propose(
        ready, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": TOOLS}}
    )
    assert told.startswith("task not proposed") and WRITE in told, told


# ───────────────────────── the confirmation ─────────────────────────


async def _waiting(client: AsyncClient, conversation: str, *keys: str) -> tuple[str, str]:
    item_id, run_id, auth = await _run(client, conversation)
    for key in keys:
        await _call(client, run_id, auth, {"modele": f"model-{key}", "key": key})
    await _ended(item_id)
    batch = next(b for b in await _batches(client) if b["run_id"] == run_id)
    assert batch["state"] == "waiting"
    return str(batch["id"]), run_id


async def test_confirming_needs_a_person_s_recent_session(
    client: AsyncClient, app: Any, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness

    from .test_agent_release_channels import token_client

    batch, _ = await _waiting(client, ready, "A1")
    async with await token_client(app, client) as machine:
        refused = await machine.post(f"{BATCHES}/{batch}/confirm")
        assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
    later = time.time() + 16 * 60
    monkeypatch.setattr(freshness.time, "time", lambda: later)
    stale = await client.post(f"{BATCHES}/{batch}/confirm")
    assert stale.status_code == 401 and stale.json()["errors"][0]["error"] == "step_up_required", stale.text
    assert await _all_actions() == [], "nothing played"
    assert (await client.get(f"{BATCHES}/{batch}")).json()["state"] == "waiting"


async def test_a_batch_confirmed_twice_is_played_once_as_its_confirmer(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.services.member_secrets import confirmer_of
    from tranibor_api.services.write_batches import action_id, action_key
    from tranibor_api.temporal import get_temporal

    batch, _ = await _waiting(client, ready, "A1", "A2")

    confirmed = await client.post(f"{BATCHES}/{batch}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["state"] == "confirmed" and body["decided_by"] == EMAIL
    assert [line["state"] for line in body["lines"]] == ["played", "played"]
    actions = await _all_actions()
    assert len(actions) == 2
    for action, line in zip(actions, sorted(body["lines"], key=lambda one: one["action_id"]), strict=False):
        assert action.status == "approved"
        assert action.decisions[0]["confirms"] is True and action.decisions[0]["by"] == EMAIL
        assert confirmer_of(action) == EMAIL, "the decision `member_secrets.confirmer_of` reads"
        assert line["action_id"] in {a.id for a in actions}
    digest = actions[0].proposed_by["id"]
    assert digest.startswith("recipe:")
    first = body["lines"][0]
    assert first["action_id"] == action_id(first["action_key"])
    assert len(first["action_key"]) == 64 and first["action_key"] != action_key(
        "", SUPPLIER, "commander_poste", "A1"
    )
    started = getattr(get_temporal(), "started", {})
    assert {f"action-{a.id}" for a in actions} <= set(started), "each played once its confirmation committed"

    again = await client.post(f"{BATCHES}/{batch}/confirm")
    assert again.status_code == 409 and again.json()["code"] == "batch_confirmed", again.text
    assert len(await _all_actions()) == 2, "confirmed twice, played once"


async def test_a_key_proposed_again_is_played_once(client: AsyncClient, ready: str) -> None:
    # Two runs propose the same key before either is confirmed: the second confirmation finds the first's
    # action.
    first, _ = await _waiting(client, ready, "A1")
    second, _ = await _waiting(client, ready, "A1", "A2")
    assert (await client.post(f"{BATCHES}/{first}/confirm")).status_code == 200
    confirmed = (await client.post(f"{BATCHES}/{second}/confirm")).json()
    actions = await _all_actions()
    assert len(actions) == 2, "A1 once, A2 once"
    by_key = {line["key"]: line for line in confirmed["lines"]}
    (made,) = [a for a in actions if a.id == by_key["A1"]["action_id"]]
    assert by_key["A1"]["state"] == "played", "the same action, not a second one"

    # Once that write succeeded, a later run's line of the same key is already done, and proposes nothing.
    await _settle(made.id, "succeeded")
    item_id, run_id, auth = await _run(client, ready)
    answered = await _call(client, run_id, auth, {"modele": "model-A1", "key": "A1"})
    assert answered["status_code"] == 200 and answered["result"]["status"] == "already_done", answered
    await _ended(item_id)
    later = next(b for b in await _batches(client) if b["run_id"] == run_id)
    assert later["state"] == "void" and [line["state"] for line in later["lines"]] == ["already_done"]
    assert len(await _all_actions()) == 2

    # An attempt that failed lets the key be played again, under a new action.
    await _settle(by_key["A2"]["action_id"], "failed", "the server refused")
    third, _ = await _waiting(client, ready, "A2")
    replayed = (await client.post(f"{BATCHES}/{third}/confirm")).json()
    assert replayed["lines"][0]["state"] == "played"
    assert replayed["lines"][0]["action_id"] != by_key["A2"]["action_id"]


async def test_a_line_refused_at_play_does_not_stop_the_others_and_each_line_has_its_outcome(
    client: AsyncClient, ready: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.errors import unprocessable
    from tranibor_api.services import broker

    batch, _ = await _waiting(client, ready, "A1", "BAD", "A3")
    proposing = broker.tool_action

    async def refusing(*args: Any, **kwargs: Any) -> Any:
        if args[3].get("modele") == "model-BAD":
            raise unprocessable("action forbidden in this project: fournisseur/commander_poste forbidden")
        return await proposing(*args, **kwargs)

    monkeypatch.setattr(broker, "tool_action", refusing)
    confirmed = await client.post(f"{BATCHES}/{batch}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    lines = {line["key"]: line for line in confirmed.json()["lines"]}
    assert lines["BAD"]["state"] == "refused" and "forbidden" in lines["BAD"]["sentence"]
    assert lines["A1"]["state"] == lines["A3"]["state"] == "played", "the others were played"

    await _settle(lines["A1"]["action_id"], "succeeded")
    await _settle(lines["A3"]["action_id"], "failed", "fournisseur/commander_poste : out of stock")
    read = {line["key"]: line for line in (await client.get(f"{BATCHES}/{batch}")).json()["lines"]}
    assert (read["A1"]["outcome"], read["A3"]["outcome"], read["BAD"]["outcome"]) == (
        "written",
        "failed",
        "refused",
    )
    assert read["A3"]["sentence"] == "fournisseur/commander_poste : out of stock"


async def test_a_confirmed_write_is_played_as_its_confirmer_never_as_the_connector(
    client: AsyncClient, ready: str, source: Any
) -> None:
    from tranibor_adapters.token_exchange import claims_of
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect

    batch, _ = await _waiting(client, ready, "A1")
    confirmed = (await client.post(f"{BATCHES}/{batch}/confirm")).json()
    source.received.clear()
    async with session_scope() as session:
        action = await session.get(Action, confirmed["lines"][0]["action_id"])
        assert action is not None
        project = await session.get(Project, action.project_id)
        assert project is not None
        await effect("connector.call")(
            EffectContext(session, action, project), dict(action.effects[0]["with"])
        )

    (headers,) = _calls(source)
    bearer = headers["authorization"].removeprefix("Bearer ")
    assert bearer != "supplier-key", "never under the connector's own identity"
    assert claims_of(bearer)["sub"] == SUBJECT, "as the person who confirmed it"


# ───────────────────────── refused, expired, someone else's ─────────────────────────


async def test_an_unconfirmed_batch_expires_after_7_days_and_a_refused_one_writes_nothing(
    client: AsyncClient, ready: str
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import WriteBatch
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.write_batches import expire_due
    from tranibor_core import utcnow

    batch, _ = await _waiting(client, ready, "A1")
    async with session_scope(orgs="*") as session:
        assert await expire_due(session) == 0, "not yet"
        row = await session.get(WriteBatch, batch)
        assert row is not None
        row.expires_at = utcnow() - timedelta(minutes=1)
    async with session_scope(orgs="*") as session:
        assert await expire_due(session) == 1
    read = (await client.get(f"{BATCHES}/{batch}")).json()
    assert read["state"] == "expired" and read["lines"][0]["state"] == "not_played"
    late = await client.post(f"{BATCHES}/{batch}/confirm")
    assert late.status_code == 409 and late.json()["code"] == "batch_expired"

    refused, _ = await _waiting(client, ready, "A2")
    assert (await client.post(f"{BATCHES}/{refused}/refuse")).json()["state"] == "refused"
    assert (await client.post(f"{BATCHES}/{refused}/confirm")).status_code == 409
    assert await _all_actions() == [], "nothing of an expired or refused batch is written"

    # A batch whose run never ended proposes nothing once its 7 days are past.
    _, run_id, auth = await _run(client, ready)
    await _call(client, run_id, auth, {"modele": "x", "key": "C1"})
    async with session_scope(orgs="*") as session:
        row = (await session.execute(select(WriteBatch).where(WriteBatch.run_id == run_id))).scalar_one()
        row.created_at = utcnow() - timedelta(days=8)
    async with session_scope(orgs="*") as session:
        await expire_due(session)
    assert next(b for b in await _batches(client) if b["run_id"] == run_id)["state"] == "void"


async def test_another_member_is_answered_404(client: AsyncClient, ready: str) -> None:
    batch, _ = await _waiting(client, ready, "A1")
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await client.get(f"{BATCHES}/{batch}")).status_code == 404
    assert (await client.post(f"{BATCHES}/{batch}/confirm")).status_code == 404
    assert (await client.post(f"{BATCHES}/{batch}/refuse")).status_code == 404
    assert (await client.get(BATCHES)).json()["items"] == []
    await as_user(client, EMAIL)
    assert (await client.get(f"{BATCHES}/{batch}")).json()["state"] == "waiting"
