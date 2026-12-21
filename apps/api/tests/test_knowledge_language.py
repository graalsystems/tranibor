"""A built-in knowledge base has a search language (S93-04).

Proven on SQLite (every run): the language reaches the in-process ranking through light explicit rules (a
plural finds its singular), a word as written stays findable in every language, a switch of language takes
effect without re-indexing, the contract refuses an unknown language, and the migration goes up and down.
The SHAPE of the PostgreSQL statement is asserted with a recording session.

Proven on a real PostgreSQL (the last section, `without_postgres`: it runs when `TRANIBOR_TEST_DATABASE_URL`
names one, as the CI's `python` and `python-postgres` jobs do): `search_tsv_lang` is filled with the base's
text-search configuration (a French base stems `factures` and `facture` to one lexeme, a `simple` base keeps
them apart and leaves the column empty), the lexical query the index runs finds the plural through a French
base and not through a simple one and still finds a word as written, a change of language re-fills the
chunks already indexed (and empties them again), and the column's GIN index exists and is usable. The
through-the-API tests below hold on both backends: on PostgreSQL with pgvector the search is `hybrid` and
its vector arm answers every query with the nearest chunks, so an answer without a hit can never be asserted
there; `_matched` reads the lexical arm instead, from the score (see it). NOT proven: the stemming of a
language other than French, a corpus larger than a few chunks (the GIN index is checked to exist and to be
usable by the planner, not for its speed), pgvector's index."""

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

from .conftest import without_postgres
from .kits.knowledge_external import alembic_config as _config
from .kits.knowledge_external import insert_base as _insert
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture, used by name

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


async def _matched(client: AsyncClient, slug: str, query: str) -> bool:
    """Whether the WORDS of the query match the base's text.

    `in-process` and `full-text` rank by words only (the fake embedder's vectors share no word of three
    letters with an unrelated query), so a hit is a match. `hybrid` (PostgreSQL with pgvector) fuses the
    words with the nearest chunks, which the vector arm gives for ANY query: there a chunk carried by
    the vector arm alone scores at most `1 / (RRF_K + 1)`, so only a chunk the words found too scores
    more."""
    answer = await client.post(f"{BASE}/{slug}/search", json={"query": query})
    assert answer.status_code == 200, answer.text
    found = answer.json()
    if found["mode"] != index.HYBRID:
        return bool(found["hits"])
    return any(hit["score"] > round(1 / (index.RRF_K + 1), 6) for hit in found["hits"])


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
    assert query_terms("Élaboration d'une facture") == [  # lang: fr-ok
        "d", "elaboration", "facture", "une", "élaboration",  # lang: fr-ok
    ], "a word as written AND folded: `search_tsv_lang` holds both forms of the text (#3084)"  # fmt: skip
    assert "_" not in "".join(query_terms("a_b c-d"))


def test_the_migration_folds_the_stored_text_as_the_search_does() -> None:
    """The revision that rebuilt `search_tsv` froze `FOLDED_SQL`: the generated column and the rows
    `fill_language` writes fold one way (#3084)."""
    import importlib

    from tranibor_api.knowledge.language import FOLDED_SQL

    migration = importlib.import_module(
        "tranibor_api.migrations.versions.20261217_1000_knowledge_search_folds_accents"
    )
    assert migration.FOLDED == FOLDED_SQL
    assert ":" not in FOLDED_SQL, "a colon in a `text()` statement would be read as a bound parameter"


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
    assert await _matched(client, "simple-base", "dossier"), "a word as written is found"
    assert not await _matched(client, "french-base", "banque"), "an unrelated word stays unmatched"
    assert await _matched(client, "french-base", "dossiers"), "the plural of a word of the text"
    assert not await _matched(client, "simple-base", "dossiers"), "no stemming in a simple base"


async def test_a_word_as_written_is_found_in_every_language(client: AsyncClient, admin: str) -> None:
    await _base(client, "french-base", language="french")
    assert await _matched(client, "french-base", "ZX-4412")
    assert await _matched(client, "french-base", "facture")


