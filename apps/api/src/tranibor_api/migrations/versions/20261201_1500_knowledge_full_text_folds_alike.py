# SPDX-License-Identifier: Apache-2.0
"""The knowledge full-text index folds a passage as it folds a question (S88-15, ADR 0051)

`search_tsv` was `to_tsvector('simple', text)`: accents kept, while the search stripped them from the
question, so `securite` never found `sécurité`. Both sides now go through one IMMUTABLE function,
`tranibor_search_text(text)`: lower case, accents removed, and a final `s` dropped from a word of four
letters or more (`politiques` finds `politique`; both sides alike, so `process` -> `proces` is harmless).
The accents are removed by `unaccent`, created here if the migrating role may (it is a trusted
extension: the owner of the database may); without it, by a `translate` over the Latin letters, which
the migration logs. The generated column is dropped and added again (PostgreSQL 16 cannot change a
generated expression): every existing chunk is folded by the upgrade itself, with no reindex.

The downgrade drops the function and gives `search_tsv` back its former expression; it leaves
`unaccent` installed, as another object of the database may use it. PostgreSQL only: SQLite has no
`search_tsv` and ranks in the process.

Revision ID: 81e0c428d945
Revises: 3a8e0c5d7b21
Create Date: 2026-12-01 15:00:00+00:00
"""

from __future__ import annotations

import logging
import unicodedata
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "81e0c428d945"
down_revision: str | None = "3a8e0c5d7b21"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "knowledge_chunks"
FUNCTION = "tranibor_search_text"
logger = logging.getLogger("alembic.knowledge")

#: A final `s` off a word of four letters or more: the plural of most English and French nouns.
_PLURAL = r"regexp_replace(lower({inner}), '([[:alnum:]]{{3,}})s\M', '\1', 'g')"


def _latin_letters() -> tuple[str, str]:
    """`translate`'s two strings: each Latin letter with a diacritic, and its letter without it.

    Written from the Unicode decompositions (stable for these blocks), plus the letters that do not
    decompose but `unaccent` maps all the same."""
    accented, plain = [], []
    for point in range(0xC0, 0x250):
        letter = chr(point)
        base = "".join(c for c in unicodedata.normalize("NFKD", letter) if c.isascii() and c.isalpha())
        if len(base) == 1 and base != letter:
            accented.append(letter)
            plain.append(base)
    for letter, base in zip("øØđĐłŁħĦ", "oOdDlLhH", strict=True):
        accented.append(letter)
        plain.append(base)
    return "".join(accented), "".join(plain)


def fold_sql(unaccent_schema: str | None, name: str = FUNCTION) -> str:
    """The function: `unaccent` when the database has it, a `translate` otherwise (`name` for a test)."""
    if unaccent_schema is not None:
        inner = f"{unaccent_schema}.unaccent('{unaccent_schema}.unaccent'::regdictionary, t)"
    else:
        accented, plain = _latin_letters()
        inner = f"translate(t, '{accented}', '{plain}')"
        for ligature, letters in (("œ", "oe"), ("Œ", "OE"), ("æ", "ae"), ("Æ", "AE"), ("ß", "ss")):
            inner = f"replace({inner}, '{ligature}', '{letters}')"
    return (
        f"CREATE OR REPLACE FUNCTION {name}(t text) RETURNS text "
        "LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$ SELECT " + _PLURAL.format(inner=inner) + " $$"
    )


def _unaccent_schema() -> str | None:
    """Creates `unaccent` if this role may; the schema it lives in, or `None`."""
    bind = op.get_bind()
    try:
        with bind.begin_nested():
            bind.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS unaccent")
    except sa.exc.DBAPIError as exc:
        logger.warning(
            "unaccent unavailable (%s): the knowledge index folds the Latin letters by translate", exc.orig
        )
    schema = bind.exec_driver_sql(
        "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
        "WHERE e.extname = 'unaccent'"
    ).scalar()
    return str(schema) if schema is not None else None


def _search_tsv(expression: str) -> None:
    op.execute(f"DROP INDEX IF EXISTS ix_{TABLE}_search_tsv")
    op.execute(f"ALTER TABLE {TABLE} DROP COLUMN IF EXISTS search_tsv")
    op.execute(
        f"ALTER TABLE {TABLE} ADD COLUMN search_tsv tsvector GENERATED ALWAYS AS ({expression}) STORED"
    )
    op.execute(f"CREATE INDEX ix_{TABLE}_search_tsv ON {TABLE} USING gin (search_tsv)")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(fold_sql(_unaccent_schema()))
    _search_tsv(f"to_tsvector('simple', {FUNCTION}(text))")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    _search_tsv("to_tsvector('simple', text)")
    op.execute(f"DROP FUNCTION IF EXISTS {FUNCTION}(text)")
