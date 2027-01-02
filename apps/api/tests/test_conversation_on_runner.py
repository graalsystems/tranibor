# SPDX-License-Identifier: Apache-2.0
"""A conversation records where its turns run, and on the personal runner it asks no gateway (S89-34,
ADR 0262 §11, ADR 0264 §10).

`agent_sessions.placement` is `platform` or `personal_runner`, written when the conversation opens and kept
for its whole life. In the personal posture it is `personal_runner` by default (ADR 0242 §8), and opening one
calls no gateway: its model is the provider's own id (ADR 0264 §3). A hosted, a voice or a JSON agent is
refused with the field that says so, never given to the platform; a row with no value reads as `platform`.

A conversation opens through the service (`open_conversation`), as `test_conversations.py` does. What its
turns do on a runner (S89-37, `services.runner_turns`) is the second half of this file: a turn is offered to
the owner's runner, streamed from the deltas the runner posts, and booked by its answer, with no gateway.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.errors import ApiError

from .kits.conversations import ME, _events, _open, _record, seeded_personal_space
from .kits.runner_turns import _final, _journal, _principal
from .test_agent_hosted_sessions import REF, registry  # noqa: F401
from .test_agent_sessions import ORG, _agent, _key_rows, _ledger, upstream  # noqa: F401


@pytest.fixture
def gateway_asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every ask of a gateway, which a conversation on a runner must not make: the session's gateway is the
    one door a key, a model list or a reservation passes through."""
    from tranibor_api.services import agent_sessions

    asked: list[str] = []
    real = agent_sessions.session_gateway

    async def watching(*args: Any, **kwargs: Any) -> Any:
        asked.append("session_gateway")
        return await real(*args, **kwargs)

    monkeypatch.setattr(agent_sessions, "session_gateway", watching)
    return asked


def _personal(monkeypatch: pytest.MonkeyPatch) -> str:
    """The personal posture: `sandbox.personal_runner` is not written, and its posture defaults stand. Only
    the posture's name changes (the rest of the settings, a sign-in for the test's person, stays); the name
    it had is returned for `_left`, since the posture's edge answers a request naming no door with 421."""
    from tranibor_api.config import get_settings

    was = get_settings().env
    monkeypatch.setattr(get_settings(), "env", "personal")
    return was


def _left(monkeypatch: pytest.MonkeyPatch, was: str) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "env", was)


async def _runner_policy(
    project: str | None = None,
    *,
    placement: str,
    credential: list[str] | None = None,
    analyzer: bool = False,
    pii: str | None = None,
) -> None:
    """The opener's personal space's policy, with `sandbox.personal_runner` written, secret masking off as the
    posture's seed writes it (S89-18b) unless `analyzer`, and `content.pii` at `pii` when given."""
    from tranibor_api.db.models import PolicyDef, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import policy_model

    async with session_scope(orgs="*") as session:
        spaces = (await session.execute(select(Project).where(Project.kind == "personal"))).scalars().all()
        assert len(spaces) == 1, "the person's personal space, made by the first conversation"
        current = (
            await session.execute(
                select(PolicyDef).where(PolicyDef.project_id == spaces[0].id, PolicyDef.is_active.is_(True))
            )
        ).scalar_one_or_none()
        policy = policy_model(current)
        written = policy.model_copy(deep=True)
        written.sandbox.personal_runner.placement = placement  # type: ignore[assignment]
        written.sandbox.personal_runner.credential = credential or ["subscription"]  # type: ignore[assignment]
        written.sandbox.llm_security_analyzer = analyzer
        doc = written.model_dump(mode="json", exclude_none=True)
        if pii is not None:
            doc["content"] = {**doc.get("content", {}), "pii": {"mode": pii, "types": ["email"]}}
        if current is not None:
            current.is_active = False
        session.add(
            PolicyDef(
                project_id=spaces[0].id,
                name=written.metadata.name,
                version=(current.version if current else 0) + 1,
                yaml="",
                json_doc=doc,
                is_active=True,
            )
        )


async def _space(admin: str) -> None:
    """Make the opener's personal space, by opening a conversation that is thrown away."""
    await _open("northwind", admin)


async def _opened_payload(conversation_id: str) -> dict[str, Any]:
    """The payload of the conversation's `conversation.opened` journal row."""
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.payload).where(
                AgentSessionEvent.session_id == conversation_id,
                AgentSessionEvent.type == "conversation.opened",
            )
        )
        return dict(rows.scalar_one())


async def _runner_of_opener(email: str, status: str) -> None:
    """The opener's own runner, with the given status and one instance that polled just now."""
    from datetime import UTC, datetime

    from tranibor_api.db.models import Organization, Outpost, OutpostInstance, User
    from tranibor_api.db.session import name_the_outpost, session_scope

    from .kits import outposts as kit

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        outpost = Outpost(
            org_id=org.id,
            slug="personal-opener",
            display_name="opener",
            capabilities=["runs"],
            owner_user_id=user.id,
            status=status,
        )
        session.add(outpost)
        await session.flush()
        await name_the_outpost(session, outpost.id)
        session.add(
            OutpostInstance(
                id=outpost.id.replace("-", "") + "0" * 32,
                org_id=org.id,
                outpost_id=outpost.id,
                status="active",
                signing_key=kit.signing_key(),
                sealing_key=kit.sealing_key(),
                fingerprint="SHA256:" + "a" * 43,
                daemon_version="0.27.0",
                last_seen_at=datetime.now(UTC),
            )
        )
        await session.flush()
        await name_the_outpost(session, None)


