# SPDX-License-Identifier: Apache-2.0
"""Full text on PostgreSQL asks a question's content words, never its stop words (S88-15).

Joined word by word with `|`, a French question asked for its articles as much as for its subject, and
`ts_rank_cd` ranked a passage of `de la de la` above the one that answered. The in-process ranking of SQLite
is BM25, which weighs a word every chunk holds at almost nothing, so only a real PostgreSQL shows it: the
ranking tests run where `TRANIBOR_TEST_DATABASE_URL` names one, as the CI's `python` job does.

Folding accents on both sides (#3084) and finding a word's other forms through a base's language (S93-04)
came to main after S88-15 was written; the last test keeps a French question over a `french` base honest.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_api.knowledge.embeddings import words
from tranibor_api.knowledge.terms import STOPWORDS, content_words

from .conftest import without_postgres

#: One passage per document, titled so that the title asks nothing of the questions below.
DOCUMENTS = (
    ("access.md", "# Note A\n\nLa politique de sécurité impose une revue des accès.\n"),  # lang: fr-ok
    ("noise.md", "# Note B\n\nDe la, de la, de la, de la et de la : des des des, la la la.\n"),  # lang: fr-ok
    ("crypto.md", "# Note C\n\nLe chiffrement des disques utilise les clés du coffre.\n"),  # lang: fr-ok
)


async def _indexed_base(monkeypatch: pytest.MonkeyPatch, language: str = "simple") -> None:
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
            org_id=org.id, slug="kb", name="KB", scope="org", projects=[], groups=[], serving_mode="index",
            language=language,
        )  # fmt: skip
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
async def test_stop_words_never_drive_the_rank(pg_app: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    await _indexed_base(monkeypatch)
    found = await _found("Comment fonctionne le chiffrement de la base ?")  # lang: fr-ok
    assert found[:1] == ["crypto.md"], f"`chiffrement` ranks first, not the stop words: {found}"
    assert "noise.md" not in found, "a passage made of `de la` answers no question"
    # A question of stop words alone asks the full text nothing.
    assert await _found("de la des") == []  # lang: fr-ok


@without_postgres
async def test_a_french_question_over_a_french_base_finds_its_passage(
    pg_app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _indexed_base(monkeypatch, language="french")
    assert await _found("securite") == ["access.md"], "the question without accents finds `sécurité`"
    assert await _found("politiques") == ["access.md"], "the plural finds the singular"
    found = await _found("Quelle est la politique de sécurité ?")  # lang: fr-ok
    assert found[:1] == ["access.md"] and "noise.md" not in found, found


def test_a_question_asks_its_content_words() -> None:
    question = "Quelle est la politique de sécurité de l'entreprise pour les données ?"  # lang: fr-ok
    assert content_words(words(question)) == ["donnees", "entreprise", "politique", "securite"]
    assert content_words(words("What is the retention of the logs, and who owns it?")) == [
        "logs",
        "owns",
        "retention",
    ]
    assert content_words(words("de la, et des")) == []  # lang: fr-ok
    assert {"or", "and", "le", "la", "de"} <= STOPWORDS
