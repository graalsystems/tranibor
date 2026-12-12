"""A built-in knowledge base has a search language (S93-04).

Proven here, on SQLite: the language reaches the in-process ranking through light explicit rules (a plural
finds its singular), a word as written stays findable in every language, a switch of language takes effect
without re-indexing, the contract refuses an unknown language, and the migration goes up and down. NOT proven
here: PostgreSQL's real stemming, the `search_tsv_lang` column and its GIN index (no PostgreSQL with
pgvector on the machine that wrote this): only the SHAPE of the SQL is asserted, with a recording session."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from typing import Any

import pytest
from alembic import command
from httpx import AsyncClient
from sqlalchemy import create_engine, inspect, text
from tranibor_api.config import get_settings
from tranibor_api.knowledge import index
from tranibor_api.knowledge.language import LANGUAGES, config_of, query_terms, stem, tokens

from .kits.knowledge_external import alembic_config as _config
from .kits.knowledge_external import insert_base as _insert

BASE = "/api/v1/orgs/northwind/knowledge"
INVOICES = (
    b"# Comptabilite\n\n## Factures\n\n"
    b"Les factures des clients sont archivees pendant dix ans. "  # lang: fr-ok
    b"Le dossier ZX-4412 contient la facture initiale.\n"  # lang: fr-ok
)


async def _base(client: AsyncClient, slug: str, **fields: Any) -> None:
    from tranibor_api.knowledge.conversion import conversions

    created = await client.post(BASE, json={"slug": slug, "name": slug, "serving_mode": "index", **fields})
    assert created.status_code == 201, created.text
    sent = await client.post(f"{BASE}/{slug}/documents", files={"file": ("compta.md", INVOICES)})
    assert sent.status_code == 202, sent.text
    await conversions.drain()


async def _found(client: AsyncClient, slug: str, query: str) -> bool:
    answer = await client.post(f"{BASE}/{slug}/search", json={"query": query})
    assert answer.status_code == 200, answer.text
    return bool(answer.json()["hits"])


# ───────────────────────────── units ─────────────────────────────


def test_every_language_maps_to_a_configuration_and_an_unknown_one_reads_as_simple() -> None:
    assert set(LANGUAGES) >= {
        "simple", "french", "english", "german", "spanish", "italian", "dutch", "portuguese",
    }  # fmt: skip
    assert all(config_of(name) == name for name in LANGUAGES)
    assert config_of("klingon") == "simple"


@pytest.mark.parametrize(
    ("language", "singular", "plural"),
    [
        ("french", "facture", "factures"),
        ("french", "cheval", "chevaux"),
        ("english", "policy", "policies"),
        ("english", "invoice", "invoices"),
        ("german", "rechnung", "rechnungen"),
        ("spanish", "factura", "facturas"),
        ("italian", "fattura", "fatture"),
        ("dutch", "rekening", "rekeningen"),
        ("portuguese", "fatura", "faturas"),
    ],
)
def test_a_plural_and_its_singular_share_a_normal_form(language: str, singular: str, plural: str) -> None:
    assert stem(singular, language) == stem(plural, language)


def test_a_word_is_kept_as_written_next_to_its_normal_form_and_simple_changes_nothing() -> None:
    assert tokens("Factures ÉLABORÉES", "simple") == ["factures", "elaborees"]  # lang: fr-ok
    french = tokens("Factures", "french")
    assert "factures" in french and "factur" in french, "verbatim stays findable"
    assert tokens("ZX-4412", "french") == ["zx", "4412"]
    assert query_terms("Élaboration d'une facture") == ["d", "facture", "une", "élaboration"]  # lang: fr-ok
    assert "_" not in "".join(query_terms("a_b c-d"))


def test_bm25_reads_each_document_in_the_language_of_its_base() -> None:
    from tranibor_api.knowledge.index import bm25

    documents = {"fr": "la facture du client", "en": "the invoice of the customer"}  # lang: fr-ok
    assert bm25("factures", documents) == [], "simple: no stemming, as before"
    assert bm25("factures", documents, languages={"fr": "french"}) == ["fr"]
    assert bm25("invoices", documents, languages={"fr": "french"}) == [], "english is not asked"
    assert bm25("invoices", documents, languages={"en": "english"}) == ["en"]
    one = {"fr": "la facture du client"}  # lang: fr-ok
    assert bm25("facture", one, languages={"fr": "french"}) == ["fr"], "verbatim"


# ───────────────────────────── through the API ─────────────────────────────


async def test_a_french_base_finds_the_plural_of_a_word_a_simple_base_does_not(
    client: AsyncClient, admin: str
) -> None:
    await _base(client, "simple-base")
    await _base(client, "french-base", language="french")
    assert (await client.get(f"{BASE}/simple-base")).json()["language"] == "simple"
    assert (await client.get(f"{BASE}/french-base")).json()["language"] == "french"
    assert await _found(client, "simple-base", "dossier"), "a word as written is found"
    assert not await _found(client, "french-base", "banque"), "an unrelated word stays unmatched"
    assert await _found(client, "french-base", "dossiers"), "the plural of a word of the text"
    assert not await _found(client, "simple-base", "dossiers"), "no stemming in a simple base"


async def test_a_word_as_written_is_found_in_every_language(client: AsyncClient, admin: str) -> None:
    await _base(client, "french-base", language="french")
    assert await _found(client, "french-base", "ZX-4412")
    assert await _found(client, "french-base", "facture")


async def test_changing_the_language_takes_effect_on_the_documents_already_indexed(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.conversion import conversions

    await _base(client, "wiki")
    assert not await _found(client, "wiki", "dossiers")
    patched = await client.patch(f"{BASE}/wiki", json={"language": "french"})
    assert patched.status_code == 200 and patched.json()["language"] == "french", patched.text
    await conversions.drain()
    assert await _found(client, "wiki", "dossiers")
    back = await client.patch(f"{BASE}/wiki", json={"language": "simple"})
    assert back.status_code == 200
    await conversions.drain()
    assert not await _found(client, "wiki", "dossiers")


async def test_an_unknown_language_is_refused_and_an_external_base_takes_none(
    client: AsyncClient, admin: str
) -> None:
    refused = await client.post(BASE, json={"slug": "bad", "name": "Bad", "language": "klingon"})
    assert refused.status_code == 422
    await _base(client, "wiki")
    assert (await client.patch(f"{BASE}/wiki", json={"language": "klingon"})).status_code == 422
    external = await client.post(
        BASE,
        json={
            "slug": "ext",
            "name": "Ext",
            "serving_mode": "index",
            "index_backend": "external",
            "index_connector": "idx",
            "index_config": {"project": "kb"},
            "language": "french",
        },
    )
    assert external.status_code == 422 and "built-in" in external.text


# ───────────────────────────── the PostgreSQL statement (shape only) ─────────────────────────────


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, statement: Any, arguments: dict[str, Any]) -> list[tuple[str, float]]:
        self.calls.append((str(statement), dict(arguments)))
        return []


async def test_a_language_base_asks_both_matches_and_a_simple_base_only_the_verbatim_one() -> None:
    recorder = _Recorder()
    await index._full_text(
        recorder,  # type: ignore[arg-type]
        ["b-fr", "b-simple"],
        "Factures du dossier",
        None,
        {"b-fr": "french", "b-simple": "simple"},
    )
    by_bases = {tuple(arguments["bases"]): (sql, arguments) for sql, arguments in recorder.calls}
    sql, arguments = by_bases[("b-fr",)]
    assert "search_tsv @@ qs OR search_tsv_lang @@ ql" in sql and "CAST(:config AS regconfig)" in sql
    assert arguments["config"] == "french" and arguments["ql"] == "dossier | du | factures"
    assert arguments["q"] == "dossier | du | factures"
    sql, arguments = by_bases[("b-simple",)]
    assert "search_tsv_lang" not in sql and "config" not in arguments


async def test_a_search_over_simple_bases_is_one_unchanged_statement() -> None:
    recorder = _Recorder()
    await index._full_text(recorder, ["a", "b"], "facture", None, None)  # type: ignore[arg-type]
    assert len(recorder.calls) == 1 and "search_tsv_lang" not in recorder.calls[0][0]


# ───────────────────────────── the migration ─────────────────────────────


def test_the_language_migration_goes_up_and_down_on_sqlite(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "language.db"
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    get_settings.cache_clear()
    url = f"sqlite:///{database}"
    engine = create_engine(url)

    def work(step: Callable[[Any], Any]) -> Any:
        with engine.begin() as connection:
            return step(connection)

    def columns(connection: Any) -> set[str]:
        return {c["name"] for c in inspect(connection).get_columns("knowledge_bases")}

    try:
        command.upgrade(_config(url), "9d2f6b8a4c13")
        work(
            lambda c: c.execute(
                text(
                    "INSERT INTO organizations (id, slug, name, settings, created_at, updated_at) "
                    "VALUES ('o1', 'northwind', 'V', '{}', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        )
        work(lambda c: _insert(c, "b1", "before"))
        assert "language" not in work(columns)
        command.upgrade(_config(url), "a4c8e2f61b57")
        assert "language" in work(columns)
        languages = work(lambda c: c.execute(text("SELECT language FROM knowledge_bases")).all())
        assert [row[0] for row in languages] == ["simple"], "a base made before searches as it always did"
        command.downgrade(_config(url), "9d2f6b8a4c13")
        assert "language" not in work(columns)
        assert work(lambda c: c.execute(text("SELECT slug FROM knowledge_bases")).all()) == [("before",)]
    finally:
        engine.dispose()
        get_settings.cache_clear()
