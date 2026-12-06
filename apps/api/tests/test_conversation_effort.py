"""A conversation keeps the reasoning effort its person chose (S91-15, ADR 0255).

`PATCH /me/conversations/{id}` sets it, a message may carry it, `null` goes back to the agent version's; the
turn after reads it, and it wins over the version's.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from httpx import AsyncClient

from .kits.conversations import ME, _open, _record, _say
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401


async def test_a_conversation_keeps_its_effort_and_goes_back_to_the_versions(
    client: AsyncClient, admin: str
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    assert (await client.get(f"{ME}/{conversation}")).json()["effort"] is None

    chosen = await client.patch(f"{ME}/{conversation}", json={"effort": "high"})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["effort"] == "high"
    assert (await _record(conversation)).effort == "high"
    assert (await client.get(f"{ME}/{conversation}")).json()["effort"] == "high"

    back = await client.patch(f"{ME}/{conversation}", json={"effort": None})
    assert back.json()["effort"] is None
    refused = await client.patch(f"{ME}/{conversation}", json={"effort": "extreme"})
    assert refused.status_code == 422


async def test_a_message_carrying_an_effort_sets_it_for_the_turn_and_after(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,
) -> None:
    await _agent(client, effort="low")
    conversation = await _open("northwind", admin)
    upstream.model.say("Fine.")
    answer = await client.post(f"{ME}/{conversation}/messages", json={"input": "Think.", "effort": "max"})
    assert answer.status_code == 200, answer.text
    assert (await _record(conversation)).effort == "max"
    upstream.model.say("Again.")
    assert (await _say(client, conversation, "More.")).status_code == 200
    assert (await _record(conversation)).effort == "max", "a message that says nothing leaves it as it is"


async def test_the_conversations_effort_wins_over_the_versions_in_the_turn(
    client: AsyncClient,
    admin: str,
    upstream: Upstream,
) -> None:
    """The first turn sends the version's `low`, the second the conversation's `high`; a version with none
    and a conversation with none send nothing."""
    await _agent(client, effort="low")
    conversation = await _open("northwind", admin)
    upstream.model.say("One.").say("Two.").say("Three.")
    await _say(client, conversation, "First, the version's.")
    await client.patch(f"{ME}/{conversation}", json={"effort": "high"})
    await _say(client, conversation, "Second, mine.")
    await client.patch(f"{ME}/{conversation}", json={"effort": "auto"})
    await _say(client, conversation, "Third, auto.")
    sent = [body.get("reasoning_effort") for _, body in upstream.model.requests]
    assert sent == ["low", "high", None]
