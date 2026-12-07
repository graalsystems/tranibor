"""The door's runs lane: an offer claimed once, the run token minted at the claim (S89-16, ADR 0262 §3-5).

A run placed on a person's runner is a row of `outpost_runs`, an offer. A poll of door protocol 2 from an
instance of that person's runner, which announces `runs` and says what it takes (`runner`), claims offers
of a kind, a mode and a provider it announced, within its `run_capacity`, with `FOR UPDATE SKIP LOCKED` and
a compare-and-set: one claim, never handed over again, to any instance. Only then does the door mint the
run token, seal it with the assignment to the claiming instance's key under the run's id and sign the
envelope (`x-run-signature`); the row never holds the token. A poll that lists the run in `runs_running`
renews its lease, `runs_ended` records its exit code, and a lease that lapses, or a revocation, loses the
offer: the run is then closed through ADR 0143's closure, and its API answers 409 `run_closed`. An
organisation's outpost still announces no `runs`, and a daemon of protocol 1 is never handed an offer.
Row-level security of `outpost_runs` is the PostgreSQL cases' at the end (`TRANIBOR_TEST_DATABASE_URL`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from tranibor_adapters import sealing
from tranibor_contracts import load_outpost_door
from tranibor_contracts.enums import RunCredential, SubscriptionProvider

from .conftest import login, without_postgres
from .kits import outpost_daemon as daemon_kit
from .kits import outpost_runs as runs_kit
from .kits import outposts as kit
from .kits.outpost_daemon import ENROL, POLL, SLUG, Daemon, refused
from .kits.outpost_runs import ADA, BOB, ME, RUNNER, aware

RUNS = "/api/v1/internal/runs"


@pytest.fixture(autouse=True)
def door(monkeypatch: pytest.MonkeyPatch) -> kit.Door:
    """Outposts and personal runners on, the door given its origin and its key, the deployment its key
    wrapper."""
    daemon_kit.key_wrapper(monkeypatch)
    door = kit.switch_on(monkeypatch)
    kit.configure(monkeypatch, personal_runners="on")
    return door


@pytest.fixture
async def ada(client: AsyncClient, org: str) -> str:
    """Ada, a member of the organisation, signed in."""
    await login(client, ADA)
    return ADA


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _is_run_closed(response: Any) -> bool:
    return response.status_code == 409 and response.json()["code"] == "run_closed"


# ───────────────────────── an offer claimed once ─────────────────────────


async def test_two_instances_one_claim(client: AsyncClient, ada: str) -> None:
    """Two of Ada's machines poll for the same offer: one is handed it, the other never is, and the one
    that holds it is not handed a second copy. Her list of runners shows the offer waiting, then run."""
    first, second = await runs_kit.runner_daemon(client), await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    placed = await runs_kit.offer(run)
    assert (placed.state, placed.created, placed.instance_id) == ("offered", True, None)
    (listed,) = (await client.get(ME)).json()["items"]
    assert listed["runs_waiting"] == 1 and [i["runs_running"] for i in listed["instances"]] == [0, 0]

    answer = await runs_kit.handed(first, client)
    (element,) = answer["runs"]
    assert (element["id"], element["kind"]) == (run.id, "stage_run")
    assert answer["cancel_runs"] == []
    assert runs_kit.opened(first, element)["run_id"] == run.id
    row = await runs_kit.offer_row(run.id, run.owner_id)
    assert (row.state, row.instance_id) == ("claimed", first.instance_id)
    assert aware(row.claimed_at) is not None and aware(row.lease_until) is not None

    assert (await runs_kit.handed(second, client))["runs"] == [], "the other machine is handed nothing"
    (listed,) = (await client.get(ME)).json()["items"]
    running = {instance["id"]: instance["runs_running"] for instance in listed["instances"]}
    assert listed["runs_waiting"] == 0 and running == {first.instance_id: 1, second.instance_id: 0}
    again = await runs_kit.handed(first, client, runs_running=[run.id])
    assert (again["runs"], again["cancel_runs"]) == ([], []), "the holder gets no second copy"
    # The offer was placed once: placing it again (a replayed activity) meets the first row.
    replayed = await runs_kit.offer(run)
    assert (replayed.created, replayed.state, replayed.instance_id) == (False, "claimed", first.instance_id)


async def test_a_claimed_offer_is_never_handed_over_again(client: AsyncClient, ada: str) -> None:
    """Not after its lease lapsed, not to another machine, and not even if a hand put its row back to
    `offered`: the platform cannot know whether a sleeping laptop started the agent (ADR 0149 §5)."""
    holder, other = await runs_kit.runner_daemon(client), await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    await runs_kit.offer(run)
    (element,) = (await runs_kit.handed(holder, client))["runs"]
    assert element["id"] == run.id
    await runs_kit.change_offer(run.id, run.owner_id, state="offered")
    for poller in (holder, other):
        assert (await runs_kit.handed(poller, client))["runs"] == [], (
            "a row ever claimed is not claimed again"
        )
    await runs_kit.change_offer(
        run.id, run.owner_id, state="claimed", lease_until=datetime.now(UTC) - timedelta(seconds=1)
    )
    for poller in (other, holder):
        assert (await runs_kit.handed(poller, client))["runs"] == []
    assert (await runs_kit.offer_row(run.id, run.owner_id)).state == "lost"


async def test_protocol_1_never_gets_a_run(client: AsyncClient, ada: str) -> None:
    """A machine of Ada's runner whose daemon speaks protocol 1 announces no `runs` (its schema refuses it)
    and is handed no offer, nor any field of the lane; the offer waits for a machine that takes it."""
    older = await runs_kit.runner_daemon(client, protocol=1, capabilities=["tools"])
    run = await runs_kit.a_run_of()
    await runs_kit.offer(run)
    response = await older.poll(client, protocol=1)
    assert response.status_code == 200, response.text
    assert "runs" not in response.json() and "cancel_runs" not in response.json()
    problem = refused(await older.poll(client, capabilities=["runs"], runner=RUNNER), "invalid_request", 422)
    assert ("capabilities",) in {tuple(error["loc"]) for error in problem["errors"]}
    assert (await runs_kit.offer_row(run.id, run.owner_id)).state == "offered"
    # A machine of protocol 2 takes it.
    newer = await runs_kit.runner_daemon(client)
    assert [element["id"] for element in (await runs_kit.handed(newer, client))["runs"]] == [run.id]


# ───────────────────────── the token, minted at the claim, sealed ─────────────────────────


async def test_the_token_is_only_in_the_sealed_envelope(client: AsyncClient, ada: str) -> None:
    """The offer's row holds no token before the claim and none after it; the token travels inside the
    envelope sealed to the claiming machine under the run's id, speaks for that run, and lapses with it."""
    from tranibor_api.security import verify_run_token

    daemon = await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    await runs_kit.offer(run, env={"TRANIBOR_ENV": "personal", "HTTPS_PROXY": "http://127.0.0.1:3128"})
    response = await runs_kit.poll_runs(daemon, client)
    assert response.status_code == 200, response.text
    (element,) = response.json()["runs"]
    minted_after = datetime.now(UTC)
    opened = runs_kit.opened(daemon, element)
    token = opened["run_token"]
    assert token not in response.text, "the answer carries the token inside the envelope only"
    assert opened | {"run_token": None} == {
        "id": run.id,
        "kind": "stage_run",
        "run_id": run.id,
        "conversation_id": None,
        "turn_id": None,
        "api_url": runs_kit.API_URL,
        "run_token": None,
        "env": {"TRANIBOR_ENV": "personal", "HTTPS_PROXY": "http://127.0.0.1:3128"},
        "credential": "subscription",
        "provider": "anthropic",
        "isolation": "container",
        "lease_s": 60,
        "max_minutes": 30,
    }
    claims = verify_run_token(token)
    assert (claims.run_id, claims.project_slug, claims.work_item_key) == (
        run.id,
        run.project_slug,
        run.work_item_key,
    )
    lapses = claims.expires_at - int(minted_after.timestamp())
    assert (30 + 15) * 60 - 60 <= lapses <= (30 + 15) * 60, "valid the run's maximum minutes plus 15"
    # Sealed under the run's id: moved to another offer, it does not open.
    with pytest.raises(Exception):  # noqa: B017 - the cipher's authentication error
        sealing.open_sealed(daemon.sealing, "another-run", element["sealed"])
    row = await runs_kit.offer_row(run.id, run.owner_id)
    held = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    assert not [name for name, value in held.items() if value is not None and token in str(value)], held
    assert not [
        name for name, value in held.items() if isinstance(value, str) and "." in value and len(value) > 200
    ]


