# SPDX-License-Identifier: Apache-2.0
"""The knowledge search folds accents and punctuation on PostgreSQL as it does on SQLite (#3084)

A query's words are folded (`embeddings.words`: no accent, punctuation read as a space); the stored text was
not. On PostgreSQL, an accented word of a `simple` base was found by neither spelling, and `4412` did not
find `ZX-4412` (the parser read `-4412` as one signed number). The generated `search_tsv` is now computed
over the folded text, and its GIN index is built again; the `search_tsv_lang` of a base of a language is
refilled with its text as written AND folded. SQLite has neither column: nothing changes there.

The downgrade computes `search_tsv` over the text as written again, and refills `search_tsv_lang` with the
text as written only; no column is dropped and no row is lost.

Revision ID: 5e1a9c3f7b20
Revises: 9a4c2e7b1d58
Create Date: 2026-12-16 18:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "5e1a9c3f7b20"
down_revision: str | None = "9a4c2e7b1d58"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "knowledge_chunks"

#: `tranibor_api.knowledge.language.FOLDED_SQL`, frozen here as this revision wrote it.
FOLDED = (
    r"regexp_replace(regexp_replace(normalize({column}, NFKD), '[\u0300-\u036f]', '', 'g'), "
    r"'[\u0021-\u002f\u003a-\u0040\u005b-\u0060\u007b-\u007e]', ' ', 'g')"
)
#: The text-search configuration of a base is named after its language (`knowledge.language.LANGUAGES`).
CONFIG = "CAST(b.language AS regconfig)"


def _search_tsv(expression: str, language_tsv: str) -> None:
    # A data step: the role that migrates is held by forced RLS, and opens every organisation.
    op.execute("SELECT set_config('app.current_orgs', '*', true)")
    # PostgreSQL 16 cannot change a generated column's expression in place: the column is added again, and
    # its index with it.
    op.execute(f"ALTER TABLE {TABLE} DROP COLUMN search_tsv")
    op.execute(
        f"ALTER TABLE {TABLE} ADD COLUMN search_tsv tsvector "
        f"GENERATED ALWAYS AS (to_tsvector('simple', {expression})) STORED"
    )
    op.execute(f"CREATE INDEX ix_{TABLE}_search_tsv ON {TABLE} USING gin (search_tsv)")
    op.execute(
        f"UPDATE {TABLE} c SET search_tsv_lang = {language_tsv} "  # noqa: S608 - constants
        "FROM knowledge_bases b WHERE b.id = c.knowledge_base_id AND b.language <> 'simple'"
    )


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        folded = FOLDED.format(column="c.text")
        _search_tsv(
            FOLDED.format(column="text"), f"to_tsvector({CONFIG}, c.text) || to_tsvector({CONFIG}, {folded})"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        _search_tsv("text", f"to_tsvector({CONFIG}, c.text)")
