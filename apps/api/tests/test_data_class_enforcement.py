"""A model answers to the data its agent can reach, wherever a model is accepted (S106-13, ADR 0351 §8).

For each call site of `model_refusal` of the API (an agent session, a code session, a conversation: opening,
choosing a model, each turn) and each mode:

- `off`: accepted, no event, and the catalogue is not even read;
- `report`: accepted, the event `tranibor.security.data_class_checked` says `would_refuse`;
- `enforce`: refused with the sentence, the event says `refused`, and no key was minted.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.errors import ApiError

from .kits.code_sessions import open_session, served, turn_on  # noqa: F401
from .kits.conversations import ME, _open, _say
from .kits.data_reach import (
    ATTESTED,
    agent,
    attest,
    checks,
    classify,
    connect,
    floor,
    policy,
    vendor,  # noqa: F401
)
from .test_agent_sessions import RESPONSES, Upstream, upstream  # noqa: F401

#: Keeps nothing, but only says so itself: fit for `internal`, not for `secret` (default rules).
DECLARED = {"retention_days": 0, "assurance": "declared", "hosting": "vendor"}
MODEL = "platform/standard"


@pytest.fixture
def no_catalogue_read(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Any read of a model's catalogue row by the check is recorded, and fails the test of `off`."""
    from tranibor_api.services import data_class_check

    reads: list[str] = []
    real = data_class_check.catalogue_row

    async def spy(*args: Any, **kwargs: Any) -> Any:
        reads.append("read")
        return await real(*args, **kwargs)

    monkeypatch.setattr(data_class_check, "catalogue_row", spy)
    return reads


async def _ask(client: AsyncClient, project: dict[str, Any]) -> Any:
    return await client.post(RESPONSES, json={"project": project["slug"], "input": "Who is on leave?"})


async def _secret_agent(client: AsyncClient) -> None:
    await connect(client, "hr-suite", data_class="secret")
    await agent(client, connector="hr-suite")


# ───────────────────────────── an agent session ─────────────────────────────


async def test_off_accepts_records_nothing_and_never_reads_the_catalogue(
    client: AsyncClient,
    project: dict[str, Any],
    upstream: Upstream,
    vendor: Any,
    no_catalogue_read: list[str],
) -> None:
    await _secret_agent(client)  # no policy was ever written: `off`, the core's default
    upstream.model.say("Three.")
    answer = await _ask(client, project)
    assert answer.status_code == 200, answer.text
    assert await checks() == []
    assert no_catalogue_read == [], "a deployment that never wrote a policy pays nothing"
    await policy(client, "off")
    assert (await _ask(client, project)).status_code == 200
    assert no_catalogue_read == [] and await checks() == []


async def test_report_accepts_and_says_it_would_refuse(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, vendor: Any
) -> None:
    await _secret_agent(client)
    await policy(client, "report")
    upstream.model.say("Three.")
    answer = await _ask(client, project)
    assert answer.status_code == 200, answer.text
    (event,) = await checks()
    assert event["would_refuse"] is True and event["refused"] is False
    assert (event["model"], event["data_class"], event["raised_by"], event["raised_by_kind"]) == (
        MODEL,
        "secret",
        "the connector `hr-suite`",
        "connector",
    )
    assert event["agent"] == "helper" and event["site"] == "agent_session.open"
    assert "may not see secret data" in event["sentence"] and "hr-suite" in event["sentence"]
    assert len(upstream.gateway.keys) == 1, "reported, not refused: the session opened"


async def test_enforce_refuses_with_the_sentence_before_any_key(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, vendor: Any
) -> None:
    await _secret_agent(client)
    await policy(client, "enforce")
    refused = await _ask(client, project)
    assert refused.status_code == 422, refused.text
    detail = refused.json()["detail"]
    assert detail.startswith(
        f"the model `{MODEL}` may not see secret data, which the connector `hr-suite` brings in"
    )
    assert "it is not known how long the provider keeps the prompts" in detail
    assert upstream.gateway.keys == {}, "no key was minted"
    (event,) = await checks()
    assert event["refused"] is True and event["would_refuse"] is False and event["sentence"] == detail


async def test_an_attested_model_runs_under_enforce_and_leaves_no_event(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, vendor: Any
) -> None:
    await _secret_agent(client)
    await policy(client, "enforce")
    await attest(MODEL, ATTESTED)
    upstream.model.say("Three.")
    assert (await _ask(client, project)).status_code == 200
    assert await checks() == []


async def test_a_model_without_a_catalogue_row_has_no_facts_and_is_refused_for_internal(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream
) -> None:
    await agent(client)  # reaches nothing: `internal`, the default class
    await policy(client, "enforce")
    refused = await _ask(client, project)
    assert refused.status_code == 422, refused.text
    assert (
        "may not see internal data, which the organisation's default data class brings in"
        in (refused.json()["detail"])
    )
    assert upstream.gateway.keys == {}
    await attest(MODEL, DECLARED)
    upstream.model.say("Ok.")
    assert (await _ask(client, project)).status_code == 200, "what it attests is what it may serve"


