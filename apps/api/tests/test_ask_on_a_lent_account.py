"""A discussion answered on the AI account its person lent, in a runner of the platform (S89-97, ADR 0307).

Each turn decides for itself where it is answered. One on the account starts a workflow that names the
turn and carries no token; its pod is told what the platform's own loop tells its model, masked; its answer
is booked once, with its tokens and no money; a turn the account cannot answer is the gateway's, or fails in
words the console knows. The pod is played here by its posts; the runner's own side is
`test_serve_turn_on_the_platform`.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.services.conversation_steps import STEP
from tranibor_core import GatewayModel

from .agent_scopes_kit import add_member, as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.conversations import ME, _open, _record
from .kits.lent_subscriptions import (
    ADMIN,
    CAROL,
    SECOND,
    TOKEN,
    choose,
    ids_of,
    lend,
    lending,  # noqa: F401
    mine,
    sealed_store,  # noqa: F401
    switch_lending,
    withdraw,
)
from .kits.runner_turns import _final, _journal, _principal
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_hosted_sessions import _policy
from .test_agent_sessions import Upstream, _agent, _key_rows, _ledger, upstream  # noqa: F401
from .test_conversation_launches import AUDIENCE, _bound, _conversation
from .test_conversation_runner_tokens import runner_http  # noqa: F401

INTERNAL = "/api/v1/internal"
pytestmark = pytest.mark.usefixtures("admin", "sealed_store", "lending")
CLAUDE, OTHER = "platform/standard", "openai/gpt-5.5"
#: Made up, in the shape the gateway's detector masks.
LEAKED = "ghp_" + "Ab3" * 12  # gitleaks:allow


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.services import runner_turns

    monkeypatch.setattr(runner_turns, "POLL_S", 0.02)


@pytest.fixture
def temporal(app: Any) -> Any:
    from tranibor_api.temporal import get_temporal

    return get_temporal()


def _turns(temporal: Any) -> dict[str, dict[str, Any]]:
    return {id_: payload for id_, payload in temporal.started.items() if id_.startswith("lent-turn-")}


async def _discussion(client: AsyncClient, model: str = CLAUDE, **choice: Any) -> str:
    """The administrator lent their account, for their discussions too, and opened one on `model`."""
    assert (await lend(client)).status_code == 200
    chosen = await choose(client, **{"serves": "personal", "ask": True, **choice})
    assert chosen.status_code == 200, chosen.text
    await _agent(client)
    conversation = await _open("northwind", ADMIN)
    await _with_model(conversation, model)
    return conversation


async def _with_model(conversation: str, model: str) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.model = model


def _pod(conversation: str, number: int = 1) -> dict[str, str]:
    from tranibor_api.security import mint_run_token

    run_id = f"turn-{conversation}-{number}"
    token = mint_run_token(run_id, project_slug="x", work_item_key=run_id, ttl_minutes=5)
    return {"Authorization": f"Bearer {token}"}


async def _placed(temporal: Any, conversation: str, number: int = 1) -> dict[str, Any]:
    """The turn's workflow, once the turn asked for it."""
    for _ in range(300):
        if payload := _turns(temporal).get(f"lent-turn-{conversation}-{number}"):
            return payload
        await asyncio.sleep(0.02)
    raise AssertionError("no runner of the platform was asked for the turn")


async def _told(http: AsyncClient, conversation: str, number: int = 1) -> dict[str, Any]:
    url = f"{INTERNAL}/agent-sessions/{conversation}/turns/next"
    answer = await http.get(url, headers=_pod(conversation, number))
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def _post(http: AsyncClient, conversation: str, number: int = 1, deltas: Any = (), **body: Any) -> Any:
    """The pod's words, then its result."""
    url = f"{INTERNAL}/agent-sessions/{conversation}/turns/turn-{conversation}-{number}"
    headers = _pod(conversation, number)
    for n, text in enumerate(deltas, 1):
        sent = await http.post(f"{url}/deltas", json={"chunks": [{"n": n, "text": text}]}, headers=headers)
        assert sent.status_code == 200, sent.text
    return await http.post(url, json={"status": "answered", **body}, headers=headers)


