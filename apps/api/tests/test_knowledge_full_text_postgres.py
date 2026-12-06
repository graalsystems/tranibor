"""French full text on PostgreSQL: one fold on both sides, a query of content words (S88-15).

The index was `to_tsvector('simple', text)`, accents kept, while the question was stripped of its
accents and every one of its words ORed: `securite` found no `sécurité`, `politiques` no `politique`,
and a passage of `de la de la` outranked the one that answered. The in-process ranking of SQLite
folds both sides in Python, so only a real PostgreSQL shows it: these tests run where
`TRANIBOR_TEST_DATABASE_URL` names one, as the CI's `python` job does.
"""

from __future__ import annotations

from typing import Any

import pytest

from .conftest import PG_URL, without_postgres

#: One passage per document, titled so that the title asks nothing of the questions below.
DOCUMENTS = (
    ("access.md", "# Note A\n\nLa politique de sécurité impose une revue des accès.\n"),  # lang: fr-ok
    ("noise.md", "# Note B\n\nDe la, de la, de la, de la et de la : des des des, la la la.\n"),  # lang: fr-ok
    ("crypto.md", "# Note C\n\nLe chiffrement des disques utilise les clés du coffre.\n"),  # lang: fr-ok
)


async def _indexed_base(monkeypatch: pytest.MonkeyPatch) -> None:
    """The three documents indexed in one base of organisation `a`, full-text only (no embedder)."""
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge import index

    monkeypatch.setattr(index, "get_embedder", lambda: None)
    async with session_scope(orgs="*") as session:
        org = Organization(slug="a", name="A")
        session.add(org)
        await session.flush()
        base = KnowledgeBase(
            org_id=org.id, slug="kb", name="KB", scope="org", projects=[], groups=[], serving_mode="index"
        )
        session.add(base)
        await session.flush()
        ids = []
        for name, markdown in DOCUMENTS:
            document = KnowledgeDocument(
                org_id=org.id, knowledge_base_id=base.id, filename=name, title=name.removesuffix(".md"),
                mime="text/markdown", size_bytes=len(markdown), digest=f"sha256:{name}", markdown=markdown,
                status="ready",
            )  # fmt: skip
            session.add(document)
            await session.flush()
            ids.append(document.id)
    for document_id in ids:
        assert await index.index_document("a", document_id) == 1


async def _found(question: str) -> list[str]:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.index import search

    async with session_scope(orgs=["a"]) as session:
        base = (await session.execute(select(KnowledgeBase))).scalar_one()
        result = await search(session, [base], question)
    assert result.mode == "full-text"
    return [hit.filename for hit in result.hits]


@without_postgres
async def test_a_french_question_finds_its_passage_whatever_its_accents_and_plurals(
    pg_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _indexed_base(monkeypatch)
    assert await _found("securite") == ["access.md"], "the question without accents finds `sécurité`"
    assert await _found("SÉCURITÉ") == ["access.md"], "and with them, in capitals"  # lang: fr-ok
    assert await _found("politiques") == ["access.md"], "the plural finds the singular"
    # The singular finds the plural, elided or not.
    assert await _found("revues d'acces") == ["access.md"]  # lang: fr-ok


@without_postgres
async def test_stop_words_never_drive_the_rank(pg_app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await _indexed_base(monkeypatch)
    found = await _found("Comment fonctionne le chiffrement de la base ?")  # lang: fr-ok
    assert found[:1] == ["crypto.md"], f"`chiffrement` ranks first, not the stop words: {found}"
    assert "noise.md" not in found, "a passage made of `de la` answers no question"
    # A question of stop words alone asks the full text nothing.
    assert await _found("de la des") == []  # lang: fr-ok


async def _fold(function: str, value: str) -> str:
    import asyncpg

    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        return str(await connection.fetchval(f"SELECT {function}($1)", value))
    finally:
        await connection.close()


@without_postgres
async def test_the_fold_without_unaccent_folds_the_latin_letters_alike(pg_app: Any) -> None:
    """A database where the migrating role could not create `unaccent` gets a `translate` instead: the
    same answer for the letters of the European languages."""
    from alembic.script import ScriptDirectory
    from tranibor_api.migrate import configuration

    from .conftest import _administer

    migration = ScriptDirectory.from_config(configuration()).get_revision("81e0c428d945")
    assert migration is not None
    fallback = "tranibor_search_text_latin"
    await _administer(PG_URL, migration.module.fold_sql(None, fallback))
    try:
        for value in (
            "La politique de SÉCURITÉ, les données : été, où, Noël, garçon, cœur",  # lang: fr-ok
            "Straße, Ærø, Łódź, Ångström, São Paulo, Ibáñez, Dvořák",  # lang: fr-ok
        ):
            assert await _fold(fallback, value) == await _fold("tranibor_search_text", value)
        folded = await _fold(fallback, "Les Politiques de Sécurité")  # lang: fr-ok
        assert folded == "les politique de securite"  # lang: fr-ok
    finally:
        await _administer(PG_URL, f"DROP FUNCTION {fallback}(text)")


def test_a_question_asks_its_content_words_accents_kept() -> None:
    from tranibor_api.knowledge.terms import full_text_query, query_terms

    question = "Quelle est la politique de sécurité de l'entreprise pour les données ?"  # lang: fr-ok
    assert query_terms(question) == ["politique", "sécurité", "entreprise", "données"]  # lang: fr-ok
    assert query_terms("What is the retention of the logs, and who owns it?") == ["retention", "logs", "owns"]
    assert full_text_query("de la, et des") == ""  # lang: fr-ok
    assert full_text_query("TLS or SSL") == "tls or ssl", "`or` is a stop word: never a term of the query"
