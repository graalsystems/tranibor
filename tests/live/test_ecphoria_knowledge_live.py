"""The knowledge index port against a real Ecphoria, and the platform's door over it (S93-04, ADR 0291).

What the fake index cannot prove: that a real Ecphoria answers the documents API as the contract says, and
that what a person may not see never reaches them. It READS a corpus another product loaded (the document
paths, their ACLs and their facets are the loader's); it writes nothing. The test is parameterised by the
environment, so that it can be pointed at any corpus:

    ECPHORIA_LIVE_URL=http://127.0.0.1:8432 \\
    ECPHORIA_LIVE_SERVICE_KEY=<a key of role `service`> \\
    [ECPHORIA_LIVE_TENANT=kb] \\
    [ECPHORIA_LIVE_PROJECT=corpus-e2e] \\
    ECPHORIA_LIVE_QUERY=<a question, in the language of the corpus> \\
    ECPHORIA_LIVE_EXPECT_PATH=confluence/acme.atlassian.net/ENG/100 \\
    ECPHORIA_LIVE_RESTRICTED_PATH=confluence/acme.atlassian.net/HR/200 \\
    [ECPHORIA_LIVE_RESTRICTED_QUERY=<a query that finds the restricted document; default: the query>] \\
    ECPHORIA_LIVE_ALLOWED_PRINCIPAL=user:alice@acme.fr \\
    ECPHORIA_LIVE_DENIED_PRINCIPAL=user:bob@acme.fr \\
      uv run pytest tests/live/test_ecphoria_knowledge_live.py -m live

Each assertion needs its own variables and is SKIPPED, not failed, without them
(`TRANIBOR_LIVE_REQUIRED=ecphoria`
or `all` turns a missing URL or key into a failure). The restricted document is expected to carry an ACL that
holds the allowed principal and not the denied one. Two doors are asked: the adapter
(`EcphoriaKnowledgeIndex`)
and the platform's router (`backends.router`) with an external base wired to a `knowledge-index` connector at
that URL, in a throw-away SQLite database.
"""

from __future__ import annotations

import os
import pathlib
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import pytest
from tranibor_adapters.knowledge_index import IndexFilters
from tranibor_adapters.knowledge_index.ecphoria import EcphoriaKnowledgeIndex

from .conftest import required_services

pytestmark = pytest.mark.live

DEFAULT_PROJECT = "corpus-e2e"
SECRET_ENV = "CONNECTOR_ECPHORIA_LIVE_SERVICE_KEY"


def _need(*names: str) -> dict[str, str]:
    """The variables, or a skip naming the missing ones (a failure when `ecphoria` is a required service)."""
    values = {name: os.environ.get(name, "") for name in names}
    missing = [name for name, value in values.items() if not value]
    if missing:
        wanted = required_services()
        if {"ecphoria", "all"} & wanted and {"ECPHORIA_LIVE_URL", "ECPHORIA_LIVE_SERVICE_KEY"} & set(missing):
            pytest.fail(
                f"live test required for ecphoria but variables not set: {', '.join(missing)}", pytrace=False
            )
        pytest.skip(f"live test skipped — variables not set: {', '.join(missing)}")
    return values


@dataclass(frozen=True)
class Live:
    url: str
    key: str
    tenant: str | None
    project: str


def _live() -> Live:
    env = _need("ECPHORIA_LIVE_URL", "ECPHORIA_LIVE_SERVICE_KEY")
    return Live(
        url=env["ECPHORIA_LIVE_URL"],
        key=env["ECPHORIA_LIVE_SERVICE_KEY"],
        tenant=os.environ.get("ECPHORIA_LIVE_TENANT") or None,
        project=os.environ.get("ECPHORIA_LIVE_PROJECT") or DEFAULT_PROJECT,
    )


@pytest.fixture
async def index() -> AsyncIterator[EcphoriaKnowledgeIndex]:
    live = _live()
    adapter = EcphoriaKnowledgeIndex(live.url, token=live.key, tenant=live.tenant, read_timeout_s=15.0)
    try:
        yield adapter
    finally:
        await adapter.aclose()