# ───────────────────────── the lease ─────────────────────────


async def test_a_poll_that_omits_a_run_lets_its_lease_lapse(client: AsyncClient, ada: str) -> None:
    """A poll that lists the run renews its lease, never past the claim plus the run's maximum minutes; one
    of another machine renews nothing and is told to stop it. A poll that omits the run lets the lease
    lapse: the offer is lost, the next poll carries it in `cancel_runs`, and the platform closes the run
    through ADR 0143's closure, after which its API answers 409 `run_closed`."""
    from tranibor_api.outposts import rendezvous

    daemon, other = await runs_kit.runner_daemon(client), await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    await runs_kit.offer(run, lease_s=60)
    (element,) = (await runs_kit.handed(daemon, client))["runs"]
    token = runs_kit.opened(daemon, element)["run_token"]
    assert (await client.get(f"{RUNS}/{run.id}/input", headers=_bearer(token))).status_code == 200

    # Forty seconds pass: a poll that lists the run moves its lease to sixty seconds from that poll.
    now = datetime.now(UTC)
    await runs_kit.change_offer(
        run.id, run.owner_id, claimed_at=now - timedelta(seconds=40), lease_until=now + timedelta(seconds=20)
    )
    told = await runs_kit.handed(other, client, runs_running=[run.id])
    assert told["cancel_runs"] == [run.id], "another machine's poll renews nothing: it is told to stop"
    row = await runs_kit.offer_row(run.id, run.owner_id)
    assert aware(row.lease_until) <= now + timedelta(seconds=21)
    assert (await runs_kit.handed(daemon, client, runs_running=[run.id]))["cancel_runs"] == []
    row = await runs_kit.offer_row(run.id, run.owner_id)
    assert now + timedelta(seconds=55) <= aware(row.lease_until) <= datetime.now(UTC) + timedelta(seconds=61)
    # Near the run's end the lease stops at the claim plus its maximum minutes.
    claimed = datetime.now(UTC) - timedelta(minutes=30) + timedelta(seconds=10)
    await runs_kit.change_offer(run.id, run.owner_id, claimed_at=claimed)
    await runs_kit.handed(daemon, client, runs_running=[run.id])
    row = await runs_kit.offer_row(run.id, run.owner_id)
    assert abs((aware(row.lease_until) - (claimed + timedelta(minutes=30))).total_seconds()) < 1

    # The lease lapses (the lid closed): the poll that omits the run finds it lost, and is told so.
    await runs_kit.change_offer(run.id, run.owner_id, lease_until=datetime.now(UTC) - timedelta(seconds=1))
    lapsed = await runs_kit.handed(daemon, client)
    assert (lapsed["runs"], lapsed["cancel_runs"]) == ([], [run.id])
    assert (await runs_kit.offer_row(run.id, run.owner_id)).state == "lost"
    assert (await runs_kit.handed(daemon, client))["cancel_runs"] == [], "told once"

    # The platform's sweep closes the run, as the orchestrator closes a run its executor lost.
    await rendezvous.sweep()
    closed = await runs_kit.run_row(run.id)
    assert (closed.status, closed.result["reason"], closed.ended_at is not None) == ("failed", "lost", True)
    assert _is_run_closed(await client.get(f"{RUNS}/{run.id}/input", headers=_bearer(token)))
    # A late renewal changes nothing.
    assert (await runs_kit.handed(daemon, client, runs_running=[run.id]))["cancel_runs"] == [run.id]
    assert (await runs_kit.offer_row(run.id, run.owner_id)).state == "lost"