def _start(principal: Any, conversation: str, text: str, **more: Any) -> Any:
    from tranibor_api.services.turn_follow import start_turn

    return start_turn(principal, conversation, text, **more)


USED = {"tokens_in": 1200, "tokens_out": 34, "tokens_cached": 900, "tokens_cache_write": 100}


async def test_a_turn_is_answered_on_the_account_with_its_tokens_and_no_gateway(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    conversation = await _discussion(client)
    assert (await mine(client)).json()["items"][0]["choice"]["ask"] is True
    run = _start(await _principal(ADMIN), conversation, "How many projects?")
    payload = await _placed(temporal, conversation)
    org_id, _ = await ids_of(ADMIN)
    assert set(payload) == {"conversation_id", "number", "org_id", "project_id"}, "never a token nor a text"
    assert (payload["conversation_id"], payload["number"], payload["org_id"]) == (conversation, 1, org_id)

    turn = await _told(runner_http, conversation)
    assert (turn["model"], turn["tools_on_demand"]) == ("claude-sonnet-5-5", True)
    assert turn["input"].endswith("How many projects?") and turn["instructions"]
    resets = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    answered = await _post(
        runner_http,
        conversation,
        deltas=["Three ", "projects."],
        text="Three projects.",
        turns=1,
        tool_calls=2,
        used=USED,
        windows={"seven_day": {"used": 0.4, "resets_at": resets}},
    )
    assert answered.status_code == 200, answered.text
    last = await _final(run)
    assert (last["event"], last["output_text"]) == ("response.completed", "Three projects.")

    assert upstream.urls == [] and upstream.gateway.keys == {} and await _key_rows() == []
    (line,) = await _ledger()
    assert (line.kind, line.backend, line.cost_usd) == ("subscription", "claude-code", 0.0)
    assert (line.tokens_in, line.tokens_out, line.tokens_cached) == (1200, 34, 900)
    (usage,) = await _journal(conversation, "turn.usage")
    assert (usage["credential"], usage["cost_usd"], usage["input_tokens"]) == ("subscription", None, 1200)
    assert (usage["provider_model"], usage["tool_calls"]) == ("claude-sonnet-5-5", 2)
    (ended,) = await _journal(conversation, "turn.ended")
    assert ended["placement"] == "lent_account"

    account = (await mine(client)).json()["items"][0]["usage"]
    assert (account["runs"], account["answers"]) == (0, 1)
    assert (account["tokens_in"], account["tokens_out"]) == (1200, 34)
    assert [(w["window"], w["used_percent"]) for w in account["windows"]] == [("seven_day", 40.0)]


async def test_the_token_is_opened_for_the_turn_s_pod_alone_and_is_nowhere_else(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import lent_turns

    conversation = await _discussion(client)
    run = _start(await _principal(ADMIN), conversation, "Hello")
    payload = await _placed(temporal, conversation)
    async with session_scope(orgs=ALL_ORGS) as session:
        opened = await lent_turns.opened(session, conversation, 1)
        assert opened is not None and opened.token == TOKEN and TOKEN not in repr(opened)
        assert await lent_turns.opened(session, conversation, 2) is None, "another turn"
    record = await _record(conversation)
    everywhere = [payload, record.context, record.messages, await _told(runner_http, conversation)]
    assert TOKEN not in json.dumps(everywhere, default=str)
    assert (await _post(runner_http, conversation, text="Hi")).status_code == 200
    assert (await _final(run))["event"] == "response.completed"
    async with session_scope(orgs=ALL_ORGS) as session:
        assert await lent_turns.opened(session, conversation, 1) is None, "answered: nothing to open"
        assert await lent_turns.end_silent(session, conversation, 1) is False
    assert TOKEN not in json.dumps(await _journal(conversation), default=str)


async def _write(**columns: Any) -> None:
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import ALL_ORGS, session_scope

    org_id, user_id = await ids_of(ADMIN)
    async with session_scope(orgs=ALL_ORGS) as session:
        row = (
            await session.execute(
                select(LentAccount).where(LentAccount.org_id == org_id, LentAccount.user_id == user_id)
            )
        ).scalar_one()
        for name, value in columns.items():
            setattr(row, name, value)


@pytest.mark.parametrize(
    "why",
    [
        "not-asked-for",
        "withdrawn",
        "operator-off",
        "another-vendor-s-model",
        "at-its-limit",
        "signed-out",
        "reserved",
        "personal-data-refused",
        "vendor-denied",
    ],
)
async def test_a_turn_the_account_does_not_answer_is_the_gateway_s(
    client: AsyncClient, temporal: Any, upstream: Upstream, monkeypatch: pytest.MonkeyPatch, why: str
) -> None:
    other = why == "another-vendor-s-model"
    rests = {"on_stop": "organisation"} if why in ("at-its-limit", "signed-out") else {}
    if other:
        upstream.gateway.models.append(GatewayModel(model_name=OTHER, litellm_model=OTHER, provider="openai"))
    conversation = await _discussion(client, model=OTHER if other else CLAUDE, **rests)
    now = datetime.now(UTC)
    full = {"at": now.isoformat()}
    full["windows"] = {"seven_day": {"used": 0.9, "resets_at": (now + timedelta(days=2)).isoformat()}}  # type: ignore[assignment]
    space = {"id": (await _record(conversation)).project_id}
    match why:
        case "not-asked-for":
            assert (await choose(client, serves="personal", ask=False)).status_code == 200
        case "withdrawn":
            assert (await withdraw(client)).status_code == 204
        case "operator-off":
            switch_lending(monkeypatch, False)
        case "at-its-limit":
            await _write(stopped_reason="subscription_limit", stopped_at=now)
        case "signed-out":
            await _write(stopped_reason="subscription_login_required", stopped_at=now)
        case "reserved":
            await _write(reserve_percent=20, plan_usage=full)
        case "personal-data-refused":
            await _policy(client, space, content={"pii": {"mode": "block", "types": ["email"]}})
        case "vendor-denied":
            await _policy(client, space, sandbox={"network": {"deny_domains": ["*.anthropic.com"]}})
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Hello"})
    assert said.status_code == 200 and said.json()["status"] == "completed", said.text
    assert _turns(temporal) == {} and upstream.urls, "the gateway answered"
    assert said.json()["usage"] is not None
    (usage,) = await _journal(conversation, "turn.usage")
    assert usage["credential"] is None and usage["cost_usd"] is not None


async def test_in_a_project_the_organisation_and_the_person_both_let_it_serve(
    client: AsyncClient, upstream: Upstream
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, Organization, Project
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.schemas.agents import AgentSpec
    from tranibor_api.services import lent_turns

    conversation = await _discussion(client)
    spec = AgentSpec.model_validate({"instructions": "Help.", "runtime": {"kind": "prompt"}})

    async def answers(switch: str | None, **choice: Any) -> bool:
        await _write(**choice)
        async with session_scope(orgs=ALL_ORGS) as session:
            record = await session.get(AgentSessionRecord, conversation)
            assert record is not None
            project = await session.get(Project, record.project_id)
            organisation = await session.get(Organization, record.org_id)
            assert project is not None and organisation is not None
            project.owner_user_id = None  # a project of the organisation's, for this read only
            organisation.settings = {**(organisation.settings or {}), "project_subscriptions": switch}
            found = await lent_turns.account_for(session, record, project, spec, images=False)
            await session.rollback()
            return found is not None

    assert await answers("unmasked_projects", serves="all") is True
    assert await answers(None, serves="all") is False, "the organisation keeps its projects out"
    assert await answers("unmasked_projects", serves="personal") is False, "the person did not choose it"


async def test_an_image_or_a_json_answer_is_the_gateway_s(client: AsyncClient, upstream: Upstream) -> None:
    from tranibor_api.db.models import AgentSessionRecord, Project
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.schemas.agents import AgentSpec
    from tranibor_api.services import lent_turns

    conversation = await _discussion(client)
    async with session_scope(orgs=ALL_ORGS) as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        project = await session.get(Project, record.project_id)
        assert project is not None
        spec = AgentSpec.model_validate({"instructions": "Help.", "runtime": {"kind": "prompt"}})
        assert await lent_turns.account_for(session, record, project, spec, images=False) is not None
        assert await lent_turns.account_for(session, record, project, spec, images=True) is None
        json_only = AgentSpec.model_validate(
            {"instructions": "Help.", "runtime": {"kind": "prompt", "response_format": "json_object"}}
        )
        assert await lent_turns.account_for(session, record, project, json_only, images=False) is None


async def test_the_gateway_s_own_name_for_a_claude_model_is_read_from_the_catalogue(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    from tranibor_api.db.models import ModelCatalogueRow
    from tranibor_api.db.session import ALL_ORGS, session_scope

    conversation = await _discussion(client)
    org_id, _ = await ids_of(ADMIN)
    async with session_scope(orgs=ALL_ORGS) as session:
        held = (
            await session.execute(
                select(ModelCatalogueRow).where(
                    ModelCatalogueRow.org_id == org_id, ModelCatalogueRow.model_name == "house-opus"
                )
            )
        ).scalar_one_or_none()
        assert held is None
        session.add(
            ModelCatalogueRow(
                org_id=org_id,
                model_name="house-opus",
                gateway_facts={"provider_model": "anthropic/claude-opus-5-5"},
            )
        )
    await _with_model(conversation, "house-opus")
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    assert (await _told(runner_http, conversation))["model"] == "claude-opus-5-5"
    await _post(runner_http, conversation, text="Hi")
    assert (await _final(run))["model"] == "house-opus", "the discussion's model keeps its name"


async def test_what_the_model_is_handed_and_what_it_says_are_masked(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    """The gateway masks a call's secrets and personal data; these calls cross no gateway."""
    conversation = await _discussion(client)
    space = {"id": (await _record(conversation)).project_id}
    await _policy(client, space, content={"pii": {"mode": "mask", "types": ["email"]}})
    principal = await _principal(ADMIN)
    run = _start(principal, conversation, f"My key is {LEAKED}, write to zoe@example.org")
    await _placed(temporal, conversation)
    first = await _told(runner_http, conversation)
    assert LEAKED not in json.dumps(first) and "zoe@example.org" not in json.dumps(first), first["input"]
    assert "My key is" in first["input"]
    await _post(runner_http, conversation, deltas=[f"Kept {LEAKED} ok"], text=f"Kept {LEAKED} ok")
    last = await _final(run)
    assert LEAKED not in json.dumps(run.events) and last["output_text"].startswith("Kept ")

    run = _start(principal, conversation, "And now?")
    await _placed(temporal, conversation, 2)
    second = await _told(runner_http, conversation, 2)
    assert [m["role"] for m in second["history"]] == ["user", "assistant"]
    assert LEAKED not in json.dumps(second) and "zoe@example.org" not in json.dumps(second)
    await _post(runner_http, conversation, 2, text="Nothing.")
    assert (await _final(run))["event"] == "response.completed"


async def test_what_its_tools_say_and_what_it_is_instructed_are_masked(
    client: AsyncClient,
    temporal: Any,
    upstream: Upstream,
    runner_http: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.agent_sessions import SessionToolAnswer
    from tranibor_api.services.conversation_toolset import TurnToolset

    async def answer(*_: Any, **__: Any) -> SessionToolAnswer:
        return SessionToolAnswer(text=f"found {LEAKED}")

    def announcements(_: Any) -> list[dict[str, Any]]:
        return [{"name": "read", "description": f"reads {LEAKED}", "inputSchema": {"type": "object"}}]

    monkeypatch.setattr(TurnToolset, "answer", answer)
    monkeypatch.setattr(TurnToolset, "announcements", announcements)
    monkeypatch.setattr(TurnToolset, "serves", lambda *_: True)
    conversation = await _discussion(client)
    async with session_scope(orgs=ALL_ORGS) as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.messages = [{"role": "system", "content": f"Mind {LEAKED} well."}]
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    told = (await _told(runner_http, conversation))["instructions"]
    assert "Mind " in told and LEAKED not in told
    base, headers = f"{INTERNAL}/agent-sessions/{conversation}", _pod(conversation)
    listed = (await runner_http.get(f"{base}/tools", headers=headers)).json()["tools"][0]["description"]
    assert listed.startswith("reads ") and LEAKED not in listed
    called = await runner_http.post(f"{base}/tools/read", json={"arguments": {}}, headers=headers)
    assert called.json()["text"].startswith("found ") and LEAKED not in called.text
    await _post(runner_http, conversation, text="Hi")
    await _final(run)


async def test_the_answers_counted_are_the_person_s_own_on_this_account(client: AsyncClient) -> None:
    from tranibor_api.db.models import CostLedger
    from tranibor_api.db.session import ALL_ORGS, session_scope

    await as_user(client, CAROL)
    await as_user(client, ADMIN)
    conversation = await _discussion(client)
    record = await _record(conversation)
    _, carol = await ids_of(CAROL)

    def line(**columns: Any) -> CostLedger:
        said = {
            "project_id": record.project_id,
            "org_id": record.org_id,
            "session_id": conversation,
            "user_id": record.user_id,
            "kind": "subscription",
            "provider": "anthropic",
            "backend": "claude-code",
            "tokens_in": 10,
            "ts": datetime.now(UTC),
        }
        return CostLedger(**{**said, **columns})

    async with session_scope(orgs=ALL_ORGS) as session:
        session.add_all([line(), line(user_id=carol), line(backend="prompt")])
    usage = (await mine(client)).json()["items"][0]["usage"]
    assert (usage["answers"], usage["tokens_in"]) == (1, 10), "not a teammate's, nor one at her own machine"


async def test_a_message_replaced_is_replaced_once_when_the_gateway_takes_it_up(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    conversation = await _discussion(client, on_stop="organisation")
    principal = await _principal(ADMIN)
    for number, text in enumerate(("one", "two"), 1):
        run = _start(principal, conversation, text)
        await _placed(temporal, conversation, number)
        await _post(runner_http, conversation, number, text="Said.")
        await _final(run)
    run = _start(principal, conversation, "two, better put", replace_last=True)
    await _placed(temporal, conversation, 3)
    await _post(runner_http, conversation, 3, status="subscription_limited", error="resets 8pm")
    assert (await _final(run))["event"] == "response.completed" and upstream.urls
    said = [m["content"] for m in (await _record(conversation)).messages if m["role"] == "user"]
    assert said == ["one", "two, better put"]


@pytest.mark.parametrize(
    ("status", "code", "stopped"),
    [
        ("subscription_limited", "lent_account_limited", "subscription_limit"),
        ("subscription_unauthorized", "lent_account_signed_out", "subscription_login_required"),
        ("failed", "lent_account_failed", None),
    ],
)
async def test_an_account_that_stops_the_turn_says_so_and_rests(
    client: AsyncClient,
    temporal: Any,
    upstream: Upstream,
    runner_http: AsyncClient,
    status: str,
    code: str,
    stopped: str | None,
) -> None:
    conversation = await _discussion(client)  # `on_stop: ask`, the person is asked
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    assert (await _post(runner_http, conversation, status=status, error="no more")).status_code == 200
    last = await _final(run)
    assert (last["event"], last["error"]["code"]) == ("response.failed", code)
    assert upstream.urls == [], "never the organisation's money without their word"
    held = (await mine(client)).json()["items"][0]["stopped"]
    assert (held or {}).get("reason") == stopped
    assert [m for m in (await _record(conversation)).messages if m["role"] == "user"] == []


@pytest.mark.parametrize("shown", [False, True], ids=["nothing-shown", "words-shown"])
async def test_the_gateway_takes_the_message_up_when_chosen_and_nothing_was_shown(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient, shown: bool
) -> None:
    conversation = await _discussion(client, on_stop="organisation")
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    if shown:
        url = f"{INTERNAL}/agent-sessions/{conversation}/turns/turn-{conversation}-1/deltas"
        sent = await runner_http.post(
            url, json={"chunks": [{"n": 1, "text": "Well"}]}, headers=_pod(conversation)
        )
        assert sent.status_code == 200
        for _ in range(300):
            if any(name.endswith(".delta") for name, _ in run.events):
                break
            await asyncio.sleep(0.02)
    await _post(runner_http, conversation, status="subscription_limited", error="resets 8pm")
    last = await _final(run)
    if shown:
        assert (last["event"], upstream.urls) == ("response.failed", [])
        return
    assert last["event"] == "response.completed" and upstream.urls
    said = [m["content"] for m in (await _record(conversation)).messages if m["role"] == "user"]
    assert said == ["Hello"], "once"


async def _called(conversation: str) -> None:
    """The turn was served a tool's call, by another request than its person's."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.turn_calls_served = 1


async def test_a_turn_that_called_a_tool_is_not_played_again(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    conversation = await _discussion(client, on_stop="organisation")
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    await _called(conversation)
    await _post(runner_http, conversation, status="subscription_limited", error="resets 8pm")
    assert ((await _final(run))["event"], upstream.urls) == ("response.failed", []), (
        "an effect is not repeated"
    )


async def test_a_turn_whose_runner_cannot_start_or_never_comes_fails_in_words(
    client: AsyncClient, temporal: Any, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import lent_turns

    conversation = await _discussion(client)
    principal = await _principal(ADMIN)
    monkeypatch.setattr(lent_turns, "START", timedelta(seconds=0.1))
    never = await _final(_start(principal, conversation, "Hello"))
    assert never["error"]["code"] == "lent_account_failed" and "within" in never["error"]["message"]

    async def down(*_: Any) -> str:
        raise RuntimeError("no Temporal")

    monkeypatch.setattr(temporal, "start_lent_turn", down)
    refused = await _final(_start(principal, conversation, "Hello again"))
    assert refused["error"]["code"] == "lent_account_failed"
    assert (await _record(conversation)).turn_lease_until is None, "the discussion is free again"


async def test_a_turn_taken_is_waited_for_past_the_start(
    client: AsyncClient,
    temporal: Any,
    upstream: Upstream,
    runner_http: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import lent_turns

    conversation = await _discussion(client)
    # The start's clock is the test's: however slow the machine, it passes only once the pod took the turn.
    now = 0.0
    monkeypatch.setattr(lent_turns, "time", SimpleNamespace(monotonic=lambda: now))
    looked_late = asyncio.Event()
    gone = lent_turns.PlatformRunner.gone

    async def seen(self: Any, session: Any) -> tuple[str, str] | None:
        said = await gone(self, session)
        if now > lent_turns.START.total_seconds():
            looked_late.set()
        return said

    monkeypatch.setattr(lent_turns.PlatformRunner, "gone", seen)
    run = _start(await _principal(ADMIN), conversation, "Think long")
    await _placed(temporal, conversation)
    await _told(runner_http, conversation)
    now = lent_turns.START.total_seconds() + 1
    await asyncio.wait_for(looked_late.wait(), 30)
    assert (await _post(runner_http, conversation, text="Done")).status_code == 200
    assert (await _final(run))["event"] == "response.completed"


async def test_the_worker_closes_a_turn_its_pod_left_without_a_word(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import lent_turns

    conversation = await _discussion(client)
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    async with session_scope(orgs=ALL_ORGS) as session:
        assert await lent_turns.running(session, conversation, 1) is True
        assert await lent_turns.end_silent(session, conversation, 1) is True
    assert (await _final(run))["error"]["code"] == "lent_account_failed"
    late = await _post(runner_http, conversation, text="too late")
    assert late.status_code == 409 and late.json()["code"] == "lease_lost"


async def test_the_pod_reaches_its_vendor_s_hosts_and_nothing_else(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    conversation = await _discussion(client)
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    url, headers = f"{INTERNAL}/runs/turn-{conversation}-1/network", _pod(conversation)
    network = await runner_http.get(url, headers=headers)
    assert network.status_code == 200, network.text
    assert "api.anthropic.com" in network.json()["allow"] and network.json()["listed"] is True
    assert all("anthropic" in host or "claude" in host for host in network.json()["allow"])
    other = await runner_http.get(url, headers=_pod(conversation, 2))
    assert other.status_code in (401, 403)
    await _post(runner_http, conversation, text="Hi")
    await _final(run)
    assert (await runner_http.get(url, headers=headers)).status_code == 404, "the turn is over"


async def test_another_person_s_discussion_never_uses_the_account(
    client: AsyncClient, temporal: Any, upstream: Upstream
) -> None:
    await _discussion(client, serves="all")
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    conversation = await _open("northwind", CAROL)
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Hello"})
    assert said.status_code == 200 and said.json()["status"] == "completed", said.text
    assert _turns(temporal) == {} and upstream.urls


async def test_a_token_replaced_meanwhile_learns_nothing_of_the_turn_before(
    client: AsyncClient, temporal: Any, upstream: Upstream, runner_http: AsyncClient
) -> None:
    conversation = await _discussion(client)
    run = _start(await _principal(ADMIN), conversation, "Hello")
    await _placed(temporal, conversation)
    await asyncio.sleep(0.02)
    assert (await lend(client, SECOND)).status_code == 200
    await _post(runner_http, conversation, status="subscription_limited", error="old plan")
    await _final(run)
    assert (await mine(client)).json()["items"][0]["stopped"] is None


@pytest.mark.usefixtures("synthetic_installation")
async def test_the_pod_s_calls_are_shown_as_the_platform_s_own_are(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    temporal: Any,
    upstream: Upstream,
    runner_http: AsyncClient,
) -> None:
    await _bound(client, project, offline)
    conversation = await _conversation()
    await _with_model(conversation, CLAUDE)
    assert (await lend(client)).status_code == 200
    assert (await choose(client, ask=True, serves="all")).status_code == 200
    opened = await client.patch("/api/v1/orgs/northwind", json={"project_subscriptions": "unmasked_projects"})
    assert opened.status_code == 200, opened.text
    member = replace(await _principal(ADMIN), groups=[AUDIENCE])
    run = _start(member, conversation, "Where is it?", events=["steps"])
    await _placed(temporal, conversation)
    base, headers = f"{INTERNAL}/agent-sessions/{conversation}", _pod(conversation)
    listed = await runner_http.get(f"{base}/tools", headers=headers)
    assert "launch_status" in {t["name"] for t in listed.json()["tools"]}, listed.text
    for _ in range(2):
        called = await runner_http.post(
            f"{base}/tools/launch_status", json={"arguments": {}}, headers=headers
        )
        assert called.status_code == 200, called.text
    assert (await _post(runner_http, conversation, text="There.")).status_code == 200
    assert (await _final(run))["event"] == "response.completed"
    steps = await _journal(conversation, "turn.step")
    assert len({s["id"] for s in steps}) == 2, "two calls, two steps, numbered across requests"
    assert await _journal(conversation, "turn.shown") == [], "pruned with the deltas"
    seen = [name for name, _ in run.events if name == STEP]
    assert len(seen) == 4, "its person sees each step begin and end"


@pytest.mark.usefixtures("synthetic_installation")
async def test_the_model_is_told_what_the_organisation_s_is(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    temporal: Any,
    upstream: Upstream,
    runner_http: AsyncClient,
) -> None:
    """The same rules, the same memory, the same tools: only who answers changes."""
    await _bound(client, project, offline)
    member = replace(await _principal(ADMIN), groups=[AUDIENCE])
    at_the_gateway = await _conversation()
    await _final(_start(member, at_the_gateway, "Where is it?"))
    (_, sent) = upstream.model.requests[0]
    systems = [str(m["content"]) for m in sent["messages"] if m["role"] == "system"]
    assert systems, sent["messages"]

    assert (await lend(client)).status_code == 200
    assert (await choose(client, ask=True, serves="all")).status_code == 200
    await client.patch("/api/v1/orgs/northwind", json={"project_subscriptions": "unmasked_projects"})
    conversation = await _conversation()
    run = _start(member, conversation, "Where is it?")
    await _placed(temporal, conversation)
    turn = await _told(runner_http, conversation)
    assert turn["instructions"] == "\n\n".join(systems)
    assert turn["input"] == next(m["content"] for m in sent["messages"] if m["role"] == "user")
    base, headers = f"{INTERNAL}/agent-sessions/{conversation}", _pod(conversation)
    offered = {t["name"] for t in (await runner_http.get(f"{base}/tools", headers=headers)).json()["tools"]}
    assert {t["function"]["name"] for t in sent["tools"]} <= offered
    await _post(runner_http, conversation, text="There.")
    await _final(run)