async def test_changing_the_language_takes_effect_on_the_documents_already_indexed(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.conversion import conversions

    await _base(client, "wiki")
    assert not await _matched(client, "wiki", "dossiers")
    patched = await client.patch(f"{BASE}/wiki", json={"language": "french"})
    assert patched.status_code == 200 and patched.json()["language"] == "french", patched.text
    await conversions.drain()
    assert await _matched(client, "wiki", "dossiers")
    back = await client.patch(f"{BASE}/wiki", json={"language": "simple"})
    assert back.status_code == 200
    await conversions.drain()
    assert not await _matched(client, "wiki", "dossiers")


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
    # The verbatim query asks the content words only (S88-15): `du` is a stop word.
    assert arguments["q"] == "dossier | factures"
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


# ───────────────────────────── on a real PostgreSQL ─────────────────────────────


#: Every test below runs on a PostgreSQL (migrated schema, non-superuser role, forced RLS): the lexical arm is
#: asked directly, the column and its index are read from the database.
def on_a_postgres(test: Callable[..., Any]) -> Callable[..., Any]:
    return without_postgres(pytest.mark.usefixtures("on_postgres")(test))


async def _base_id(slug: str) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str(
            (await session.execute(select(KnowledgeBase.id).where(KnowledgeBase.slug == slug))).scalar_one()
        )


async def _lexemes(slug: str) -> tuple[set[str], set[str], int]:
    """The lexemes of `search_tsv_lang` and of `search_tsv` over a base's chunks, and how many chunks
    hold NO `search_tsv_lang` (a `NULL` is not an empty vector)."""
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                text(
                    "SELECT coalesce(tsvector_to_array(c.search_tsv_lang), ARRAY[]::text[]), "
                    "tsvector_to_array(c.search_tsv), c.search_tsv_lang IS NULL "
                    "FROM knowledge_chunks c JOIN knowledge_bases b ON b.id = c.knowledge_base_id "
                    "WHERE b.slug = :slug"
                ),
                {"slug": slug},
            )
        ).all()
    assert rows, f"the base `{slug}` has no chunk"
    return (
        {lexeme for row in rows for lexeme in row[0]},
        {lexeme for row in rows for lexeme in row[1]},
        sum(bool(row[2]) for row in rows),
    )


async def _lexical(slug: str, query: str) -> list[str]:
    """What the index's lexical arm answers for a base, as the search runs it (`index._full_text`)."""
    from tranibor_api.db.session import session_scope

    base_id = await _base_id(slug)
    async with session_scope(orgs="*") as session:
        language = (
            await session.execute(text("SELECT language FROM knowledge_bases WHERE id = :b"), {"b": base_id})
        ).scalar_one()
        return await index._full_text(session, [base_id], query, None, {base_id: str(language)})


@on_a_postgres
async def test_search_tsv_lang_is_filled_with_the_text_search_configuration_of_the_base(
    client: AsyncClient, admin: str
) -> None:
    await _base(client, "simple-base")
    await _base(client, "french-base", language="french")
    stemmed, written, empty = await _lexemes("french-base")
    assert {"factur", "dossi"} <= stemmed, (
        "the French configuration stems `factures` and `facture` to one lexeme"
    )
    assert not {"factures", "dossiers"} & stemmed and empty == 0
    assert {"factures", "facture", "dossier"} <= written, "`search_tsv` keeps the words as written, as before"
    stemmed, written, empty = await _lexemes("simple-base")
    assert stemmed == set() and empty > 0, "a `simple` base leaves the column empty: nothing changes for it"
    assert {"factures", "facture"} <= written, "and `factures` and `facture` stay two words"


@on_a_postgres
async def test_the_lexical_query_finds_the_plural_through_a_french_base_and_not_a_simple_one(
    client: AsyncClient, admin: str
) -> None:
    await _base(client, "simple-base")
    await _base(client, "french-base", language="french")
    assert await _lexical("french-base", "dossiers"), "the plural of a word of the text, through French"
    assert await _lexical("french-base", "facture") == await _lexical("french-base", "factures") != []
    assert await _lexical("simple-base", "dossiers") == [], "no stemming in a simple base"
    assert await _lexical("simple-base", "dossier"), "a word as written is found by a simple base"
    assert await _lexical("french-base", "banque") == [], (
        "an unrelated word is not found, whatever the language"
    )
    for slug in ("simple-base", "french-base"):
        assert await _lexical(slug, "ZX-4412"), f"an identifier as written is found through `{slug}`"
        assert await _lexical(slug, "zx-4412"), "whatever the case of the query"


@on_a_postgres
async def test_a_base_of_another_language_does_not_lend_its_forms_to_a_simple_one(
    client: AsyncClient, admin: str
) -> None:
    """Both asked together, as a search over several bases does: the French chunk is found by the
    language's match too, the simple base's chunk only by the words as written."""
    from tranibor_api.db.session import session_scope

    await _base(client, "simple-base")
    await _base(client, "french-base", language="french")
    simple, french = await _base_id("simple-base"), await _base_id("french-base")
    async with session_scope(orgs="*") as session:
        both = await index._full_text(
            session, [simple, french], "dossiers", None, {simple: "simple", french: "french"}
        )
        verbatim = await index._full_text(
            session, [simple, french], "dossier", None, {simple: "simple", french: "french"}
        )
        owners = {
            str(i): str(b)
            for i, b in (
                await session.execute(text("SELECT id, knowledge_base_id FROM knowledge_chunks"))
            ).all()
        }
    assert {owners[key] for key in both} == {french}
    assert {owners[key] for key in verbatim} == {simple, french}