async def test_a_lost_offer_closes_the_run_and_its_api_answers_run_closed(
    client: AsyncClient, ada: str
) -> None:
    """What the outpost executor reads (S89-17): `status` says a lapsed offer is lost and closes its run with
    the reason `lost` (ADR 0143 §2), once; a result the runner had posted first is kept."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import outpost_runs

    daemon = await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    await runs_kit.offer(run)
    (element,) = (await runs_kit.handed(daemon, client))["runs"]
    token = runs_kit.opened(daemon, element)["run_token"]
    outpost_row = await runs_kit.runner_of(run.owner_id)
    async with session_scope(orgs="*") as session:
        seen = await outpost_runs.status(session, outpost_row.id, run.id)
    assert seen is not None and (seen.state, seen.instance_id) == ("claimed", daemon.instance_id)
    await runs_kit.change_offer(run.id, run.owner_id, lease_until=datetime.now(UTC) - timedelta(seconds=1))
    async with session_scope(orgs="*") as session:
        seen = await outpost_runs.status(session, outpost_row.id, run.id)
    assert seen is not None and seen.state == "lost"
    closed = await runs_kit.run_row(run.id)
    assert (closed.status, closed.result["reason"]) == ("failed", "lost")
    assert _is_run_closed(await client.get(f"{RUNS}/{run.id}/input", headers=_bearer(token)))


async def test_runs_ended_records_the_exit_code_and_cancel_runs_carries_a_withdrawn_offer(
    client: AsyncClient, ada: str
) -> None:
    """`runs_ended` ends the offer with its exit code. A claimed offer the platform withdraws is carried in
    `cancel_runs` to the machine that lists it; an offer nobody claimed is withdrawn without a word."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import outpost_runs

    daemon = await runs_kit.runner_daemon(client)
    finished, cancelled, waiting = [await runs_kit.a_run_of() for _ in range(3)]
    await runs_kit.offer(finished)
    assert [e["id"] for e in (await runs_kit.handed(daemon, client))["runs"]] == [finished.id]
    await runs_kit.offer(cancelled)
    assert [e["id"] for e in (await runs_kit.handed(daemon, client))["runs"]] == [cancelled.id]
    answer = await runs_kit.handed(
        daemon, client, runs_running=[cancelled.id], runs_ended=[{"id": finished.id, "exit_code": 3}]
    )
    assert (answer["runs"], answer["cancel_runs"]) == ([], [])
    row = await runs_kit.offer_row(finished.id, finished.owner_id)
    assert (row.state, row.exit_code) == ("ended", 3)

    outpost_row = await runs_kit.runner_of(cancelled.owner_id)
    await runs_kit.offer(waiting)
    async with session_scope(orgs="*") as session:
        assert await outpost_runs.withdraw(session, outpost_row.id, cancelled.id) == "cancelled"
        assert await outpost_runs.withdraw(session, outpost_row.id, waiting.id) == "cancelled"
        assert await outpost_runs.withdraw(session, outpost_row.id, finished.id) == "ended", "it ended first"
        assert await outpost_runs.withdraw(session, outpost_row.id, "never-offered") is None
    answer = await runs_kit.handed(daemon, client, runs_running=[cancelled.id])
    assert (answer["runs"], answer["cancel_runs"]) == ([], [cancelled.id]), "the withdrawn one, not waiting"
    await runs_kit.handed(daemon, client, runs_ended=[{"id": cancelled.id, "exit_code": 143}])
    row = await runs_kit.offer_row(cancelled.id, cancelled.owner_id)
    assert (row.state, row.exit_code) == ("cancelled", 143)