async def test_a_class_above_what_the_model_attests_is_refused_and_a_lower_one_is_not(
    client: AsyncClient, project: dict[str, Any], upstream: Upstream, vendor: Any
) -> None:
    await attest(MODEL, DECLARED)
    await policy(client, "enforce")
    await connect(client, "hr-suite", data_class="internal")
    await agent(client, connector="hr-suite")
    upstream.model.say("Ok.")
    assert (await _ask(client, project)).status_code == 200
    await classify(client, "hr-suite", "secret")
    refused = await _ask(client, project)
    assert refused.status_code == 422 and "may not see secret data" in refused.json()["detail"]
    assert (
        "its data handling is only declared by the provider, not under a contract" in refused.json()["detail"]
    )


# ───────────────────────────── a code session ─────────────────────────────


async def test_a_code_session_answers_to_the_projects_class_in_every_mode(
    client: AsyncClient,
    project: dict[str, Any],
    served: Any,
    no_catalogue_read: list[str],
) -> None:
    await turn_on(client)
    await floor(client, project, "secret")
    opened = await open_session(client, project)
    assert opened.status_code == 201, opened.text
    assert await checks() == [] and no_catalogue_read == [], "off: nothing"
    minted = len(served.keys)

    await policy(client, "report")
    again = await open_session(client, project)
    assert again.status_code == 201, again.text
    (event,) = await checks()
    assert event["would_refuse"] is True and event["site"] == "code_session.open"
    assert event["raised_by"] == "the project's minimum data class"
    assert len(served.keys) == minted + 1

    await policy(client, "enforce")
    refused = await open_session(client, project)
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "model_not_allowed"
    assert (
        "may not see secret data, which the project's minimum data class brings in"
        in refused.json()["detail"]
    )
    assert len(served.keys) == minted + 1, "no key was minted"
    assert (await checks())[-1]["refused"] is True

    await attest(refused_model(refused), ATTESTED)
    assert (await open_session(client, project)).status_code == 201


def refused_model(refused: Any) -> str:
    """The model the sentence names."""
    detail = str(refused.json()["detail"])
    return detail.split("`")[1]


# ───────────────────────────── a conversation ─────────────────────────────


async def test_a_conversation_opens_and_is_refused_in_enforce_before_a_key(
    client: AsyncClient, admin: str, upstream: Upstream, vendor: Any, no_catalogue_read: list[str]
) -> None:
    await _secret_agent(client)
    assert await _open("northwind", admin)
    assert no_catalogue_read == [], "off: the catalogue is not read"
    await policy(client, "report")
    assert await _open("northwind", admin)
    (event,) = await checks()
    assert event["would_refuse"] is True and event["site"] == "conversation.open"
    await policy(client, "enforce")
    with pytest.raises(ApiError) as refused:
        await _open("northwind", admin)
    assert "may not see secret data, which the connector `hr-suite` brings in" in refused.value.detail
    assert upstream.gateway.keys == {}


async def test_choosing_a_model_the_policy_refuses_is_refused_with_the_sentence(
    client: AsyncClient, admin: str, upstream: Upstream, vendor: Any
) -> None:
    await _secret_agent(client)
    conversation = await _open("northwind", admin)
    await attest(MODEL, ATTESTED)
    await policy(client, "enforce")
    ok = await client.patch(f"{ME}/{conversation}", json={"model": MODEL})
    assert ok.status_code == 200, ok.text
    refused = await client.patch(f"{ME}/{conversation}", json={"model": "platform/strong"})
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "model_not_choosable"
    assert "the model `platform/strong` may not see secret data" in refused.json()["detail"]
    assert (await checks())[-1]["site"] == "conversation.choose"
    assert upstream.gateway.keys == {}


async def test_each_turn_reads_the_class_again_so_a_reclassified_connector_changes_the_verdict(
    client: AsyncClient, admin: str, upstream: Upstream, vendor: Any
) -> None:
    await connect(client, "hr-suite", data_class="internal")
    await agent(client, connector="hr-suite")
    await attest(MODEL, DECLARED)  # fit for internal, not for secret
    conversation = await _open("northwind", admin)
    await policy(client, "enforce")
    upstream.model.say("First.").say("Second.")
    assert (await _say(client, conversation, "One?")).status_code == 200
    assert await checks() == []

    await classify(client, "hr-suite", "secret")
    keys = len(upstream.gateway.keys)
    refused = await _say(client, conversation, "Two?")
    assert refused.status_code == 422, refused.text
    assert "may not see secret data, which the connector `hr-suite` brings in" in refused.json()["detail"]
    assert len(upstream.gateway.keys) == keys, "the refused turn minted nothing"
    assert (await checks())[-1]["site"] == "conversation.turn"

    await classify(client, "hr-suite", "internal")
    assert (await _say(client, conversation, "Three?")).status_code == 200, "the next turn passes again"


async def test_a_turn_of_an_attested_model_in_enforce_leaves_no_event(
    client: AsyncClient, admin: str, upstream: Upstream, vendor: Any
) -> None:
    await _secret_agent(client)
    await attest(MODEL, ATTESTED)
    conversation = await _open("northwind", admin)
    await policy(client, "enforce")
    upstream.model.say("Fine.")
    assert (await _say(client, conversation, "Hi?")).status_code == 200
    assert await checks() == []