@on_a_postgres
async def test_changing_the_language_refills_the_chunks_already_indexed_and_back(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.knowledge.conversion import conversions

    await _base(client, "wiki")
    assert (await _lexemes("wiki"))[0] == set(), "a simple base: no stemmed text"
    assert await _lexical("wiki", "dossiers") == []

    patched = await client.patch(f"{BASE}/wiki", json={"language": "french"})
    assert patched.status_code == 200, patched.text
    await conversions.drain()
    stemmed, written, empty = await _lexemes("wiki")
    assert {"factur", "dossi"} <= stemmed and empty == 0, "the same chunks, refilled in place"
    assert {"factures", "dossier"} <= written, "`search_tsv`, the words as written, is not touched"
    assert await _lexical("wiki", "dossiers"), "the plural now finds the documents indexed before the switch"

    back = await client.patch(f"{BASE}/wiki", json={"language": "simple"})
    assert back.status_code == 200, back.text
    await conversions.drain()
    stemmed, _, empty = await _lexemes("wiki")
    assert stemmed == set() and empty > 0, "and empty again"
    assert await _lexical("wiki", "dossiers") == []

    again = await client.patch(f"{BASE}/wiki", json={"language": "french"})
    assert again.status_code == 200, again.text
    await conversions.drain()
    assert await _lexical("wiki", "dossiers"), "and filled again"


@on_a_postgres
async def test_the_gin_index_of_the_stemmed_text_exists_and_the_planner_can_use_it(
    client: AsyncClient, admin: str
) -> None:
    """Read as the database's superuser: the index is checked for what it is. NOT as the application
    role. There, forced row-level security puts its policy first and `@@` is not a leakproof operator,
    so PostgreSQL does not use ANY GIN index of the table (this one, nor `search_tsv`'s of S33-03): the
    lexical arm reads the rows of the bases asked, through `knowledge_base_id`'s B-tree (a finding for
    ADR 0291's scale limits, S93-09)."""
    import asyncpg

    from .conftest import PG_URL

    await _base(client, "french-base", language="french")
    connection = await asyncpg.connect(PG_URL.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        definition = await connection.fetchval(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_knowledge_chunks_search_tsv_lang'"
        )
        async with connection.transaction():
            await connection.execute("SET LOCAL enable_seqscan = off")
            plan = "\n".join(
                row[0]
                for row in await connection.fetch(
                    "EXPLAIN SELECT id FROM knowledge_chunks "
                    "WHERE search_tsv_lang @@ to_tsquery(CAST('french' AS regconfig), 'dossiers')"
                )
            )
    finally:
        await connection.close()
    assert definition is not None and "USING gin (search_tsv_lang)" in definition, definition
    assert "Bitmap Index Scan on ix_knowledge_chunks_search_tsv_lang" in plan, plan


#: A document whose words carry accents and an identifier with a hyphen (#3084).
ARCHIVED = (
    "# Registre\n\nLes éléments du dossier ZX-4412 sont archivés chaque année.\n"  # lang: fr-ok
).encode()


async def _accented_base(client: AsyncClient, slug: str, **fields: Any) -> None:
    from tranibor_api.knowledge.conversion import conversions

    created = await client.post(BASE, json={"slug": slug, "name": slug, "serving_mode": "index", **fields})
    assert created.status_code == 201, created.text
    sent = await client.post(f"{BASE}/{slug}/documents", files={"file": ("registre.md", ARCHIVED)})
    assert sent.status_code == 202, sent.text
    await conversions.drain()


@on_a_postgres
async def test_an_accented_word_is_found_by_both_spellings_as_on_sqlite(
    client: AsyncClient, admin: str
) -> None:
    """#3084: the query was folded (`words`) and the stored text was not. A `simple` base found an accented
    word by neither spelling, a French base by the accented one only, and `4412` did not find `ZX-4412`."""
    await _accented_base(client, "simple-base")
    await _accented_base(client, "french-base", language="french")
    for slug in ("simple-base", "french-base"):
        for query in ("éléments", "elements", "archivés", "archives", "annee", "année"):  # lang: fr-ok
            assert await _lexical(slug, query), f"`{query}` finds the text through `{slug}`"
        assert await _lexical(slug, "4412"), f"the number alone finds `ZX-4412` through `{slug}`"
        assert await _lexical(slug, "ZX-4412"), f"and the identifier as written, through `{slug}`"
        assert await _lexical(slug, "banque") == [], "an unrelated word is still not found"
    assert await _lexical("french-base", "élément"), "the singular, accented, through French"  # lang: fr-ok
    assert await _lexical("french-base", "element"), "and without its accents"
    assert await _lexical("simple-base", "element") == [], "a simple base does not stem"