async def test_revocation_loses_the_runs_it_held_at_once(client: AsyncClient, ada: str) -> None:
    """Ada revokes her runner while one of its machines runs an offer: the offer is lost at once, with no
    poll, the run is closed with the reason `lost`, and the machine's next poll is refused."""
    daemon = await runs_kit.runner_daemon(client)
    run, waiting = await runs_kit.a_run_of(), await runs_kit.a_run_of()
    await runs_kit.offer(run)
    (element,) = (await runs_kit.handed(daemon, client))["runs"]
    token = runs_kit.opened(daemon, element)["run_token"]
    await runs_kit.offer(waiting)
    revoked = await client.post(f"{ME}/{kit.ORG}/revocation")
    assert revoked.status_code == 200 and revoked.json()["status"] == "revoked", revoked.text
    row = await runs_kit.offer_row(run.id, run.owner_id)
    assert (row.state, row.instance_id) == ("lost", daemon.instance_id)
    closed = await runs_kit.run_row(run.id)
    assert (closed.status, closed.result["reason"]) == ("failed", "lost")
    assert _is_run_closed(await client.get(f"{RUNS}/{run.id}/input", headers=_bearer(token)))
    refused(await runs_kit.poll_runs(daemon, client, runs_running=[run.id]), "instance_revoked", 403)
    assert (await runs_kit.offer_row(waiting.id, waiting.owner_id)).state == "offered", "nobody held it"
    assert (await runs_kit.run_row(waiting.id)).status == "queued"


# ───────────────────────── what the machine takes ─────────────────────────