def _principals(var: str) -> list[str]:
    return [os.environ[var]] if os.environ.get(var) else []


# ───────────────────────────── the adapter ─────────────────────────────


async def test_the_index_answers_its_health_and_its_stats(index: EcphoriaKnowledgeIndex) -> None:
    live = _live()
    assert await index.health() is True
    stats = await index.stats(project=live.project)
    assert stats.documents > 0 and stats.sections >= stats.documents, stats


async def test_the_query_finds_the_expected_document_with_its_link(index: EcphoriaKnowledgeIndex) -> None:
    live, env = _live(), _need("ECPHORIA_LIVE_QUERY", "ECPHORIA_LIVE_EXPECT_PATH")
    found = await index.search(
        project=live.project, query=env["ECPHORIA_LIVE_QUERY"], k=10, principals=[], filters=IndexFilters()
    )
    assert found.hits, "the query finds something"
    hits = [hit for hit in found.hits if env["ECPHORIA_LIVE_EXPECT_PATH"] in hit.path]
    assert hits, f"{env['ECPHORIA_LIVE_EXPECT_PATH']} is not among {[hit.path for hit in found.hits]}"
    assert hits[0].url and hits[0].url.startswith("http"), "a citation needs the document's link"
    assert hits[0].excerpt and len(hits[0].excerpt) <= 600


async def test_the_restricted_document_is_for_the_allowed_principal_only(
    index: EcphoriaKnowledgeIndex,
) -> None:
    live = _live()
    env = _need(
        "ECPHORIA_LIVE_RESTRICTED_PATH", "ECPHORIA_LIVE_ALLOWED_PRINCIPAL", "ECPHORIA_LIVE_DENIED_PRINCIPAL"
    )
    path = env["ECPHORIA_LIVE_RESTRICTED_PATH"]
    query = (
        os.environ.get("ECPHORIA_LIVE_RESTRICTED_QUERY")
        or _need("ECPHORIA_LIVE_QUERY")["ECPHORIA_LIVE_QUERY"]
    )

    async def paths(principals: list[str]) -> list[str]:
        found = await index.search(
            project=live.project, query=query, k=20, principals=principals, filters=IndexFilters()
        )
        return [hit.path for hit in found.hits]

    async def read(principals: list[str]) -> Any:
        return await index.read(project=live.project, path=path, section=None, principals=principals)

    allowed = [env["ECPHORIA_LIVE_ALLOWED_PRINCIPAL"]]
    denied = [env["ECPHORIA_LIVE_DENIED_PRINCIPAL"]]
    assert any(path in found for found in await paths(allowed)), "found with the allowed principal"
    document = await read(allowed)
    assert document is not None and document.markdown, "readable with the allowed principal"
    for principals in (denied, []):
        assert not any(path in found for found in await paths(principals)), (
            f"absent from search for {principals}"
        )
        assert await read(principals) is None, f"None on read for {principals}"


# ───────────────────────────── the platform's door ─────────────────────────────


@dataclass
class Wired:
    base: Any
    org_id: str
    url: str


@pytest.fixture
async def wired(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Wired]:
    """An external base on a `knowledge-index` connector at the live URL, in a throw-away database."""
    live = _live()
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.db.models import KnowledgeBase, Organization, OrgConnector
    from tranibor_api.knowledge.backends.connectors import close_adapters
    from tranibor_testkit.sqlite import copy_schema_to

    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/live.db")
    monkeypatch.setenv(SECRET_ENV, live.key)
    reset_settings_cache()
    await db_session.dispose_engine()
    await copy_schema_to(tmp_path / "live.db")
    config: dict[str, Any] = {"base_url": live.url}
    if live.tenant:
        config["tenant"] = live.tenant
    async with db_session.session_scope(orgs="*") as session:
        org = Organization(slug="live", name="Live", settings={})
        session.add(org)
        await session.flush()
        session.add(
            OrgConnector(
                org_id=org.id,
                name="live-index",
                kind="knowledge-index",
                type="ecphoria",
                config=config,
                secret_refs={"token": f"env:{SECRET_ENV}"},
                status="ok",
            )
        )
        base = KnowledgeBase(
            org_id=org.id,
            slug="corpus",
            name="Corpus",
            scope="org",
            serving_mode="index",
            index_backend="external",
            index_connector="live-index",
            index_config={"project": live.project},
            status="active",
        )
        session.add(base)
        await session.flush()
        session.expunge(base)
        org_id = org.id
    try:
        yield Wired(base=base, org_id=org_id, url=live.url)
    finally:
        await close_adapters()
        await db_session.dispose_engine()
        reset_settings_cache()


