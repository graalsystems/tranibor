# SPDX-License-Identifier: Apache-2.0
"""Two proposals of a make read as two different cards, and the newer replaces the older (S63-153).

Found in production on 2026-12-21: Ask proposed a make without `tools` nor a form, then the same make with a
read and a form with values. Both cards showed the same description, question and "What happens", and both
waited, so the person could not tell which one to confirm. Now the card of a make shows the sources its script
reads, its form with the values and its script; a make proposed again while the earlier one still waits
replaces it (`replaced`, which no confirmation starts), and the new card names the proposal it replaced. The
supplier, its read and the scripts are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .kits.ask_sources import SUPPLIER
from .kits.conversations import ME
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.make_jobs import QUESTION, SCRIPT, _conversation, _makes, _read_in_discussion
from .kits.recipe_tools import PARAMETERS, READ, RECIPE_TOOLS, VALUES, _ready
from .kits.task_inputs import _actions, _call
from .kits.user_exchange import idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

WITH_A_READ = SCRIPT + "\nrows = tools.call('" + READ + "', {})\n"


async def _cards(client: AsyncClient, conversation: str) -> dict[str, dict[str, Any]]:
    listed = await client.get(f"{ME}/{conversation}/actions")
    assert listed.status_code == 200, listed.text
    return {item["id"]: item for item in listed.json()["items"]}


async def test_two_makes_differ_on_their_cards_and_the_newer_replaces_the_older(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conversation = await _ready(client, monkeypatch)
    await _read_in_discussion(conversation, READ)
    await _read_in_discussion(conversation, f"{SUPPLIER}__stock")  # where the form's `kind` takes its values

    bare = await _call(conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT}})
    assert "NOTHING was started" in bare and "replaces" not in bare, bare
    (first,) = await _actions(conversation)

    complete = {
        "question": QUESTION,
        "script": WITH_A_READ,
        "tools": RECIPE_TOOLS,
        "parameters": PARAMETERS,
        "params": VALUES,
    }
    told = await _call(conversation, {"task": "make", "inputs": complete})
    assert f"replaces your earlier proposal `{first.id}`" in told, told
    second = next(a for a in await _actions(conversation) if a.id != first.id)

    cards = await _cards(client, conversation)
    old, new = cards[first.id], cards[second.id]
    assert old["status"] == "replaced" and old["result"] == {"replaced_by": second.id}
    assert new["status"] == "proposed"
    assert old["preview"]["title"] == new["preview"]["title"], "what the finding saw: the same title"

    assert old["preview"]["recipe"]["reads"] == [] and old["preview"]["recipe"]["parameters"] == []
    assert old["preview"]["recipe"]["script"] == SCRIPT
    recipe = new["preview"]["recipe"]
    assert recipe["reads"] == [{"connector": SUPPLIER, "operations": ["suivi_commande"]}]
    assert [(p["name"], p["label"], p["value"]) for p in recipe["parameters"]] == [
        ("since", "From", "2026-12-01"),
        ("mapping", "Category to kind", "Category: fuel; Kind: travel"),
    ]
    assert recipe["script"] == WITH_A_READ and recipe["script_truncated"] is False
    assert new["preview"]["replaces"]["action"] == first.id
    assert new["preview"]["replaces"]["proposed_at"].startswith(str(first.created_at.date()))

    refused = await client.post(f"{ME}/{conversation}/actions/{first.id}/confirm")
    assert refused.status_code == 409 and refused.json()["code"] == "action_replaced", refused.text
    assert await _makes() == [], "a replaced proposal starts nothing"


async def test_an_expired_make_comes_back_with_its_script_unless_a_later_make_exists(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """S102-30: the script comes back as it was, and never over a newer one, even a refused one."""
    from datetime import timedelta

    from tranibor_core import utcnow

    from .test_conversation_actions import _set_action

    await _house(client)
    conversation = await _conversation(client)
    await _call(conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT}})
    (first,) = await _actions(conversation)
    await _set_action(first.id, created_at=utcnow() - timedelta(hours=26))
    renewed = await client.post(f"{ME}/{conversation}/actions/{first.id}/propose-again")
    assert renewed.status_code == 200, renewed.text
    second = renewed.json()
    assert second["kind"] == "launch" and second["preview"]["recipe"]["script"] == SCRIPT

    await _set_action(second["id"], status="expired", created_at=utcnow() - timedelta(hours=25))
    await _call(conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT + "\n"}})
    (third,) = [a for a in await _actions(conversation) if a.id not in (first.id, second["id"])]
    assert (await client.post(f"{ME}/{conversation}/actions/{third.id}/refuse")).status_code == 200
    assert (await _cards(client, conversation))[second["id"]]["renewal"] is None
    refused = await client.post(f"{ME}/{conversation}/actions/{second['id']}/propose-again")
    assert refused.status_code == 409 and refused.json()["code"] == "action_superseded"


async def test_a_decided_make_is_not_replaced_and_other_proposals_show_no_recipe(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    await _house(client)
    conversation = await _conversation(client)
    await _call(conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT}})
    (first,) = await _actions(conversation)
    refused = await client.post(f"{ME}/{conversation}/actions/{first.id}/refuse", json={"reason": "Not now"})
    assert refused.status_code == 200, refused.text

    told = await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT + "\n"}}
    )
    assert "replaces" not in told, told
    cards = await _cards(client, conversation)
    assert cards[first.id]["status"] == "refused", "the person's decision stands"
    (second,) = [c for c in cards.values() if c["id"] != first.id]
    assert second["preview"]["replaces"] is None


def test_a_long_script_is_cut_on_the_card_and_a_task_that_is_not_a_make_has_no_recipe() -> None:
    from tranibor_api.db.models import ConversationAction
    from tranibor_api.services.action_preview import SCRIPT_SHOWN, preview_of

    def proposal(task: str, inputs: dict[str, Any]) -> ConversationAction:
        return ConversationAction(
            org_id="o",
            conversation_id="c",
            user_id="u",
            need=task,
            operation="start",
            kind="launch",
            arguments={"inputs": inputs},
            summary="s",
            target={"task": task, "description": "Make files", "back": "conversation"},
        )

    long = "x = 1\n" * (SCRIPT_SHOWN // 6 + 10)
    recipe = preview_of(proposal("make", {"question": "q", "script": long})).recipe
    assert recipe is not None and recipe.script_truncated and recipe.script == long[:SCRIPT_SHOWN]
    assert preview_of(proposal("report", {"question": "q", "script": "x"})).recipe is None