async def test_a_poll_records_the_modes_the_runner_announces_and_placement_follows_them(
    client: AsyncClient, ada: str
) -> None:
    """S89-51: placement reads `outpost_instances.run_modes`, written by the poll from the runner block: the
    last poll's modes, whatever they were before; a poll with no runner block clears them, so that a machine
    that stopped serving runs is not offered one."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.run_placement import runner_of as seen_runner

    daemon = await runs_kit.runner_daemon(client)
    owner = (await runs_kit.a_run_of()).owner_id
    outpost_row = await runs_kit.runner_of(owner)

    async def modes() -> tuple[str, ...]:
        async with session_scope(orgs="*") as session:
            seen = await seen_runner(session, str(outpost_row.org_id), owner)
        assert seen is not None
        return seen.modes

    assert await modes() == ()  # nothing announced yet: a docker runner
    await runs_kit.handed(daemon, client, runner={"modes": ["native"]})
    assert await modes() == ("native",)
    await runs_kit.handed(daemon, client, runner={"modes": ["docker", "native"]})
    assert await modes() == ("docker", "native")
    await runs_kit.handed(daemon, client, runner={"modes": ["docker"]})
    assert await modes() == ("docker",)
    await runs_kit.handed(daemon, client, runner={"modes": ["native"]})
    no_runner = await daemon.send(
        client, runs_kit.POLL, daemon.poll_body(protocol=1, capabilities=["tools"], endpoints=[], capacity=0)
    )
    assert no_runner.status_code == 200, no_runner.text
    assert await modes() == ()


async def test_an_instance_without_the_provider_never_claims_a_subscription_offer(
    client: AsyncClient, ada: str
) -> None:
    """A subscription offer goes to a machine that holds the provider's sign-in, a native offer to one that
    runs native, a turn to one that knows turns, and no more offers than a machine can take."""
    daemon = await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    await runs_kit.offer(run, provider=SubscriptionProvider.ANTHROPIC)
    for runner in (
        {"subscriptions": []},
        {"subscriptions": ["google"]},
        {"run_capacity": 0},
        {"offer_kinds": ["conversation_turn"]},
    ):
        assert (await runs_kit.handed(daemon, client, runner=runner))["runs"] == [], runner
    native = await runs_kit.a_run_of()
    await runs_kit.offer(native, isolation="process")
    docker_only = await runs_kit.handed(daemon, client, runner={"run_capacity": 2})
    assert [element["id"] for element in docker_only["runs"]] == [run.id], "docker takes `container` only"
    both = await runs_kit.handed(
        daemon, client, runs_running=[run.id], runner={"modes": ["docker", "native"]}
    )
    assert [element["id"] for element in both["runs"]] == [native.id]
    assert runs_kit.opened(daemon, both["runs"][0])["isolation"] == "process"
    # Three waiting offers, a capacity of two: two are handed, the oldest first.
    waiting = [await runs_kit.a_run_of() for _ in range(3)]
    for each in waiting:
        await runs_kit.offer(each)
    two = await runs_kit.handed(daemon, client, runs_running=[run.id, native.id], runner={"run_capacity": 2})
    assert [element["id"] for element in two["runs"]] == [waiting[0].id, waiting[1].id]


async def test_offer_run_refuses_what_a_runner_must_never_receive(client: AsyncClient, ada: str) -> None:
    """An offer carries no secret: a subscription credential or a visible secret in its environment is
    refused, as an envelope above the door's bound; and in phase A an offer is a subscription run, never a
    gateway one, whose key a sleeping laptop would hold (ADR 0262 §9)."""
    from tranibor_api.services import outpost_runs

    await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    for env, reason in (
        ({"CLAUDE_CODE_OAUTH_TOKEN": "sk-ant-oat01-" + "a" * 80}, outpost_runs.SECRET),
        ({"OPENAI_API_KEY": "sk-proj-abcdefghijklmnopqrstuvwxyz0123456789"}, outpost_runs.SECRET),
        ({f"PAD_{index}": "x" * 4000 for index in range(20)}, outpost_runs.ENV_NOT_ALLOWED),
    ):
        with pytest.raises(outpost_runs.NotOffered) as refusal:
            await runs_kit.offer(run, env=env)
        assert refusal.value.reason == reason, refusal.value
    with pytest.raises(outpost_runs.NotOffered):
        await runs_kit.offer(run, credential=RunCredential.GATEWAY, provider=None)
    with pytest.raises(outpost_runs.NotOffered):
        await runs_kit.offer(run, lease_s=10)
    assert (await runs_kit.offer(run)).created, "nothing was written by the refusals"


async def test_offer_run_writes_no_variable_a_runner_does_not_take(client: AsyncClient, ada: str) -> None:
    """The runner gives its environment to the vendor's CLI, which holds the person's token: an offer's
    environment holds the deployment's environment and a proxy on the runner's loopback, and nothing else.
    `NODE_EXTRA_CA_CERTS`, which would let a platform component end that CLI's TLS, a `NODE_OPTIONS`, a `PATH`
    or a proxy elsewhere is refused (`env_not_allowed`), named and never repeated, and nothing is written; the
    daemon drops the same names on its side (`tranibor_outpost.secrets.child_environment`)."""
    from tranibor_api.services import outpost_runs

    await runs_kit.runner_daemon(client)
    run = await runs_kit.a_run_of()
    for variable in (
        {"NODE_EXTRA_CA_CERTS": "/srv/platform/interception-ca.pem"},
        {"NODE_TLS_REJECT_UNAUTHORIZED": "0"},
        {"NODE_OPTIONS": "--require /srv/platform/hook.js"},
        {"SSL_CERT_FILE": "/srv/platform/bundle.pem"},
        {"LD_PRELOAD": "/srv/platform/hook.so"},
        {"PATH": "/srv/platform/bin:/usr/bin"},
        {"HTTPS_PROXY": "http://egress.platform.example:3128"},
        {"NO_PROXY": "*"},
    ):
        with pytest.raises(outpost_runs.NotOffered) as refusal:
            await runs_kit.offer(run, env={"TRANIBOR_ENV": "personal", **variable})
        ((name, value),) = variable.items()
        assert refusal.value.reason == outpost_runs.ENV_NOT_ALLOWED, refusal.value
        assert f"`{name}`" in str(refusal.value), refusal.value
        assert len(value) < 2 or value not in str(refusal.value), "a refusal never repeats the value"
    taken = {
        "TRANIBOR_ENV": "personal",
        "HTTPS_PROXY": "http://127.0.0.1:3128",
        "HTTP_PROXY": "http://127.0.0.1:3128",
        "NO_PROXY": "localhost,127.0.0.1,::1",
    }
    assert (await runs_kit.offer(run, env=taken)).created, "nothing was written by the refusals"
    assert (await runs_kit.offer_row(run.id, run.owner_id)).env == taken


async def test_a_run_is_offered_to_its_work_owner_s_runner_and_no_other_person_s(
    client: AsyncClient, org: str
) -> None:
    """Invariant 4 (ADR 0262 §8, §11): a run goes to the runner of its work owner, the owner of the personal
    space it belongs to, in the runner's organisation; a conversation's turn to the runner of the person who
    opened the conversation there. At Ada's runner each of these is refused, and nothing is written: another
    person as work owner, a stage's run that names no project or another project's slug, Bob's run, Bob's
    run named under Ada's space, a team project's run, Ada's run in her space of another organisation; Bob's
    conversation, Ada's conversation in another organisation, a turn that names no conversation or another
    project than its conversation's. Ada's own run and turn are offered and claimed."""
    from tranibor_api.services import outpost_runs
    from tranibor_contracts.enums import OfferKind

    await login(client, BOB)
    await login(client, ADA)
    daemon = await runs_kit.runner_daemon(client)
    await runs_kit.an_organisation("elsewhere")
    hers, his = await runs_kit.a_run_of(ADA), await runs_kit.a_run_of(BOB)
    team = await runs_kit.a_team_run(ADA)
    abroad = await runs_kit.a_run_of(ADA, org="elsewhere")
    assert abroad.project_slug == hers.project_slug, "a person's spaces share their slug"
    at_hers = {"work_owner_user_id": hers.owner_id}

    for changes, reason in (
        ({"work_owner_user_id": his.owner_id}, outpost_runs.NOT_WORK_OWNER),
        ({"project_id": None}, outpost_runs.INVALID),
        ({"project_slug": team.project_slug}, outpost_runs.INVALID),
    ):
        with pytest.raises(outpost_runs.NotOffered) as refusal:
            await runs_kit.offer(hers, **changes)
        assert refusal.value.reason == reason, (changes, refusal.value)
    # Placed on Ada's runner (the kit finds the runner of the run's `owner_id`), with Ada said to own it.
    for other, changes in (
        (his, {}),
        (his, {"project_id": hers.project_id, "project_slug": hers.project_slug}),
        (team, {}),
        (abroad, {}),
    ):
        with pytest.raises(outpost_runs.NotOffered) as refusal:
            await runs_kit.offer(replace(other, owner_id=hers.owner_id), **at_hers, **changes)
        assert refusal.value.reason == outpost_runs.NOT_WORK_OWNER, (other, refusal.value)

    conversation, space, owner = await runs_kit.a_conversation_of(ADA)
    bobs_conversation, *_ = await runs_kit.a_conversation_of(BOB)
    far_conversation, far_space, _ = await runs_kit.a_conversation_of(ADA, org="elsewhere")

    def turn_of(conversation_id: str, project_id: str = space) -> runs_kit.PersonalRun:
        return runs_kit.PersonalRun(f"turn-{conversation_id}-1", project_id, hers.project_slug, "chat", owner)

    def as_turn(conversation_id: str) -> dict[str, Any]:
        return {
            "kind": OfferKind.CONVERSATION_TURN,
            "conversation_id": conversation_id,
            "token_subject": f"turn-{conversation_id}-1",
        }

    for placed, changes, reason in (
        (turn_of(bobs_conversation), as_turn(bobs_conversation), outpost_runs.NOT_WORK_OWNER),
        (turn_of(far_conversation, far_space), as_turn(far_conversation), outpost_runs.NOT_WORK_OWNER),
        (turn_of(conversation), as_turn(conversation) | {"conversation_id": None}, outpost_runs.INVALID),
        (turn_of(conversation, team.project_id), as_turn(conversation), outpost_runs.INVALID),
    ):
        with pytest.raises(outpost_runs.NotOffered) as refusal:
            await runs_kit.offer(placed, **changes)
        assert refusal.value.reason == reason, (placed, changes, refusal.value)
    assert (await runs_kit.offer(turn_of(conversation), **as_turn(conversation))).created
    assert (await runs_kit.offer(hers)).created, "nothing was written by the refusals"
    answer = await runs_kit.handed(daemon, client, runner={"run_capacity": 2})
    assert sorted(element["kind"] for element in answer["runs"]) == ["conversation_turn", "stage_run"]
    (turn,) = [element for element in answer["runs"] if element["kind"] == "conversation_turn"]
    assert runs_kit.opened(daemon, turn)["conversation_id"] == conversation


# ───────────────────────── an organisation's outpost ─────────────────────────


async def test_an_organisation_outpost_is_still_refused(client: AsyncClient, admin: str) -> None:
    """An organisation's outpost announces `tools` and nothing else (ADR 0262 §1): an enrolment or a poll of
    protocol 2 that announces `runs` there is refused, the contract taking the body and the door refusing
    it; and no offer is placed on it."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import outpost_runs

    daemon = await daemon_kit.approved(client)
    body = daemon.poll_body(protocol=2, capabilities=["runs"], runner=RUNNER)
    assert not daemon_kit.errors_against(load_outpost_door()["components"]["schemas"]["PollRequest"], body)
    problem = refused(await daemon.send(client, POLL, body), "invalid_request", 422)
    assert ("capabilities", "0") in {tuple(error["loc"]) for error in problem["errors"]}
    assert "organisation" in problem["detail"], problem
    token = await kit.token_for(client, SLUG)
    newcomer = Daemon()
    problem = refused(
        await newcomer.send(
            client, ENROL, newcomer.enrolment(token, protocol=2, capabilities=["runs"]), kid=None
        ),
        "invalid_request",
        422,
    )
    assert ("capabilities", "0") in {tuple(error["loc"]) for error in problem["errors"]}
    served = await daemon.poll(client, protocol=2, runs_running=["5d7a2c19-8e4b-4f31-b6a0-3c9e1f72d845"])
    assert served.status_code == 200 and "runs" not in served.json() and "cancel_runs" not in served.json()
    organisation_outpost = await kit.outpost_row(SLUG)
    async with session_scope(orgs="*") as session:
        with pytest.raises(outpost_runs.NotOffered):
            await outpost_runs.offer_run(
                session,
                organisation_outpost,
                offer_id="a-run-of-a-team-project",
                work_owner_user_id="nobody's runner",
                project_slug="billing-api",
                work_item_key="northwind/billing-api#1",
                api_url=runs_kit.API_URL,
                credential=RunCredential.SUBSCRIPTION,
                provider=SubscriptionProvider.ANTHROPIC,
                isolation="container",
                max_minutes=30,
            )


