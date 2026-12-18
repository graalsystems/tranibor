# SPDX-License-Identifier: Apache-2.0
"""A knowledge chunk records the model that computed its vector (#2854)

`knowledge_chunks.embedding_model`. A search compared the query's vector with every stored vector of the same
dimension: after a change of the deployment's embedding model to another of the same dimension, it compared
vectors of two models and ranked noise without an error. A search now compares only the vectors of its own
model, ranks the others by their words and says so, until the base is reindexed.

The chunks that already hold a vector are marked with the model the deployment embeds with now (the
`embed` profile, else `TRANIBOR_KNOWLEDGE_EMBEDDING_MODEL`; the fake embedder's under `TRANIBOR_FAKES=1`):
the one they were most likely computed with, since a change of model already asked for a reindex. The
downgrade drops the column.

Revision ID: 7b4d2e9a1c63
Revises: 5e1a9c3f7b20
Create Date: 2026-12-16 19:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "7b4d2e9a1c63"
down_revision: str | None = "5e1a9c3f7b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "knowledge_chunks"


def _current_model() -> str:
    from tranibor_api.config import get_settings
    from tranibor_api.knowledge.embeddings import embedding_model, get_embedder

    settings = get_settings()
    embedder = get_embedder(settings)
    return embedder.model if embedder is not None else embedding_model(settings)


def upgrade() -> None:
    bind = op.get_bind()
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("embedding_model", sa.String(200), nullable=True))
    held = "embedding IS NOT NULL"
    if bind.dialect.name == "postgresql":
        # A data step: the role that migrates is held by forced RLS, and opens every organisation.
        op.execute("SELECT set_config('app.current_orgs', '*', true)")
        vector = bind.execute(
            sa.text(
                "SELECT 1 FROM information_schema.columns "
                "WHERE table_name = 'knowledge_chunks' AND column_name = 'embedding_vec'"
            )
        ).scalar()
        if vector:
            held = "(embedding IS NOT NULL OR embedding_vec IS NOT NULL)"
    bind.execute(
        sa.text(f"UPDATE {TABLE} SET embedding_model = :model WHERE {held}"),  # noqa: S608 - constants
        {"model": _current_model()},
    )


def downgrade() -> None:
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_column("embedding_model")
