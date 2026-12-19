# SPDX-License-Identifier: Apache-2.0
"""What a discussion shows and keeps of a project's code it read (S63-145, ADR 0300): a file is a numbered
source that opens on the forge, a search is one without the words searched, and the journal holds neither
those words nor the code."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core.domain import CodeEntry, CodeFile, CodeMatch

from .agent_scopes_kit import as_user
from .kits.assistant_install import offline  # noqa: F401
from .kits.conversation_steps import PERSON, about, installed, person, tool_messages
from .kits.conversations import ME
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

FILE = "https://forge.example/northwind/billing/blob/main/api/app.py"
READERS = {"platform_search_code", "platform_list_code", "platform_read_code"}


class _Forge:
    """A source control of no plugin: the core names none (ADR 0181)."""

    capabilities = frozenset({"read_code", "search_code"})

    async def read_code(self, repo: str, path: str) -> CodeFile | None:
        return CodeFile(path=path, text="ROUTE = 'zanzibar'\n", url=FILE)

    async def list_code(self, repo: str, path: str = "") -> list[CodeEntry] | None:
        return [CodeEntry(path="api", directory=True)]

    async def search_code(self, repo: str, query: str, path: str = "") -> list[CodeMatch]:
        return [CodeMatch(path="api/app.py", url=FILE, excerpts=["ROUTE = 'zanzibar'"])]


async def _connected(project: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_adapters.registry import _REGISTRY
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    monkeypatch.setitem(_REGISTRY, ("scm", "fake"), lambda config: _Forge())
    async with session_scope() as session:
        session.add(Connector(project_id=project["id"], kind="scm", type="fake", config={}))


async def _ask(client: AsyncClient, project: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    conversation = await about(PERSON, ("project", project["id"]))
    await as_user(client, PERSON)
    sent = await client.post(f"{ME}/{conversation}/messages", json={"input": "Where is the route?"})
    assert sent.status_code == 200, sent.text
    return conversation, sent.json()


def _offered(upstream: Upstream) -> set[str]:
    return {t["function"]["name"] for t in upstream.model.requests[0][1].get("tools", [])}


async def test_code_read_is_a_source_that_opens_and_the_journal_keeps_no_word_of_it(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    await installed(client, offline)
    await person(client)
    await _connected(project, monkeypatch)
    upstream.model.call("platform_search_code", {"query": "zanzibar"}).call(
        "platform_read_code", {"path": "api/app.py"}
    ).say("It is in api/app.py [2].")
    conversation, body = await _ask(client, project)

    assert _offered(upstream) >= READERS
    search, read = body["sources"]
    assert search["title_key"] == "ask.source.code_searched" and "zanzibar" not in str(search)
    assert read["title"].startswith("File api/app.py of ") and read["url"] == FILE
    assert "1: ROUTE = 'zanzibar'" in tool_messages(upstream)[1]
    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AgentSessionEvent.payload).where(
                AgentSessionEvent.session_id == conversation, AgentSessionEvent.type.like("turn.%")
            )
        )
        journal = str(list(rows.scalars()))
    assert "code_searched" in journal and "zanzibar" not in journal


async def test_a_document_written_after_a_code_read_says_it_was_made_from_that_code(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A document may be shared with people who may not read the project's code (ADR 0295 §10): its owner sees
    where it comes from first."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifact_provenance import snapshot

    await installed(client, offline)
    await person(client)
    await _connected(project, monkeypatch)
    upstream.model.call("platform_search_code", {"query": "zanzibar"}).call(
        "platform_read_code", {"path": "api/app.py"}
    ).say("It is in api/app.py [2].")
    conversation, _ = await _ask(client, project)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        made = await snapshot(session, record)
    sources = made.provenance["sources"]
    assert [(s["kind"], s["ref"]["type"], s["label_key"]) for s in sources] == [
        ("platform", "code", "ask.source.code_searched"),
        ("platform", "code", "ask.source.code_read"),
    ]
    assert sources[1]["label_params"]["path"] == "api/app.py" and "zanzibar" not in str(sources)
    # Written from the project's code: sharing it beyond the project asks a second confirmation.
    assert made.restricted and all(s["restricted"] for s in sources)


class _Unindexed(_Forge):
    """A forge whose search does not cover the repository (GitHub's `incomplete_results`)."""

    async def search_code(self, repo: str, query: str, path: str = "") -> list[CodeMatch]:
        from tranibor_adapters.base import CodeNotIndexed

        raise CodeNotIndexed(["README.md", "api/app.py", "api/readiness.py"])


async def test_a_search_the_forge_cannot_run_says_so_and_names_the_files_to_read(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found in production on 2026-12-17: GitHub's search does not index the repository, an empty answer sent
    Ask listing directories one by one. The model is told the contents were not searched, and is given the
    files, those whose path holds a word it searched first."""
    from tranibor_adapters.registry import _REGISTRY

    await installed(client, offline)
    await person(client)
    await _connected(project, monkeypatch)
    monkeypatch.setitem(_REGISTRY, ("scm", "fake"), lambda config: _Unindexed())
    upstream.model.call("platform_search_code", {"query": "readiness probe"}).say("In api/readiness.py.")
    await _ask(client, project)
    answer = tool_messages(upstream)[0]
    assert "contents were NOT searched" in answer
    assert answer.index("- api/readiness.py") < answer.index("- README.md"), "a path that names a word first"
    assert "- api/app.py" in answer


async def test_what_the_model_writes_before_it_calls_a_tool_is_not_shown_as_an_answer(
    client: AsyncClient,
    project: dict[str, Any],
    offline: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Found in production on 2026-12-17: "The routes themselves must be in app.py." stood above the answer,
    an English line the model wrote before its last read."""
    await installed(client, offline)
    await person(client)
    await _connected(project, monkeypatch)
    upstream.model.call(
        "platform_read_code", {"path": "api/app.py"}, text="The routes themselves must be in app.py."
    ).say("The route is in api/app.py [1].")
    conversation, _ = await _ask(client, project)
    read = await client.get(f"{ME}/{conversation}")
    assert read.status_code == 200, read.text
    said = [m["content"] for m in read.json()["messages"] if m["role"] == "assistant"]
    assert said == ["The route is in api/app.py [1]."]


async def test_without_a_source_control_no_code_reader_is_offered(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await installed(client, offline)
    await person(client)
    upstream.model.say("I cannot read it.")
    await _ask(client, project)
    assert _offered(upstream) and not _offered(upstream) & READERS