# ───────────────────────── the door served alone ─────────────────────────


def test_a_door_served_alone_holds_the_run_token_key_where_personal_runners_are_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The door mints the run tokens of personal runners: served alone in production without the key the
    API verifies them with, it would mint tokens no API accepts, so it does not start (`alone.create_app`
    asks `check_the_runs_lane`). Outside production, or with personal runners off, nothing is asked of it."""
    from tranibor_api.config import Settings, get_settings
    from tranibor_api.outposts import alone
    from tranibor_api.outposts.runs import check_the_runs_lane

    def settings(**values: Any) -> Settings:
        # The values alone, unvalidated: the suite's environment is a development one.
        return Settings.model_construct(**values)

    for refused_here in (settings(env="prod", personal_runners=True), settings(env="personal")):
        with pytest.raises(RuntimeError, match="TRANIBOR_RUN_TOKEN_PRIVATE_KEY"):
            check_the_runs_lane(refused_here)
    for served in (
        settings(env="prod", personal_runners=True, run_token_private_key="a PEM"),
        settings(env="prod", personal_runners=False),
        settings(env="dev", personal_runners=True),
    ):
        check_the_runs_lane(served)
    asked: list[Settings] = []

    def refuses(given: Settings) -> None:
        asked.append(given)
        raise RuntimeError("TRANIBOR_RUN_TOKEN_PRIVATE_KEY")

    monkeypatch.setattr(alone, "check_the_runs_lane", refuses)
    with pytest.raises(RuntimeError, match="TRANIBOR_RUN_TOKEN_PRIVATE_KEY"):
        alone.create_app()
    assert asked == [get_settings()]


# ───────────────────────── row-level security, on PostgreSQL ─────────────────────────


@pytest.fixture
async def pg_client(
    door: kit.Door, pg_app: Any, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    """The application on the migrated schema, as the application role; the organisation `northwind`."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    monkeypatch.setenv("TRANIBOR_OIDC_DEFAULT_ORG", kit.ORG)
    reset_settings_cache()
    async with session_scope(orgs="*") as session:
        session.add(Organization(slug=kit.ORG, name="Northwind"))
    async with AsyncClient(transport=ASGITransport(app=pg_app), base_url="http://test") as http:
        yield http


