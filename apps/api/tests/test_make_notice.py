# SPDX-License-Identifier: Apache-2.0
"""The notice of a make's end opens what it made (S63-152, found in production on 2026-12-21): a deck a make
wrote was announced as plain English text naming the file, with no link and no card, and the artifacts
page lists only what the person kept, so the person could not reach it. The notice now links each file to
its artifact's page; the discussion shows it as a card the reader opens, while the reader reads it; the
sentence is a phrase the console says in the person's language, made or failed. The data is invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them
from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .kits.conversations import ME
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.make_jobs import (
    DECK,
    _conversation,
    _deliver,
    _job,
    _revisions,
    _started,
    checker,  # noqa: F401
    store,  # noqa: F401
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401


async def _shown(client: AsyncClient, conversation: str) -> list[dict[str, Any]]:
    read = await client.get(f"{ME}/{conversation}")
    assert read.status_code == 200, read.text
    return [m for m in read.json()["messages"] if m["role"] == "assistant"]


async def _say(conversation: str, text: str) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.messages = [*(record.messages or []), {"role": "assistant", "content": text}]


async def test_the_notice_of_a_make_links_its_file_and_shows_it_as_a_card(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    conversation = await _conversation(client)
    item = await _started(client, conversation)
    await _job(item.id, {"Weekly-review.pptx": ("pptx", DECK)})
    await _deliver()
    await _deliver()
    deck = (await _revisions(conversation))["Weekly-review.pptx"]

    (notice,) = [m for m in await _shown(client, conversation) if m["content"].startswith("The make ended")]
    link = f"[Weekly-review.pptx](/artifacts/{deck.head_id}?version=1)"
    assert notice["content"] == f"The make ended: it made {link} (version 1)."
    assert notice["phrase"] == {"key": "notice.make_made", "params": {"files": f"{link} (version 1)"}}
    (card,) = notice["artifacts"]
    assert (card["id"], card["name"], card["version"]) == (deck.head_id, "Weekly-review.pptx", 1)


async def test_a_make_that_made_nothing_says_so_in_the_persons_language_and_shows_no_card(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    conversation = await _conversation(client)
    item = await _started(client, conversation)
    await _job(item.id, {}, error="ModuleNotFoundError: No module named 'pptx'")
    await _deliver()

    (notice,) = [m for m in await _shown(client, conversation) if m["content"].startswith("The make ended")]
    assert notice["phrase"] == {"key": "notice.make_failed", "params": {}}
    assert notice["artifacts"] == []


async def test_a_link_is_a_card_only_in_a_makes_notice_and_only_for_an_artifact_its_reader_reads(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    conversation = await _conversation(client)
    item = await _started(client, conversation)
    await _job(item.id, {"Weekly-review.pptx": ("pptx", DECK)})
    await _deliver()
    await _deliver()
    deck = (await _revisions(conversation))["Weekly-review.pptx"]
    # The model's own words are never read for a link, even one to a file the reader reads.
    await _say(conversation, f"Here it is: [Weekly-review.pptx](/artifacts/{deck.head_id}?version=1).")
    # A notice that names an artifact the reader does not read shows no card for it.
    await _say(conversation, "The make ended: it made [other.pptx](/artifacts/01nope?version=1) (version 1).")

    shown = await _shown(client, conversation)
    said = next(m for m in shown if m["content"].startswith("Here it is"))
    assert said["artifacts"] == [] and said["phrase"] is None
    foreign = next(m for m in shown if "01nope" in m["content"])
    assert foreign["artifacts"] == []