def _reader(wired: Wired, principal: str | None) -> Any:
    """A reader holding exactly `principal` in the index: a person whose address is it (`user:<email>`), else
    a
    person holding it as the base's `everyone_principal`."""
    from tranibor_api.db.models import User
    from tranibor_api.knowledge.principals import Reader

    if principal is None:
        return Reader.nobody(wired.org_id)
    if principal.startswith("user:"):
        person = User(id="live-person", email=principal.removeprefix("user:"), display_name="Live")
    else:
        person = User(id="live-person", email="live-person@example.invalid", display_name="Live")
        wired.base.index_config = {**wired.base.index_config, "everyone_principal": principal}
    return Reader(org_id=wired.org_id, user=person)


async def test_the_door_finds_the_expected_document_and_cites_its_source(wired: Wired) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.backends import router

    env = _need("ECPHORIA_LIVE_QUERY", "ECPHORIA_LIVE_EXPECT_PATH")
    async with session_scope(orgs="*") as session:
        result = await router.search(
            session, [wired.base], env["ECPHORIA_LIVE_QUERY"], k=10, reader=None, strict=True
        )
    assert not result.unavailable and not result.misconfigured
    hits = [hit for hit in result.hits if env["ECPHORIA_LIVE_EXPECT_PATH"] in hit.document_id]
    assert hits, f"{env['ECPHORIA_LIVE_EXPECT_PATH']} is not among {[h.document_id for h in result.hits]}"
    assert hits[0].source_url and hits[0].source_url.startswith("http")
    assert hits[0].knowledge_base == "corpus" and hits[0].document


async def test_the_door_gives_the_restricted_document_to_the_allowed_person_only(wired: Wired) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.backends import router

    env = _need(
        "ECPHORIA_LIVE_RESTRICTED_PATH", "ECPHORIA_LIVE_ALLOWED_PRINCIPAL", "ECPHORIA_LIVE_DENIED_PRINCIPAL"
    )
    path = env["ECPHORIA_LIVE_RESTRICTED_PATH"]
    query = (
        os.environ.get("ECPHORIA_LIVE_RESTRICTED_QUERY")
        or _need("ECPHORIA_LIVE_QUERY")["ECPHORIA_LIVE_QUERY"]
    )
    async with session_scope(orgs="*") as session:
        for label, principal, sees in (
            ("allowed", env["ECPHORIA_LIVE_ALLOWED_PRINCIPAL"], True),
            ("denied", env["ECPHORIA_LIVE_DENIED_PRINCIPAL"], False),
            ("nobody", None, False),
        ):
            reader = _reader(wired, principal)
            result = await router.search(session, [wired.base], query, k=20, reader=reader, strict=True)
            found = any(path in hit.document_id for hit in result.hits)
            document = await router.read(session, wired.base, path, None, reader=reader)
            assert found is sees, f"{label}: search {'must' if sees else 'must not'} find {path}"
            assert (document is not None) is sees, f"{label}: read {'must' if sees else 'must not'} answer"
            if sees:
                assert document is not None and document.reading.text, "the allowed person reads it"


async def test_the_door_reports_the_stats_of_the_base(wired: Wired) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.backends import router

    async with session_scope(orgs="*") as session:
        stats = await router.stats(session, wired.base)
    assert "error" not in stats and stats.get("documents", 0) > 0, stats