async def test_opening_on_the_personal_runner_asks_no_gateway(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The personal posture's default is `personal_runner`; opening one reserves nothing, mints nothing, lists
    no model of any gateway and asks none; its model is the provider's own id; the placement is read back."""
    await _agent(client)
    await seeded_personal_space(admin)
    was = _personal(monkeypatch)
    conversation = await _open("northwind", admin)
    _left(monkeypatch, was)

    record = await _record(conversation)
    assert record.placement == "personal_runner", "the posture's default, with no policy written"
    assert gateway_asked == [], "no gateway was asked to open it"
    assert upstream.gateway.keys == {} and upstream.urls == [], "no key and no model call"
    assert await _key_rows() == [] and await _ledger() == [], "nothing reserved, nothing booked"
    assert "/" not in record.model and record.model.startswith("claude-"), (
        f"the provider's own id, not a gateway alias: {record.model!r}"
    )
    assert "conversation.opened" in await _events(conversation)
    assert (await _opened_payload(conversation))["placement"] == "personal_runner"

    read = (await client.get(f"{ME}/{conversation}")).json()
    assert read["placement"] == "personal_runner"
    listed = (await client.get(ME)).json()["items"]
    assert [row["placement"] for row in listed] == ["personal_runner"]


async def test_opening_on_the_platform_still_asks_the_gateway(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    gateway_asked: list[str],
) -> None:
    """The control: outside the personal posture a conversation is `platform`, as before, and the gateway is
    asked (so the test above is not green because nothing ever asks one)."""
    await _agent(client)
    conversation = await _open("northwind", admin)
    assert (await _record(conversation)).placement == "platform"
    assert gateway_asked != []
    assert (await _opened_payload(conversation))["placement"] == "platform"
    assert (await client.get(f"{ME}/{conversation}")).json()["placement"] == "platform"


@pytest.mark.parametrize(
    ("placement", "credential", "expected"),
    [
        ("never", ["subscription"], "platform"),
        ("required", ["subscription"], "personal_runner"),
        ("preferred", ["subscription"], "platform"),  # no runner of its own is online
    ],
)
async def test_the_policy_decides_outside_the_personal_posture(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    placement: str,
    credential: list[str],
    expected: str,
) -> None:
    await _agent(client)
    await _space(admin)
    await _runner_policy(placement=placement, credential=credential)
    conversation = await _open("northwind", admin)
    assert (await _record(conversation)).placement == expected


async def test_a_runner_is_required_with_a_subscription_or_the_conversation_is_refused(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    gateway_asked: list[str],
) -> None:
    """`required` and no `subscription` in the credential is a refusal that names the field, never a
    conversation on the platform."""
    await _agent(client)
    await _space(admin)
    await _runner_policy(placement="required", credential=["gateway"])
    gateway_asked.clear()
    with pytest.raises(ApiError) as refused:
        await _open("northwind", admin)
    assert refused.value.status_code == 422
    assert ["sandbox", "personal_runner", "credential"] in [e["loc"] for e in refused.value.errors or []]
    assert gateway_asked == []


@pytest.mark.parametrize(
    ("guard", "field"),
    [({"analyzer": True}, ["sandbox", "llm_security_analyzer"]), ({"pii": "mask"}, ["content", "pii"])],
    ids=["secrets", "personal-data"],
)
async def test_what_the_gateway_guards_keeps_a_conversation_off_the_runner(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    gateway_asked: list[str],
    guard: dict[str, Any],
    field: list[str],
) -> None:
    """A turn on a runner never crosses the gateway (ADR 0264 §5): secrets the policy masks, or personal data
    it masks or blocks, would reach the model as written. As for a run (#3175), `required` refuses it naming
    the field, before any gateway is asked, and `preferred` keeps it on the platform, runner online or not."""
    await _agent(client)
    await _space(admin)
    await _runner_of_opener(admin, "active")
    await _runner_policy(placement="required", **guard)
    gateway_asked.clear()
    with pytest.raises(ApiError) as refused:
        await _open("northwind", admin)
    assert refused.value.status_code == 422
    assert field in [e["loc"] for e in refused.value.errors or []], refused.value.errors
    assert gateway_asked == []

    await _runner_policy(placement="preferred", **guard)
    assert (await _record(await _open("northwind", admin))).placement == "platform"
    await _runner_policy(placement="preferred", pii="off")
    assert (await _record(await _open("northwind", admin))).placement == "personal_runner", (
        "the control: the same runner takes it once the policy no longer guards the calls"
    )


@pytest.mark.parametrize(
    ("spec", "field"),
    [
        (
            {"runtime": {"kind": "hosted", "source": {"type": "image", "ref": REF}}},
            "kind",
        ),
        ({"runtime": {"kind": "voice"}, "model": "gpt-realtime"}, "kind"),
        ({"runtime": {"kind": "prompt", "response_format": "json_object"}}, "response_format"),
    ],
    ids=["hosted", "voice", "json"],
)
async def test_a_hosted_a_voice_and_a_json_agent_are_refused_with_the_field_named(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    registry: Any,  # noqa: F811
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
    spec: dict[str, Any],
    field: str,
) -> None:
    created = await client.post(
        f"{ORG}/agents",
        json={"slug": "odd", "display_name": "odd", "spec": {"instructions": "Help.", **spec}},
    )
    assert created.status_code == 201, created.text
    await seeded_personal_space(admin)
    _personal(monkeypatch)
    gateway_asked.clear()
    with pytest.raises(ApiError) as refused:
        await _open("northwind", admin, "odd")
    assert refused.value.status_code == 422
    assert ["agent", "runtime", field] in [e["loc"] for e in refused.value.errors or []]
    assert gateway_asked == [], "refused before any gateway was asked, not handed to it"
    assert upstream.gateway.keys == {}


async def test_a_conversation_with_no_placement_reads_as_the_platform(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
) -> None:
    """A row opened before the column was there has NULL, and reads `platform` in the list and in the
    conversation; the column holds the two values and nothing else."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _agent(client)
    conversation = await _open("northwind", admin)
    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, conversation)
        assert row is not None
        row.placement = None
    assert (await _record(conversation)).placement is None
    assert (await client.get(f"{ME}/{conversation}")).json()["placement"] == "platform"
    assert (await client.get(ME)).json()["items"][0]["placement"] == "platform"


async def test_the_database_holds_the_two_placements_and_nothing_else(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
) -> None:
    from sqlalchemy.exc import IntegrityError
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    await _agent(client)
    conversation = await _open("northwind", admin)
    with pytest.raises(IntegrityError):
        async with session_scope(orgs="*") as session:
            row = await session.get(AgentSessionRecord, conversation)
            assert row is not None
            row.placement = "elsewhere"
            await session.flush()


@pytest.mark.parametrize(("status", "expected"), [("active", "personal_runner"), ("pending", "platform")])
async def test_preferred_places_on_a_runner_only_when_it_is_online_and_active(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    status: str,
    expected: str,
) -> None:
    """`preferred` reads what a run's placement reads: a runner that polls but is not yet `active` (pending
    enrolment) is not one to place a conversation on, and the choice is kept for its whole life."""
    await _agent(client)
    await _space(admin)
    await _runner_policy(placement="preferred")
    await _runner_of_opener(admin, status)
    conversation = await _open("northwind", admin)
    assert (await _record(conversation)).placement == expected


async def test_an_agent_model_the_provider_does_not_serve_is_refused_naming_the_field(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _agent(client, "other", model="gpt-5")
    await seeded_personal_space(admin)
    _personal(monkeypatch)
    gateway_asked.clear()
    with pytest.raises(ApiError) as refused:
        await _open("northwind", admin, "other")
    assert refused.value.status_code == 422
    assert ["agent", "model"] in [e["loc"] for e in refused.value.errors or []]
    assert gateway_asked == []


async def test_an_agents_own_model_is_resolved_to_the_providers_id(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The agent's `model` (a profile) is what is resolved, not the default `profile:by_size`: two agents
    naming two tiers are recorded under two provider ids, each what `subscription_model_id` says."""
    from tranibor_contracts.enums import SubscriptionProvider
    from tranibor_core.models import PLATFORM_PROFILES, subscription_model_id

    await _agent(client, "tiered", model="cheap")
    await _agent(client, "tiered2", model="strong")
    await seeded_personal_space(admin)
    _personal(monkeypatch)
    ids = {}
    for slug, profile in (("tiered", "cheap"), ("tiered2", "strong")):
        ids[slug] = (await _record(await _open("northwind", admin, slug))).model
        expected = subscription_model_id(
            PLATFORM_PROFILES[profile].litellm_model, SubscriptionProvider.ANTHROPIC
        )
        assert ids[slug] == expected, (profile, ids[slug], expected)
    assert ids["tiered"] != ids["tiered2"]


