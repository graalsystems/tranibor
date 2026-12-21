# SPDX-License-Identifier: Apache-2.0
"""A tool's page leads back to its discussion, and an offer's approval card reads what its owner read
(S102-19, ADR 0341 §4 and §5).

Each guard has its test. The tool names the discussion that wrote its current revision, and a new one is
refused while that one is still its owner's; a copy taken from an offer names its own; a tool whose discussion
was erased moves to a new discussion seeded with its recipe, and a revision made there is the next version of
the same tool; nobody but its owner moves it. The approval card of a pending offer carries the diff against
the last approved revision of the same tool and each revision's sentence since, to the administrators only;
and the figures of the offered revision's last replay (S102-19b, ADR 0341 §5), never a replay of another
script. The data, the connectors and the people are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import as_user
from .kits.conversations import ME
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API
from .kits.make_jobs import PAGE, QUESTION, _deliver, _job, _messages, checker, store  # noqa: F401
from .kits.recipe_replays import AFTER, REVISED, _replay
from .kits.run_traces import _traced
from .kits.task_inputs import _actions
from .kits.task_inputs import _call as propose
from .kits.user_exchange import EMAIL, idp, source  # noqa: F401
from .kits.write_batches import CAROL, ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_tool_offers import (
    FORM,
    ORG,
    SCRIPT_1,
    SCRIPT_2,
    SCRIPT_3,
    _again,
    _approve,
    _made,
    _offer,
    _people,
    _taken,
)

SUMMARY = "Totals are now split by team instead of by region."


async def _artifact(client: AsyncClient, artifact: str) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}")
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _discussion(client: AsyncClient, artifact: str) -> Any:
    return await client.post(f"{API}/artifacts/{artifact}/discussion")


async def _erased(client: AsyncClient, artifact: str, discussion: str) -> None:
    """The owner keeps the tool, then erases the discussion that wrote it: the tool outlives it."""
    assert (await client.put(f"{API}/artifacts/{artifact}/keep")).status_code == 200
    assert (await client.delete(f"{ME}/{discussion}")).status_code == 204


async def test_a_tool_names_the_discussion_that_wrote_its_current_revision(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    assert await _made(client, ready, SCRIPT_2, FORM) == artifact, "a revision in its discussion"
    head = await _artifact(client, artifact)
    assert head["version"] == 2 and head["origin"] == ready and head["origin_exists"] is True

    opened = await _discussion(client, artifact)
    assert opened.status_code == 409 and opened.json()["code"] == "discussion_open", opened.text
    assert opened.json()["discussion_id"] == ready, "its discussion is still the owner's: it is opened"
    assert (await _artifact(client, artifact))["origin"] == ready, "nothing moved"


async def test_a_copy_names_its_own_discussion(client: AsyncClient, ready: str) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    offer = await _offer(client, artifact, ["finance"])
    await _approve(client, offer)
    copy = await _taken(client, CAROL, offer["id"])

    head = await _artifact(client, copy)
    assert head["origin"] != ready and head["origin_exists"] is True, "the copy's own discussion"
    said = await _messages(head["origin"])
    assert "took from an offer" in said[-1]["content"]
    opened = await _discussion(client, copy)
    assert opened.status_code == 409 and opened.json()["discussion_id"] == head["origin"], opened.text


async def test_a_tool_whose_discussion_was_erased_moves_to_a_new_one_and_a_revision_there_is_its_next_version(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _erased(client, artifact, ready)
    gone = await _artifact(client, artifact)
    assert gone["origin"] == ready and gone["origin_exists"] is False, "the page says it is gone"

    await _people(client)
    await as_user(client, CAROL)
    assert (await _discussion(client, artifact)).status_code == 404, "only its owner moves it"

    await as_user(client, EMAIL)
    started = await _discussion(client, artifact)
    assert started.status_code == 201, started.text
    moved = started.json()
    new = moved["discussion_id"]
    assert moved == {"artifact_id": artifact, "discussion_id": new, "version": 1, "taken": False}
    head = await _artifact(client, artifact)
    assert head["origin"] == new and head["origin_exists"] is True, "the page now opens the new discussion"
    seeded = (await _messages(new))[-1]
    assert SCRIPT_1 in seeded["content"] and "out/totals.html" in seeded["content"], seeded
    assert QUESTION in seeded["content"]
    again = await _discussion(client, artifact)
    assert again.status_code == 409 and again.json()["discussion_id"] == new

    # The assistant revises the tool in the new discussion: its next version, on the same artifact.
    assert await _made(client, new, SCRIPT_2, FORM) == artifact
    head = await _artifact(client, artifact)
    assert head["version"] == 2 and head["origin"] == new, head
    recipe = (await client.get(f"{API}/artifacts/{artifact}/recipe")).json()
    assert [r["version"] for r in recipe["revisions"]] == [2, 1], recipe
    listed = (await client.get(f"{API}/me/artifacts")).json()["items"]
    assert [a["id"] for a in listed] == [artifact], "no second artifact"


async def _summarised(artifact: str, version: int, summary: str) -> None:
    """The revision `version` carries the assistant's sentence of what it changes, as a revision proposed as
    edits does (S102-17)."""
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(
                select(ArtifactRecord).where(
                    ArtifactRecord.head_id == artifact, ArtifactRecord.version == version
                )
            )
        ).scalar_one()
        row.recipe = {**(row.recipe or {}), "summary": summary}


async def test_the_approval_card_carries_the_diff_against_the_last_approved_revision_and_each_sentence(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    first = await _offer(client, artifact, ["finance"])
    await _approve(client, first)
    await as_user(client, EMAIL)
    item = await _again(client, artifact)  # version 2: the same recipe, run again
    await _job(item.id, {"totals.html": ("html", PAGE.replace(b"120", b"999"))})
    await _deliver()
    await _deliver()
    assert await _made(client, ready, SCRIPT_2, FORM) == artifact  # version 3
    await _summarised(artifact, 3, SUMMARY)
    assert await _made(client, ready, SCRIPT_3, FORM) == artifact  # version 4
    second = await _offer(client, artifact, ["finance"])
    assert second["version"] == 4 and "review" not in second, "the owner's answer carries no review"

    listed = (await client.get(f"{ORG}/tool-offers")).json()["items"]
    pending = next(o for o in listed if o["id"] == second["id"])
    review = pending["review"]
    assert review["approved_version"] == 1 and review["approved_offer_id"] == first["id"], review
    assert [(r["version"], r["summary"]) for r in review["revisions"]] == [(3, SUMMARY), (4, None)], review
    assert review["revisions"][1]["question"] == QUESTION, "without a sentence, what was asked for"
    diff = review["diff"]
    assert diff.startswith("--- version 1 (approved)\n+++ version 4 (offered)\n"), diff
    assert "-open('out/totals.html', 'w').write('<h1>Totals by team</h1>')\n" in diff
    assert "+open('out/totals.html', 'w').write('<h1>Totals by team and region</h1>')\n" in diff
    assert review["diff_truncated"] is False and review["replay"] is None, "never replayed"
    decided = next(o for o in listed if o["id"] == first["id"])
    assert "review" not in decided, "a decided offer is no approval card"

    owners = (await client.get(f"{API}/artifacts/{artifact}/offers")).json()["items"]
    assert all("review" not in o for o in owners), "its owner reads no approval card"
    await as_user(client, CAROL)
    assert (await client.get(f"{ORG}/tool-offers")).status_code == 403, "only an administrator reads it"


async def test_a_first_offer_lists_every_revision_and_has_no_diff(client: AsyncClient, ready: str) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    assert await _made(client, ready, SCRIPT_2, FORM) == artifact
    await _people(client)
    offer = await _offer(client, artifact, ["finance"])
    (pending,) = (await client.get(f"{ORG}/tool-offers")).json()["items"]
    review = pending["review"]
    assert review["approved_version"] is None and review["diff"] is None, review
    assert [r["version"] for r in review["revisions"]] == [1, 2] and pending["id"] == offer["id"]


def test_the_diff_is_capped_at_a_line() -> None:
    from tranibor_api.services.tool_offers import DIFF_CHARS, unified_diff

    before = "".join(f"total_{n} = {n}\n" for n in range(20_000))
    after = "".join(f"total_{n} = {n + 1}\n" for n in range(20_000))
    diff, cut = unified_diff(before, after, before_label="a", after_label="b")
    assert cut is True and len(diff) <= DIFF_CHARS and diff.endswith("\n"), len(diff)
    whole, cut = unified_diff("a = 1\n", "a = 2\n", before_label="a", after_label="b")
    assert cut is False and whole.endswith("+a = 2\n"), whole


async def _review(client: AsyncClient, offer_id: str) -> dict[str, Any]:
    """The approval card of a pending offer, as its administrators list it."""
    await as_user(client, EMAIL)
    listed = (await client.get(f"{ORG}/tool-offers")).json()["items"]
    return dict(next(o for o in listed if o["id"] == offer_id)["review"])


async def _ended(item_id: str, trace: dict[str, Any]) -> None:
    """A replay's job step ends with `trace`'s figures, and its delivery ends its work item."""
    await _job(item_id, {"totals.html": ("html", PAGE + b"<!-- replay -->")}, trace=trace, attempt=2)
    await _deliver()
    await _deliver()


async def test_the_approval_card_shows_the_figures_of_the_offered_revision_s_last_replay(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, _ = await _traced(client, ready, source)
    offered = await _offer(client, artifact, ["finance"])
    assert (await _review(client, offered["id"]))["replay"] is None, "never replayed: no figures"

    item_id, _, _ = await _replay(client, artifact)
    assert (await _review(client, offered["id"]))["replay"] is None, "a replay still running is not shown"
    await _ended(item_id, AFTER)
    replay = (await _review(client, offered["id"]))["replay"]
    assert replay["run_id"] == item_id and replay["at"] is not None, replay
    assert replay["figures"] == [
        {"name": "total", "before": 1150, "after": 1200, "difference": 50},
        {"name": "orders", "before": 2, "after": 2, "difference": 0},
        {"name": "late", "before": None, "after": 1, "difference": None},
    ]

    # A revision proposed in the discussion, never offered, replayed later: its figures are not this offer's.
    await as_user(client, EMAIL)
    told = await propose(ready, {"task": "make", "inputs": {"question": "Late apart", "script": REVISED}})
    assert "NOTHING was started" in told, told
    (card,) = [a for a in await _actions(ready) if a.status == "proposed"]
    other, _, _ = await _replay(client, artifact, action=card.id)
    await _ended(other, {**AFTER, "figures": {"total": {"value": 9999}}})
    replay = (await _review(client, offered["id"]))["replay"]
    assert replay["run_id"] == item_id, "the newest replay of the offered script, not of another"
    assert replay["figures"][0]["after"] == 1200, replay

    owners = (await client.get(f"{API}/artifacts/{artifact}/offers")).json()["items"]
    assert all("review" not in o for o in owners), "its owner reads no approval card, replayed or not"
    await _people(client)
    await as_user(client, CAROL)
    assert (await client.get(f"{ORG}/tool-offers")).status_code == 403, "only an administrator reads it"


async def test_a_replay_of_another_script_is_never_the_offer_s(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact, _ = await _traced(client, ready, source)
    older, _, _ = await _replay(client, artifact)  # version 1, the current revision then
    await _ended(older, AFTER)
    assert await _made(client, ready, SCRIPT_2, FORM) == artifact  # version 2, another script
    # A proposal never offered, replayed after: neither replay ran version 2's script.
    told = await propose(ready, {"task": "make", "inputs": {"question": "Late apart", "script": REVISED}})
    assert "NOTHING was started" in told, told
    (card,) = [a for a in await _actions(ready) if a.status == "proposed"]
    proposal, _, _ = await _replay(client, artifact, action=card.id)
    await _ended(proposal, AFTER)

    offered = await _offer(client, artifact, ["finance"])
    assert offered["version"] == 2, offered
    assert (await _review(client, offered["id"]))["replay"] is None, "the replays ran other scripts"

    newest, _, _ = await _replay(client, artifact)
    await _ended(newest, AFTER)
    replay = (await _review(client, offered["id"]))["replay"]
    assert replay["run_id"] == newest, "version 2 replayed: its own replay"
