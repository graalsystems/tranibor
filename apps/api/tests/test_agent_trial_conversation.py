"""A multi-turn trial of a draft: the cap is the conversation's, not each turn's (S91-28).

Every turn is a trial as ever, on a trial work item. The turns of one conversation share the 0.50 $
of a trial: what an earlier turn spent (or may still spend) comes off the next one's budget, and a spent
cap refuses the next turn, whatever each turn asks for.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import update

TRIALS = "/api/v1/orgs/northwind/agent-trials"
CONVERSATION = "conv-0001-aaaa"


def _turn(
    message: str, *, history: list[dict[str, str]] | None = None, budget: float = 0.3
) -> dict[str, Any]:
    return {
        "project": "billing-api",
        "spec": {"instructions": "Answer {{ ticket.title }}.", "evals": []},
        "input": {"title": "Chat", "body": message},
        "budget_usd": budget,
        "conversation": CONVERSATION,
        "history": history or [],
    }


async def test_the_cap_holds_across_turns(client: AsyncClient, project: dict[str, Any]) -> None:
    first = await client.post(TRIALS, json=_turn("Hello", budget=0.3))
    assert first.status_code == 201, first.text
    assert (first.json()["turn"], first.json()["budget_usd"], first.json()["remaining_usd"]) == (1, 0.3, 0.2)

    # The second turn asks for 0.3 again, and gets what is left of the conversation's cap.
    second = await client.post(TRIALS, json=_turn("And then?", budget=0.3))
    assert second.status_code == 201, second.text
    assert (second.json()["turn"], second.json()["budget_usd"], second.json()["remaining_usd"]) == (
        2,
        0.2,
        0.0,
    )

    third = await client.post(TRIALS, json=_turn("Once more", budget=0.1))
    assert third.status_code == 409, third.text
    assert "trial cap" in third.json()["detail"]

    state = (await client.get(f"{TRIALS}/{CONVERSATION}")).json()
    assert (state["cap_usd"], state["committed_usd"], state["remaining_usd"]) == (0.5, 0.5, 0.0)
    assert [t["turn"] for t in state["turns"]] == [1, 2]
    assert [t["budget_usd"] for t in state["turns"]] == [0.3, 0.2]


async def test_what_a_turn_really_spent_frees_the_cap(client: AsyncClient, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    first = (await client.post(TRIALS, json=_turn("Hello", budget=0.5))).json()
    assert (await client.post(TRIALS, json=_turn("Again", budget=0.1))).status_code == 409, (
        "a turn counts for its budget"
    )

    async with session_scope() as session:
        session.add(
            Run(
                id=first["run_id"],
                work_item_id=first["work_item_id"],
                project_id=project["id"],
                stage_role="trial",
                status="succeeded",
                cost_usd=0.07,
                spend_collected=True,
            )
        )
    state = (await client.get(f"{TRIALS}/{CONVERSATION}")).json()
    assert (state["committed_usd"], state["remaining_usd"]) == (0.07, 0.43)
    assert state["turns"][0]["status"] == "succeeded" and state["turns"][0]["cost_usd"] == 0.07

    again = await client.post(TRIALS, json=_turn("Again", budget=0.5))
    assert again.status_code == 201, again.text
    assert again.json()["budget_usd"] == pytest.approx(0.43), (
        "the next turn gets the rest of the cap, not 0.50"
    )

    # A run that ended but whose spend is not collected yet still counts for its whole budget.
    async with session_scope() as session:
        await session.execute(update(Run).where(Run.id == first["run_id"]).values(spend_collected=False))
    assert (await client.get(f"{TRIALS}/{CONVERSATION}")).json()["committed_usd"] == 0.93


async def test_the_draft_reads_what_was_said(client: AsyncClient, project: dict[str, Any]) -> None:
    history = [{"role": "user", "content": "Hello"}, {"role": "agent", "content": "Hi, what do you need?"}]
    turn = await client.post(TRIALS, json=_turn("A refund, please", history=history, budget=0.1))
    assert turn.status_code == 201, turn.text
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, turn.json()["work_item_id"])
        assert item is not None and item.body_snapshot is not None
        assert "Person: Hello" in item.body_snapshot and "You: Hi, what do you need?" in item.body_snapshot
        assert item.body_snapshot.endswith("A refund, please")
        assert item.fields["trial_conversation"] == CONVERSATION and item.fields["trial_turn"] == 1


async def test_a_single_trial_is_untouched_and_has_no_conversation(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    body = _turn("Hello", budget=0.4)
    del body["conversation"], body["history"]
    trial = await client.post(TRIALS, json=body)
    assert trial.status_code == 201, trial.text
    assert (trial.json()["conversation"], trial.json()["turn"], trial.json()["remaining_usd"]) == (
        None,
        None,
        None,
    )
    # Single trials do not eat into a conversation's cap.
    assert (await client.post(TRIALS, json=_turn("Hello", budget=0.5))).json()["budget_usd"] == 0.5


async def test_a_conversation_id_is_a_slug(client: AsyncClient, project: dict[str, Any]) -> None:
    refuse = await client.post(TRIALS, json={**_turn("x"), "conversation": "Not A Slug!"})
    assert refuse.status_code == 422, refuse.text
    assert (await client.get(f"{TRIALS}/never-started-1")).json()["turns"] == []