# ───────────────────────────── the turns (S89-37) ─────────────────────────────
#
# The runner is played by a real machine of the door's runs lane (`kits.outpost_runs`): it enrols, is
# approved,
# polls, is handed the sealed offer, opens it and speaks the turn routes with the run token the claim minted.
# What is not real: the CLI behind `serve-turn`, which these tests replace with posts.

INTERNAL = "/api/v1/internal/agent-sessions"
OFFER_ID = "turn-{conversation}-{number}"


@pytest.fixture
def runner_door(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The outposts' door and personal runners on, as the runs lane's suites switch them on, and the waits of
    the turn short."""
    from tranibor_api.services import runner_turns, turn_follow

    from .kits import outpost_daemon as daemon_kit
    from .kits import outposts as outposts_kit

    daemon_kit.key_wrapper(monkeypatch)
    door = outposts_kit.switch_on(monkeypatch)
    outposts_kit.configure(monkeypatch, personal_runners="on")
    monkeypatch.setattr(runner_turns, "POLL_S", 0.02)
    monkeypatch.setattr(turn_follow, "FOLLOW_POLL_S", 0.02)
    return door


@pytest.fixture
async def runner_http(app: Any) -> Any:
    """The runner's own client: no person's cookie, only the token its claim minted."""
    from httpx import ASGITransport

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http


async def _on_a_runner(client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch) -> tuple[Any, str]:
    """A machine of the signed-in person, approved, and a conversation of theirs placed on their runner."""
    from .kits import outpost_runs as runs_kit

    await _agent(client)
    daemon = await runs_kit.runner_daemon(client)
    await seeded_personal_space(admin)
    was = _personal(monkeypatch)
    conversation = await _open("northwind", admin)
    _left(monkeypatch, was)
    assert (await _record(conversation)).placement == "personal_runner"
    return daemon, conversation


async def _claimed(daemon: Any, client: AsyncClient, **poll: Any) -> list[dict[str, Any]]:
    """The offers the machine is handed at its polls, opened: waits (a turn is placed by the request that
    runs it) until one arrives."""
    import asyncio

    from .kits import outpost_runs as runs_kit

    for _ in range(300):
        answer = await runs_kit.handed(daemon, client, **poll)
        if answer.get("runs"):
            return [runs_kit.opened(daemon, offer) for offer in answer["runs"]]
        await asyncio.sleep(0.02)
    raise AssertionError("no turn was offered to the runner")


def _bearer(offer: dict[str, Any]) -> dict[str, str]:
    return {"Authorization": f"Bearer {offer['run_token']}"}


async def _delta(http: AsyncClient, offer: dict[str, Any], turn: int, n: int, text: str) -> Any:
    return await _deltas(http, offer, (n, text))


async def _deltas(http: AsyncClient, offer: dict[str, Any], *chunks: tuple[int, str]) -> Any:
    return await http.post(
        f"{INTERNAL}/{offer['conversation_id']}/turns/{offer['turn_id']}/deltas",
        json={"chunks": [{"n": n, "text": text} for n, text in chunks]},
        headers=_bearer(offer),
    )


async def _result(http: AsyncClient, offer: dict[str, Any], turn: int, **body: Any) -> Any:
    return await http.post(
        f"{INTERNAL}/{offer['conversation_id']}/turns/{offer['turn_id']}",
        json={"status": "answered", **body},
        headers=_bearer(offer),
    )


async def _read(http: AsyncClient, offer: dict[str, Any]) -> Any:
    return await http.get(f"{INTERNAL}/{offer['conversation_id']}/turns/next", headers=_bearer(offer))


async def _next(stream: Any) -> dict[str, str]:
    import asyncio

    return await asyncio.wait_for(anext(stream), timeout=10)


def _data(event: dict[str, str]) -> dict[str, Any]:
    import json

    return dict(json.loads(event["data"]))


async def test_a_turn_is_offered_once_streamed_from_its_deltas_and_booked_without_a_gateway(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """One `conversation_turn` offer per turn, claimed by the owner's machine, which reads the turn with the
    token its claim minted and posts deltas, then the answer. The person's request is handed each delta as it
    lands (not when the answer does), the deltas leave the journal at the answer, the history is booked once,
    the ledger gets one line of kind `subscription` at 0, and no gateway, key, reservation, model call or
    model
    title is anywhere. A second post of the answer, or a late delta, is `lease_lost`."""
    from tranibor_api.services.turn_follow import follow_runner_turn, start_turn

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Hello there")
    sender = run.follow()
    assert (await _next(sender))["event"] == "response.created"

    (offer,) = await _claimed(daemon, client)
    assert offer["kind"] == "conversation_turn" and offer["id"] == f"turn-{conversation}-1"
    assert (offer["conversation_id"], offer["turn_id"], offer["run_id"]) == (
        conversation,
        offer["id"],
        None,
    )
    assert (offer["credential"], offer["provider"]) == ("subscription", "anthropic")
    assert offer["run_token"], "minted at the claim"
    from .kits import outpost_runs as runs_kit

    assert (await runs_kit.handed(daemon, client, runs_running=[offer["id"]]))["runs"] == [], (
        "one offer a turn"
    )

    told = await _read(runner_http, offer)
    assert told.status_code == 200, told.text
    turn = told.json()
    assert (turn["turn_id"], turn["number"], turn["input"], turn["history"]) == (
        offer["id"],
        1,
        "Hello there",
        [],
    )
    assert turn["answered_turns"] == 0 and turn["limits"]["builtin_web_tools"] is False
    assert turn["instructions_sha256"] and "key" not in turn and "token" not in turn, (
        "nothing of the platform's"
    )
    assert (await _record(conversation)).model.startswith("claude-"), "the provider's own id"

    assert (await _delta(runner_http, offer, 1, 1, "Hel")).status_code == 200
    assert json_delta(await _next(sender)) == "Hel", "handed to the request when it lands"
    assert (await _delta(runner_http, offer, 1, 2, "lo ")).status_code == 200
    assert (await _delta(runner_http, offer, 1, 2, "lo ")).status_code == 200, "a retried post"
    assert [d["text"] for d in await _journal(conversation, "turn.delta")] == ["Hel", "lo "]
    assert json_delta(await _next(sender)) == "lo "
    # Another replica follows the same turn from the journal alone, and misses nothing.
    elsewhere = follow_runner_turn(conversation, poll_s=0.02)
    assert (await _next(elsewhere))["event"] == "response.created"
    assert [json_delta(await _next(elsewhere)) for _ in range(2)] == ["Hel", "lo "]

    assert (await _delta(runner_http, offer, 1, 3, "there")).status_code == 200
    answered = await _result(runner_http, offer, 1, text="Hello there", turns=1, tool_calls=0)
    assert answered.status_code == 200 and answered.json()["status"] == "recorded", answered.text
    last = await _final(run)
    assert last["event"] == "response.completed" and last["output_text"] == "Hello there"
    assert last["model"] == (await _record(conversation)).model
    rest = [e async for e in elsewhere]
    assert rest[-1]["event"] == "response.completed" and _data(rest[-1])["output_text"] == "Hello there"
    sent = [json_delta(e) async for e in sender if e["event"].endswith(".delta")]
    assert sent == ["there"], "the rest of the answer, once, whether the journal still held its delta or not"

    record = await _record(conversation)
    assert [m["content"] for m in record.messages if m["role"] in ("user", "assistant")] == [
        "Hello there",
        "Hello there",
    ]
    assert record.turns == 1 and record.responses == 1 and record.turn_lease_until is None
    assert record.title == "Hello there" and "runner_turn" not in (record.context or {})
    assert await _journal(conversation, "turn.delta") == [], "pruned at the answer"
    lines = await _ledger()
    assert [(c.kind, c.cost_usd, c.session_id) for c in lines] == [("subscription", 0.0, conversation)]
    assert lines[0].model.endswith("(subscription)") and lines[0].tokens_in == lines[0].tokens_out == 0
    assert gateway_asked == [] and upstream.gateway.keys == {} and upstream.urls == []
    assert await _key_rows() == [], "no key, no reservation"

    again = await _result(runner_http, offer, 1, text="twice")
    assert again.status_code == 409 and again.json()["code"] == "lease_lost"
    assert (await _delta(runner_http, offer, 1, 4, "late")).status_code == 409
    assert len(await _ledger()) == 1 and len((await _record(conversation)).messages) == len(record.messages)


def json_delta(event: dict[str, str]) -> str:
    return str(_data(event)["delta"])


async def test_a_hosted_deployment_offers_a_turn_at_the_runner_s_run_door_never_at_the_cluster_s_address(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """S89-89 (ADR 0262 §12): on a hosted deployment the platform's pods call the cluster's own address
    (`TRANIBOR_INTERNAL_API_URL`), which no laptop is told. A turn placed on a person's runner names the run
    door of `TRANIBOR_RUNNER_API_URL` instead, and is answered there; without that setting the same turn is
    not offered (`no_run_door`), as before."""
    from tranibor_api.config import get_settings
    from tranibor_api.services import runner_turns
    from tranibor_api.services.turn_follow import start_turn

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    settings = get_settings()
    monkeypatch.setattr(settings, "internal_api_url", "http://tranibor-api:8000")
    monkeypatch.setattr(settings, "run_door_hosts", ["runs.northwind.example"])
    assert runner_turns.api_url() == "http://tranibor-api:8000/api/v1/internal"
    unoffered = await _final(start_turn(await _principal(admin), conversation, "Hello there"))
    assert unoffered["event"] == "response.failed" and "no run door" in str(unoffered), unoffered

    monkeypatch.setattr(settings, "runner_api_url", "https://runs.northwind.example/")
    assert runner_turns.api_url() == "https://runs.northwind.example/api/v1/internal"
    run = start_turn(await _principal(admin), conversation, "Hello there")
    (offer,) = await _claimed(daemon, client)
    assert offer["api_url"] == "https://runs.northwind.example/api/v1/internal"
    answered = await _result(runner_http, offer, 1, text="Hello", turns=1, tool_calls=0)
    assert answered.status_code == 200, answered.text
    assert (await _final(run))["event"] == "response.completed"


async def test_the_next_turn_is_told_the_history_the_first_one_booked(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """Turn 2 is its own offer, under its own token, and reads the exchange of turn 1 as the platform keeps
    it (the person's words and the answer, never the instructions' system message twice)."""
    from tranibor_api.services.turn_follow import start_turn

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    principal = await _principal(admin)
    first = start_turn(principal, conversation, "One")
    (one,) = await _claimed(daemon, client)
    assert (await _result(runner_http, one, 1, text="Uno")).status_code == 200
    assert (await _final(first))["event"] == "response.completed"

    second = start_turn(principal, conversation, "Two")
    (two,) = await _claimed(daemon, client)
    assert two["id"] == f"turn-{conversation}-2" and two["run_token"] != one["run_token"]
    turn = (await _read(runner_http, two)).json()
    assert (turn["number"], turn["input"], turn["answered_turns"]) == (2, "Two", 1)
    assert [(m["role"], m["text"]) for m in turn["history"]] == [("user", "One"), ("assistant", "Uno")]
    assert turn["instructions"], "the agent's instructions, rendered"
    stale = await _read(runner_http, one)
    assert stale.status_code == 409 and stale.json()["code"] == "lease_lost", "turn 1's token speaks no more"
    assert (await _result(runner_http, two, 2, text="Dos")).status_code == 200
    assert (await _final(second))["output_text"] == "Dos"


@pytest.mark.parametrize("runner", ["none", "offline"])
async def test_a_turn_nobody_claims_fails_runner_offline_and_keeps_the_history(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner: str,
) -> None:
    """No runner at all, or a runner no machine of which takes the offer within its bound: the turn fails
    `runner_offline` (the response says so, the offer is `expired`), the person's message is not kept, the
    lease is let go, nothing is booked, and nobody ever asked a gateway."""
    from tranibor_api.services.turn_follow import start_turn

    from .kits import outpost_runs as runs_kit

    if runner == "offline":
        await _agent(client)
        await runs_kit.runner_daemon(client)
        await seeded_personal_space(admin)
        was = _personal(monkeypatch)
        conversation = await _open("northwind", admin)
        _left(monkeypatch, was)
    else:
        await _agent(client)
        await _space(admin)
        await _runner_policy(placement="required")
        conversation = await _open("northwind", admin)
    run = start_turn(await _principal(admin), conversation, "Anyone there?")
    if runner == "offline":
        import asyncio
        from datetime import timedelta

        from tranibor_api.services import outpost_runs
        from tranibor_core import utcnow

        owner = (await _record(conversation)).user_id
        for _ in range(300):  # the offer exists once the request placed it
            try:
                await runs_kit.offer_row(f"turn-{conversation}-1", owner)
                break
            except AssertionError:
                await asyncio.sleep(0.02)
        # Its queue bound is frozen at the placement (a trigger says so): time is what passes.
        monkeypatch.setattr(outpost_runs, "utcnow", lambda: utcnow() + timedelta(minutes=5))
    last = await _final(run)
    assert last["event"] == "response.failed" and last["error"]["code"] == "runner_offline", last
    assert "/me/runners" in last["error"]["message"] or "minute" in last["error"]["message"]
    record = await _record(conversation)
    assert record.messages is None or [m for m in record.messages if m["role"] != "system"] == []
    assert record.turn_lease_until is None and record.turns == 1
    assert await _ledger() == [] and await _key_rows() == []
    assert await _journal(conversation, "turn.delta") == []
    if runner == "offline":
        row = await runs_kit.offer_row(f"turn-{conversation}-1", record.user_id)
        assert row.state == "expired"


async def test_a_lapsed_lease_fails_runner_lost_and_the_late_answer_books_nothing(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """The machine claimed the offer, posted a delta, then stopped polling: its lease lapses and the turn
    fails `runner_lost`; the half answer is pruned and not kept; the answer the machine posts later, with a
    token that has not expired, is `lease_lost` and books no history and no ledger line."""
    from datetime import timedelta

    from tranibor_api.services.turn_follow import start_turn
    from tranibor_core import utcnow

    from .kits import outpost_runs as runs_kit

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Long one")
    (offer,) = await _claimed(daemon, client)
    assert (await _delta(runner_http, offer, 1, 1, "half an ans")).status_code == 200
    owner = (await _record(conversation)).user_id
    await runs_kit.change_offer(offer["id"], owner, lease_until=utcnow() - timedelta(seconds=1))

    last = await _final(run)
    assert last["event"] == "response.failed" and last["error"]["code"] == "runner_lost", last
    record = await _record(conversation)
    assert [m for m in record.messages or [] if m["role"] != "system"] == []
    assert record.turn_lease_until is None
    assert await _journal(conversation, "turn.delta") == []
    late = await _result(runner_http, offer, 1, text="half an answer, finished")
    assert late.status_code == 409 and late.json()["code"] == "lease_lost"
    assert (await _delta(runner_http, offer, 1, 2, "x")).status_code == 409
    assert await _ledger() == []
    assert [m for m in (await _record(conversation)).messages or [] if m["role"] != "system"] == []


async def test_a_cancel_withdraws_the_offer_and_the_machine_is_told_to_stop(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """The person stops the turn: the offer is withdrawn, the machine that runs it finds it in `cancel_runs`
    at its next poll, the turn ends `cancelled` and is not kept, and the machine's late answer is refused."""
    from tranibor_api.services.conversation_turns import cancel_turn
    from tranibor_api.services.turn_follow import start_turn

    from .kits import outpost_runs as runs_kit

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Stop me")
    (offer,) = await _claimed(daemon, client)
    assert (await _delta(runner_http, offer, 1, 1, "partly")).status_code == 200
    assert await cancel_turn(conversation)
    # The turn ends first: on a loaded runner the poll could otherwise come before the cancel is written.
    last = await _final(run)
    assert last["event"] == "response.failed" and last["error"]["code"] == "cancelled", last

    told = await runs_kit.handed(daemon, client, runs_running=[offer["id"]])
    assert offer["id"] in told["cancel_runs"], "the daemon stops its child"
    record = await _record(conversation)
    assert record.turn_lease_until is None
    # The half answer is not kept; the person's message is, with the platform's note of the stop.
    assert [
        (m["role"], m["content"])
        for m in record.messages or []
        if m["role"] != "system" or "stopped" in m["content"]
    ] == [
        ("user", "Stop me"),
        ("system", "Note: Turn 1 was stopped before its answer."),
    ]
    assert (await _result(runner_http, offer, 1, text="too late")).status_code == 409
    assert await _journal(conversation, "turn.delta") == []
    assert "turn.cancelled" in await _events(conversation)


async def test_a_turn_that_failed_on_the_runner_says_why_and_is_not_kept_but_is_booked_at_zero(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """The CLI was signed out: the runner's result says `subscription_unauthorized`; the response carries that
    reason and its words, the person's message is not kept, the conversation is free again, and the line at 0
    is booked (the vendor was reached)."""
    from tranibor_api.services.turn_follow import start_turn

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Hi")
    (offer,) = await _claimed(daemon, client)
    posted = await _result(
        runner_http,
        offer,
        1,
        status="subscription_unauthorized",
        error="Claude is signed out on this machine: run `tranibor-outpost personal login claude`",
    )
    assert posted.status_code == 200, posted.text
    last = await _final(run)
    assert last["event"] == "response.failed"
    assert last["error"]["code"] == "subscription_unauthorized" and "login claude" in last["error"]["message"]
    record = await _record(conversation)
    assert [m for m in record.messages or [] if m["role"] != "system"] == []
    assert record.turn_lease_until is None and record.responses == 1
    assert [c.kind for c in await _ledger()] == ["subscription"]


async def test_the_turn_routes_take_a_turn_token_for_its_conversation_only(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """Another conversation's turn token and no token at all are refused on the three routes the contract
    gives a runner, a turn nobody serves is `lease_lost`, and a pod's token streams no turn."""
    from tranibor_api.security import mint_run_token

    _, conversation = await _on_a_runner(client, admin, monkeypatch)

    def token(subject: str) -> dict[str, str]:
        minted = mint_run_token(
            subject, project_slug="personal", work_item_key=f"conversation:{conversation}", ttl_minutes=5
        )
        return {"Authorization": f"Bearer {minted}"}

    turn_id = f"turn-{conversation}-1"
    for method, path, body in (
        ("GET", "turns/next", None),
        ("POST", f"turns/{turn_id}/deltas", {"chunks": [{"n": 1, "text": "x"}]}),
        ("POST", f"turns/{turn_id}", {"status": "answered", "text": "x"}),
    ):
        url = f"{INTERNAL}/{conversation}/{path}"
        for subject in ("turn-someone-else-1", f"turn-{conversation}-2"):
            refused = await runner_http.request(method, url, json=body, headers=token(subject))
            assert refused.status_code in (403, 409), (method, path, subject, refused.text)
        other = await runner_http.request(method, url, json=body, headers=token("turn-someone-else-1"))
        assert other.status_code == 403, "another conversation's turn token"
        nobody = await runner_http.request(method, url, json=body)
        assert nobody.status_code == 401
        idle = await runner_http.request(method, url, json=body, headers=token(turn_id))
        assert idle.status_code == 409 and idle.json()["code"] == "lease_lost", "no turn is running"
    # A pod's token streams no turn, and posts no runner's result.
    pod = await runner_http.post(
        f"{INTERNAL}/{conversation}/turns/{turn_id}/deltas",
        json={"chunks": [{"n": 1, "text": "x"}]},
        headers=token(f"session-{conversation}"),
    )
    assert pod.status_code == 403, pod.text


async def test_the_events_route_follows_a_runner_turn_from_the_journal_on_another_replica(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """The turn runs where this process does not remember it (`run_of` finds none): the events route no longer
    answers `turn_on_another_replica` for a runner's turn, it follows the journal and ends with the answer."""
    import asyncio

    from tranibor_api.services import turn_follow

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = turn_follow.start_turn(await _principal(admin), conversation, "Over there")
    (offer,) = await _claimed(daemon, client)
    assert (await _delta(runner_http, offer, 1, 1, "far ")).status_code == 200
    turn_follow._RUNS.clear()  # another replica holds the request that waits
    # The answer prunes the deltas: it is posted once the follower has read the first, however long
    # its request takes to get there.
    has_read = asyncio.Event()
    read_journal = turn_follow._runner_turn_state

    async def seen(followed: str) -> tuple[list[tuple[int, str]], bool]:
        deltas, running = await read_journal(followed)
        if deltas:
            has_read.set()
        return deltas, running

    monkeypatch.setattr(turn_follow, "_runner_turn_state", seen)
    attached = asyncio.ensure_future(client.get(f"{ME}/{conversation}/events"))
    await asyncio.wait_for(has_read.wait(), timeout=30)
    assert (await _delta(runner_http, offer, 1, 2, "away")).status_code == 200
    assert (await _result(runner_http, offer, 1, text="far away")).status_code == 200
    answer = await asyncio.wait_for(attached, timeout=15)
    assert answer.status_code == 200, answer.text
    from .test_conversation_follow import _events as parsed

    events = parsed(answer.text)
    assert events[0][1] == "response.created"
    assert [e[2]["delta"] for e in events if e[1].endswith(".delta")][:1] == ["far "]
    assert events[-1][1] == "response.completed" and events[-1][2]["output_text"] == "far away"
    await asyncio.wait_for(asyncio.shield(run.task), timeout=15)  # type: ignore[arg-type]


async def test_deltas_come_in_numbered_batches_a_retry_changes_nothing_and_a_hole_is_refused(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """`postAgentSessionTurnDeltas` as the contract says it: a batch is journaled in order and `last_n` says
    where the journal is; a batch posted again (or overlapping) changes nothing and answers the same `last_n`;
    a number that leaves a hole after `last_n` is 409 `delta_out_of_order` and none of that batch is kept."""
    from tranibor_api.services.turn_follow import start_turn

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Batches")
    (offer,) = await _claimed(daemon, client)

    first = await _deltas(runner_http, offer, (1, "a "), (2, "b "), (3, "c "))
    assert first.status_code == 200 and first.json() == {"last_n": 3}, first.text
    again = await _deltas(runner_http, offer, (2, "b "), (3, "c "), (4, "d"))
    assert again.json() == {"last_n": 4}, "the overlap is a retry, only the new one is journaled"
    assert (await _deltas(runner_http, offer, (1, "a "))).json() == {"last_n": 4}
    assert [(d["n"], d["text"]) for d in await _journal(conversation, "turn.delta")] == [
        (1, "a "),
        (2, "b "),
        (3, "c "),
        (4, "d"),
    ]
    hole = await _deltas(runner_http, offer, (5, "e"), (7, "g"))
    assert hole.status_code == 409 and hole.json()["code"] == "delta_out_of_order", hole.text
    assert (await _deltas(runner_http, offer, (5, "e"))).json() == {"last_n": 5}, (
        "nothing of the refused batch"
    )
    too_many = await runner_http.post(
        f"{INTERNAL}/{conversation}/turns/{offer['turn_id']}/deltas",
        json={"chunks": [{"n": n, "text": "x"} for n in range(6, 71)]},
        headers=_bearer(offer),
    )
    assert too_many.status_code == 422, "at most 64 chunks of 8192 characters a batch"
    assert (await _result(runner_http, offer, 1, text="a b c de")).status_code == 200
    assert (await _final(run))["output_text"] == "a b c de"
    assert (await _deltas(runner_http, offer, (6, "late"))).status_code == 409


async def _alter_row(conversation: str, **changes: Any) -> None:
    """Changes the conversation's row from outside the turn, as another process would."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, conversation)
        assert row is not None
        for key, value in changes.items():
            setattr(row, key, value)


async def test_an_answer_with_no_text_is_a_failed_turn_and_keeps_no_history(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """A runner that says `answered` with a blank text did not answer: the response is failed
    `agent_error`, the person's message is not kept (no user message left without a reply)."""
    from tranibor_api.services.turn_follow import start_turn

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Say something")
    (offer,) = await _claimed(daemon, client)
    assert (await _result(runner_http, offer, 1, text="  \n")).status_code == 200
    last = await _final(run)
    assert last["event"] == "response.failed" and last["error"]["code"] == "agent_error", last
    assert "no text" in last["error"]["message"]
    record = await _record(conversation)
    assert [m for m in record.messages or [] if m["role"] != "system"] == []
    assert record.turn_lease_until is None


async def test_a_lease_lapsed_on_the_row_alone_refuses_the_deltas_and_the_answer(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """The row's lease is in the past while the turn is not ended (the offer is still claimed): a delta and
    the answer are 409 `lease_lost` and book nothing; the turn then ends failed instead of hanging."""
    from datetime import timedelta

    from tranibor_api.services.conversation_turns import cancel_turn
    from tranibor_api.services.turn_follow import start_turn
    from tranibor_core import utcnow

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Lapsing")
    (offer,) = await _claimed(daemon, client)
    assert (await _delta(runner_http, offer, 1, 1, "ok")).status_code == 200
    await _alter_row(conversation, turn_lease_until=utcnow() - timedelta(seconds=5))

    refused = await _delta(runner_http, offer, 1, 2, "late")
    assert refused.status_code == 409 and refused.json()["code"] == "lease_lost", refused.text
    refused = await _result(runner_http, offer, 1, text="too late")
    assert refused.status_code == 409 and refused.json()["code"] == "lease_lost", refused.text
    assert await _ledger() == []
    assert [m for m in (await _record(conversation)).messages or [] if m["role"] != "system"] == []
    assert await cancel_turn(conversation)
    last = await _final(run)
    assert last["event"] == "response.failed", last


async def test_a_cancel_that_lands_inside_a_statement_of_the_offers_look_leaves_no_lock_behind(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """The turn is cancelled while the look at its offer runs a statement (that look writes: it lapses a
    lease, closes a lost run). The look runs to its end first, as the look at the row does: the offer is
    withdrawn and the turn ends failed, where a lock left behind refused both (`database is locked` on
    SQLite, nightly run 47805916167)."""
    import asyncio

    from sqlalchemy import text
    from tranibor_api.services import outpost_runs
    from tranibor_api.services.conversation_turns import cancel_turn
    from tranibor_api.services.turn_follow import start_turn

    from .kits import outpost_runs as runs_kit

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Cancelled mid-statement")
    (offer,) = await _claimed(daemon, client)
    assert (await _delta(runner_http, offer, 1, 1, "ok")).status_code == 200
    inside = asyncio.Event()
    lapse = outpost_runs.lapse

    async def lapse_then_a_long_statement(session: Any, *args: Any, **kwargs: Any) -> Any:
        lapsed = await lapse(session, *args, **kwargs)
        inside.set()  # the cancel lands while the statement below runs
        await session.execute(
            text(
                "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 3000000)"
                " SELECT count(*) FROM n"
            )
        )
        return lapsed

    monkeypatch.setattr(outpost_runs, "lapse", lapse_then_a_long_statement)
    await asyncio.wait_for(inside.wait(), timeout=5)
    monkeypatch.setattr(outpost_runs, "lapse", lapse)
    await asyncio.sleep(0.2)  # the statement runs (about 0.7 s)
    assert await cancel_turn(conversation)
    last = await _final(run)
    assert last["event"] == "response.failed" and last["error"]["code"] == "cancelled", last
    told = await runs_kit.handed(daemon, client, runs_running=[offer["id"]])
    assert offer["id"] in told["cancel_runs"], "the offer was withdrawn"
    assert (await _record(conversation)).turn_lease_until is None, "the conversation is let go"


async def test_a_turn_whose_pending_record_was_removed_from_outside_ends_failed_not_in_a_500(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """Another process clears the turn's pending record and lease while the turn waits, then the machine's
    offer is lost: nothing holds a result for the waiting request, which ends the turn `lease_lost` (no
    assertion error, no pending record left behind)."""
    from datetime import timedelta

    from tranibor_api.services import runner_turns
    from tranibor_api.services.turn_follow import start_turn
    from tranibor_core import utcnow

    from .kits import outpost_runs as runs_kit

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    run = start_turn(await _principal(admin), conversation, "Vanishing")
    (offer,) = await _claimed(daemon, client)
    record = await _record(conversation)
    await _alter_row(conversation, context={}, turn_lease_until=None)
    await runs_kit.change_offer(offer["id"], record.user_id, lease_until=utcnow() - timedelta(seconds=1))

    last = await _final(run)
    assert last["event"] == "response.failed" and last["error"]["code"] == "lease_lost", last
    assert runner_turns.PENDING not in ((await _record(conversation)).context or {})


@pytest.mark.parametrize(
    "change",
    ["other_turn", "row_moved_on", "answered", "no_lease", "lapsed", "no_pending"],
)
def test_serving_refuses_each_way_a_turn_can_be_over_on_its_own(change: str) -> None:
    """The check under the row's lock (the routes check the same before it, so a post never reaches it alone):
    each condition refuses by itself, with the others satisfied, so none is dead code."""
    from datetime import timedelta
    from types import SimpleNamespace

    from tranibor_api.services import runner_turns
    from tranibor_core import utcnow

    pending: dict[str, Any] = {"turn": 1, "message": "m"}
    row = SimpleNamespace(
        id="c",
        context={runner_turns.PENDING: pending},
        turns=1,
        turn_lease_until=utcnow() + timedelta(minutes=5),
    )
    assert runner_turns.serving(row, 1) is pending  # type: ignore[arg-type]
    if change == "other_turn":
        pending["turn"] = 2
    elif change == "row_moved_on":
        row.turns = 2
    elif change == "answered":
        pending["result"] = {}
    elif change == "no_lease":
        row.turn_lease_until = None
    elif change == "lapsed":
        row.turn_lease_until = utcnow() - timedelta(seconds=1)
    else:
        row.context = {}
    with pytest.raises(runner_turns.TurnOverError):
        runner_turns.serving(row, 1)  # type: ignore[arg-type]


async def test_the_runners_turn_keeps_what_its_message_mentions(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """S63-170: the history a runner's answer books keeps the mentions, as the gateway's turn does."""
    from tranibor_api.services.turn_follow import start_turn

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    named = [{"kind": "project", "ref": "billing-api", "title": "Billing"}]
    run = start_turn(await _principal(admin), conversation, "About it", mentions=named)
    (offer,) = await _claimed(daemon, client)
    await _read(runner_http, offer)
    assert (await _result(runner_http, offer, 1, text="Done.", turns=1, tool_calls=0)).status_code == 200
    assert (await _final(run))["event"] == "response.completed"
    asked = (await _record(conversation)).messages[-2]
    assert asked["role"] == "user" and asked["mentions"] == named


async def test_a_skill_a_message_names_goes_to_the_runner_with_it(
    runner_door: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    runner_http: AsyncClient,
) -> None:
    """S109-05: the turn a runner reads holds the named skill's instructions, as the platform's own call."""
    import asyncio

    from tranibor_api.db.models import Skill
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.discussion_files import SKILL_NOTE_OPENING

    daemon, conversation = await _on_a_runner(client, admin, monkeypatch)
    skill_md = "---\nname: habit\ndescription: d\n---\n\nThe ZEBRAQUOKKA step.\n"
    created = await client.post("/api/v1/orgs/northwind/skills", json={"files": {"SKILL.md": skill_md}})
    assert created.status_code == 201, created.text
    async with session_scope(orgs="*") as session:
        skill_id = (await session.execute(select(Skill.id).where(Skill.slug == "habit"))).scalar_one()
    named = [{"kind": "skill", "ref": skill_id}]
    sending = asyncio.create_task(
        client.post(
            f"/api/v1/me/conversations/{conversation}/messages", json={"input": "Do it", "mentions": named}
        )
    )
    (offer,) = await _claimed(daemon, client)
    turn = (await _read(runner_http, offer)).json()
    assert SKILL_NOTE_OPENING in turn["input"] and "The ZEBRAQUOKKA step." in turn["input"]
    assert (await _result(runner_http, offer, 1, text="Done", turns=1, tool_calls=0)).status_code == 200
    assert (await asyncio.wait_for(sending, timeout=30)).status_code == 200
    asked = (await _record(conversation)).messages[-2]
    assert asked["mentions"] == [{"kind": "skill", "ref": skill_id, "title": "habit", "version": 1}]
