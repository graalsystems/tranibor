# SPDX-License-Identifier: Apache-2.0
"""A discussion reads the platform's own documentation (S63-182, ADR 0150): the pages are offered, a page read
is one numbered source that opens on the public site, and the cut of a long result never hides how to read
on."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.conversation_steps import PERSON, about, installed, person, tool_messages
from .kits.conversations import ME
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

BASE = "https://docs.example.test/tranibor"
SEARCH, READ = "platform_docs_search", "platform_docs_read"
#: A reader named as the MCP door names it, which no discussion is offered.
BARE = re.compile(r"(?<!platform_)\b(docs_search|docs_read|list_workflows|get_work_item|list_projects)\b")


@pytest.fixture
def pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app: Any) -> None:
    from tranibor_api.config import reset_settings_cache

    use = tmp_path / "site" / "use"
    use.mkdir(parents=True)
    long = "".join(f"line {n} of a long page\n" for n in range(1500))
    (use / "decisions.md").write_text(
        f"# Decisions\n\nThe kumquat.\n\n## Approve\n\n{long}\n## Reassign\n\nPress **Reassign**.\n",
        encoding="utf-8",
    )
    names = {"language": "Klingon", "names": {"Reassign": ["Qoy", "Qoj"], "Absent": ["Dal"]}}
    (tmp_path / "site" / ".console-names.json").write_text(json.dumps(names), encoding="utf-8")
    monkeypatch.setenv("TRANIBOR_DOCS_DIR", str(tmp_path / "site"))
    monkeypatch.setenv("TRANIBOR_DOCS_URL", BASE)
    reset_settings_cache()


async def _ask(client: AsyncClient, offline: Path) -> tuple[str, dict[str, Any]]:
    await installed(client, offline)
    await person(client)
    conversation = await about(PERSON, ("organisation", None))
    await as_user(client, PERSON)
    sent = await client.post(f"{ME}/{conversation}/messages", json={"input": "How do I reassign it?"})
    assert sent.status_code == 200, sent.text
    return conversation, sent.json()


async def test_a_page_read_is_one_source_and_a_search_is_none(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, pages: None
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifact_provenance import snapshot

    upstream.model.call(SEARCH, {"query": "kumquat"}).call(READ, {"slug": "use/decisions"}).call(
        READ, {"slug": "use/decisions", "section": "reassign"}
    ).say("Press it [1].")
    conversation, body = await _ask(client, offline)

    tools = {t["function"]["name"]: t["function"] for t in upstream.model.requests[0][1].get("tools", [])}
    assert {SEARCH, READ} <= set(tools)
    assert f"the slug {SEARCH} returned" in tools[READ]["description"]
    for name, tool in tools.items():
        if name.startswith("platform_"):
            assert not BARE.search(tool["description"]), name
    (source,) = body["sources"]
    assert (source["n"], source["kind"], source["title_key"]) == (1, "document", "ask.source.docs_page")
    assert source["title"].startswith("Decisions (Tranibor ") and source["url"] == f"{BASE}/use/decisions"
    searched, whole, one = tool_messages(upstream)
    assert not searched.startswith("[") and "use/decisions" in searched
    assert whole.startswith("[1] ") and one.startswith("[1] ") and "Press **Reassign**." in one
    # The button as the other console shows it, after the part that names it and only there.
    assert "[Names on a console in Klingon: Reassign = Qoy or Qoj]" in one and "Klingon" not in whole
    # The tools under the names the discussion offers: the bare one is refused and costs a call.
    assert f"(read one with {READ} and its slug)" in searched and f"[continued: call {READ} with" in whole
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        made = await snapshot(session, record)
    (named,) = made.provenance["sources"]
    assert named["ref"]["type"] == "documentation" and not named["restricted"] and not made.restricted


async def test_the_cut_of_a_long_page_keeps_how_to_read_on(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, pages: None
) -> None:
    """A discussion keeps 12,000 characters of a result and the door gives 20,000 of a page: the line that
    names the offset came last and was cut away, and the model could only guess what it had not read."""
    from tranibor_api.services.conversation_platform_reads import RESULT_MAX

    upstream.model.call(READ, {"slug": "use/decisions"}).say("There is more [1].")
    await _ask(client, offline)
    (text,) = tool_messages(upstream)
    assert "[truncated]" not in text and len(text) < RESULT_MAX + 500
    said = re.search(
        r"\[continued: .* and offset (\d+); or only one of the sections that follow: reassign\]", text
    )
    assert said is not None, text[-400:]
    assert 5_000 <= int(said.group(1)) <= 10_000


async def test_a_refusal_names_the_tool_the_discussion_has(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream, pages: None
) -> None:
    upstream.model.call(READ, {"slug": "use/nowhere"}).say("Not found.")
    await _ask(client, offline)
    (text,) = tool_messages(upstream)
    assert f"find one with {SEARCH}" in text and not BARE.search(text)


def test_the_longest_part_of_a_real_page_fits_with_what_follows_it() -> None:
    """The names of the console and the sections that follow come after the part: together below the cut."""
    from tranibor_api.mcp import docs, tools
    from tranibor_api.services.conversation_platform_reads import DOCS_CHUNK, RESULT_MAX

    # The anchors (800), the sentence around them, the door's data line and its tag.
    assert DOCS_CHUNK + docs.NAMES_ROOM + len(tools._anchors(["x" * 9] * 200)) + 400 < RESULT_MAX


async def test_the_door_still_gives_an_outside_client_its_whole_part() -> None:
    from tranibor_api.mcp.docs import READ_CHUNK
    from tranibor_api.mcp.tools import Context

    assert Context.__dataclass_fields__["docs_chunk"].default == READ_CHUNK == 20_000


def test_the_anchors_named_after_a_part_are_bounded() -> None:
    """A reference page has a hundred headings: their list must not push the part over the cut."""
    from tranibor_api.mcp.tools import _anchors

    named = _anchors([f"command-number-{n}" for n in range(200)])
    assert len(named) <= 810 and named.endswith(", ...") and named.startswith("command-number-0, ")