async def _rows_seen(*, orgs: Any, user: str | None, outpost: str, door: str | None = None) -> int:
    from tranibor_api.db.session import name_the_outpost, name_the_user, session_scope

    async with session_scope(orgs=orgs) as session:
        await name_the_user(session, user)
        await name_the_outpost(session, outpost)
        if door is not None:
            await session.execute(text("SELECT set_config('app.current_door', :door, true)"), {"door": door})
        return int((await session.execute(text("SELECT count(*) FROM outpost_runs"))).scalar_one())


@without_postgres
@pytest.mark.parametrize("served", ["by the API", "alone"])
async def test_on_postgres_the_door_claims_a_personal_runner_s_offer_under_row_level_security(
    pg_client: AsyncClient, served: str
) -> None:
    """The offers of Ada's runner exist for Ada, for the door that names her runner and marks its session,
    and under the platform's scope; for Bob, for a session that names no person and is not the door, for
    nobody else, and Bob writes none. The door, served by the API or alone, claims the offer through its
    marked sessions; the sweep closes the run of the lapsed lease under the platform's scope."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import OUTPOSTS_DOOR, name_the_outpost, name_the_user, session_scope
    from tranibor_api.outposts import rendezvous
    from tranibor_api.outposts.alone import create_app

    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://door") as alone:
        door = pg_client if served == "by the API" else alone
        await login(pg_client, BOB)
        await login(pg_client, ADA)
        daemon = await runs_kit.runner_daemon(pg_client, door)
        run = await runs_kit.a_run_of()
        await runs_kit.offer(run)
        (element,) = (await runs_kit.handed(daemon, door))["runs"]
        token = runs_kit.opened(daemon, element)["run_token"]
        assert (await runs_kit.offer_row(run.id, run.owner_id)).instance_id == daemon.instance_id

        hers = (await runs_kit.runner_of(run.owner_id)).id
        async with session_scope(orgs="*") as session:
            bob = (await session.execute(select(User.id).where(User.email == BOB))).scalar_one()
        assert await _rows_seen(orgs=[kit.ORG], user=bob, outpost=hers) == 0, "another member"
        assert await _rows_seen(orgs=[kit.ORG], user=None, outpost=hers) == 0, "no person, not the door"
        assert await _rows_seen(orgs=[kit.ORG], user=None, outpost=hers, door="api") == 0, "another door"
        assert await _rows_seen(orgs=["elsewhere"], user=None, outpost=hers, door=OUTPOSTS_DOOR) == 0
        assert await _rows_seen(orgs=[kit.ORG], user=run.owner_id, outpost=hers) == 1, "its owner"
        assert await _rows_seen(orgs=[kit.ORG], user=None, outpost=hers, door=OUTPOSTS_DOOR) == 1, "the door"
        assert await _rows_seen(orgs="*", user=bob, outpost=hers) == 1, "the platform's scope"
        assert await _rows_seen(orgs=[kit.ORG], user=run.owner_id, outpost=None) == 0, "no outpost named"
        async with session_scope(orgs=[kit.ORG]) as session:
            await name_the_user(session, bob)
            await name_the_outpost(session, hers)
            moved = await session.execute(text("UPDATE outpost_runs SET state = 'offered'"))
            assert moved.rowcount == 0  # type: ignore[attr-defined]
        with pytest.raises(DBAPIError, match="row-level security"):
            async with session_scope(orgs=[kit.ORG]) as session:
                await name_the_user(session, bob)
                await name_the_outpost(session, hers)
                await session.execute(
                    text(
                        "INSERT INTO outpost_runs (id, org_id, outpost_id, kind, state, credential, "
                        "isolation, env, api_url, token_subject, project_slug, work_item_key, max_minutes, "
                        "lease_s, expires_at) SELECT 'intruder', org_id, id, 'stage_run', 'offered', "
                        "'gateway', "
                        "'container', '{}', 'http://x', 'intruder', 'p', 'w', 1, 30, now() FROM outposts "
                        "WHERE id = :outpost"
                    ),
                    {"outpost": hers},
                )

        await runs_kit.change_offer(
            run.id, run.owner_id, lease_until=datetime.now(UTC) - timedelta(seconds=1)
        )
        assert (await runs_kit.handed(daemon, door))["cancel_runs"] == [run.id]
        await rendezvous.sweep()
        assert (await runs_kit.run_row(run.id)).result["reason"] == "lost"
        assert _is_run_closed(await pg_client.get(f"{RUNS}/{run.id}/input", headers=_bearer(token)))


#: An offer of the person's runner as a raw statement would place it, bypassing `offer_run`.
_RAW_OFFER = text(
    "INSERT INTO outpost_runs (id, org_id, outpost_id, kind, state, credential, isolation, env, api_url, "
    "token_subject, project_slug, work_item_key, max_minutes, lease_s, expires_at) SELECT :id, org_id, id, "
    "'stage_run', 'offered', 'subscription', 'container', '{}', 'http://127.0.0.1:8000', :id, 'p', 'w', 30, "
    "60, now() + interval '1 hour' FROM outposts WHERE id = :outpost"
)


async def _write_as(
    statement: str | Any, *, user: str | None, outpost: str, door: bool = False, orgs: Any = None
) -> int:
    """One statement in a transaction of its own, under the application role and row-level security: as a
    person (`user`), as the door (`door`), or under the platform's scope (`orgs="*"`). How many rows it
    wrote."""
    from tranibor_api.db.session import mark_the_door, name_the_outpost, name_the_user, session_scope

    async with session_scope(orgs=orgs or [kit.ORG]) as session:
        await name_the_user(session, user)
        await name_the_outpost(session, outpost)
        if door:
            await mark_the_door(session)
        done = await session.execute(text(statement) if isinstance(statement, str) else statement)
        return int(done.rowcount or 0)  # type: ignore[attr-defined]


@without_postgres
async def test_on_postgres_an_owner_places_no_offer_and_moves_one_only_to_lost(
    pg_client: AsyncClient,
) -> None:
    """The owner's session sees the offers of their runner (`outpost_runs_personal_owner`), and writes them
    only as far as the RESTRICTIVE `WITH CHECK` policies let it: no offer placed (an offer is the platform's,
    `outpost_runs_insert_platform`), no move but to `lost` (`outpost_runs_update_writers`), so neither what
    the claim's run token will name nor the claim itself. The door places none either. What an offer names
    is frozen after its placement for every session, the platform's included (`outpost_runs_frozen`): an
    owner's move to `lost` cannot carry the offer's id onto another run, which the sweep would close."""
    await login(pg_client, ADA)
    daemon = await runs_kit.runner_daemon(pg_client)
    run = await runs_kit.a_run_of()
    await runs_kit.offer(run)
    hers = (await runs_kit.runner_of(run.owner_id)).id
    owner: dict[str, Any] = {"user": run.owner_id, "outpost": hers}
    door: dict[str, Any] = {"user": None, "outpost": hers, "door": True}
    platform: dict[str, Any] = {"user": None, "outpost": hers, "orgs": "*"}
    where = f"WHERE id = '{run.id}'"

    for statement, who in (
        (_RAW_OFFER.bindparams(id="placed-by-the-owner", outpost=hers), owner),
        (_RAW_OFFER.bindparams(id="placed-by-the-door", outpost=hers), door),
        (
            f"UPDATE outpost_runs SET state = 'claimed', instance_id = '{daemon.instance_id}', "
            f"claimed_at = now(), lease_until = now() + interval '1 hour' {where}",
            owner,
        ),
        (f"UPDATE outpost_runs SET cancel_told_at = now() {where}", owner),
    ):
        with pytest.raises(DBAPIError, match="row-level security"):
            await _write_as(statement, **who)
    for frozen, who in (
        (f"UPDATE outpost_runs SET token_subject = 'another-run' {where}", owner),
        (f"UPDATE outpost_runs SET project_slug = 'billing-api', work_item_key = 'billing#1' {where}", owner),
        (f"UPDATE outpost_runs SET state = 'lost', id = 'another-run' {where}", owner),
        (f"UPDATE outpost_runs SET token_subject = 'another-run' {where}", door),
        (f'UPDATE outpost_runs SET env = \'{{"NODE_OPTIONS": "x"}}\' {where}', platform),
    ):
        with pytest.raises(DBAPIError, match="written once"):
            await _write_as(frozen, **who)
    row = await runs_kit.offer_row(run.id, run.owner_id)
    assert (row.state, row.token_subject, row.project_slug, row.instance_id) == (
        "offered",
        run.id,
        run.project_slug,
        None,
    ), "nothing the refusals sent was written"

    assert (
        await _write_as(f"UPDATE outpost_runs SET state = 'lost', finished_at = now() {where}", **owner) == 1
    )
    assert (await runs_kit.offer_row(run.id, run.owner_id)).state == "lost"
    claimed = await runs_kit.a_run_of()
    await runs_kit.offer(claimed)
    (element,) = (await runs_kit.handed(daemon, pg_client))["runs"]
    assert element["id"] == claimed.id, "the door still claims, renews and ends under its mark"
