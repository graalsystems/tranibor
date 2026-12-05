# SPDX-License-Identifier: Apache-2.0
"""A conversation records where its turns run, and on the personal runner it asks no gateway (S89-34,
ADR 0262 §11, ADR 0264 §10).

`agent_sessions.placement` is `platform` or `personal_runner`, written when the conversation opens and kept
for its whole life. In the personal posture it is `personal_runner` by default (ADR 0242 §8), and opening one
calls no gateway: its model is the provider's own id (ADR 0264 §3). A hosted, a voice or a JSON agent is
refused with the field that says so, never given to the platform; a row with no value reads as `platform`.

A conversation opens through the service (`open_conversation`), as `test_conversations.py` does. What its
turns do on a runner is S89-37's: here a turn of a runner-placed conversation is refused rather than run on
the gateway.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.errors import ApiError

from .kits.conversations import ME, _events, _open, _record, _say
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
    project: str | None = None, *, placement: str, credential: list[str] | None = None
) -> None:
    """The opener's personal space's policy, with `sandbox.personal_runner` written."""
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
        if current is not None:
            current.is_active = False
        session.add(
            PolicyDef(
                project_id=spaces[0].id,
                name=written.metadata.name,
                version=(current.version if current else 0) + 1,
                yaml="",
                json_doc=written.model_dump(mode="json", exclude_none=True),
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


async def test_a_turn_of_a_conversation_on_a_runner_is_never_run_on_the_gateway(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Any,  # noqa: F811
    gateway_asked: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Until S89-37 offers it to the runner, a turn is refused as what it is (409), and neither a key nor a
    reservation nor a model call is made: the conversation is not downgraded to the platform."""
    await _agent(client)
    was = _personal(monkeypatch)
    conversation = await _open("northwind", admin)
    _left(monkeypatch, was)
    upstream.model.say("never said")
    answer = await _say(client, conversation, "Hello")
    assert answer.status_code == 409, answer.text
    assert answer.json()["code"] == "runner_turn_not_served"
    assert gateway_asked == [] and upstream.gateway.keys == {} and upstream.urls == []
    assert (await _record(conversation)).turns == 0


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
    _personal(monkeypatch)
    ids = {}
    for slug, profile in (("tiered", "cheap"), ("tiered2", "strong")):
        ids[slug] = (await _record(await _open("northwind", admin, slug))).model
        expected = subscription_model_id(
            PLATFORM_PROFILES[profile].litellm_model, SubscriptionProvider.ANTHROPIC
        )
        assert ids[slug] == expected, (profile, ids[slug], expected)
    assert ids["tiered"] != ids["tiered2"]
