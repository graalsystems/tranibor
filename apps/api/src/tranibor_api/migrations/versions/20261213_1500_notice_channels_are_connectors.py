# SPDX-License-Identifier: Apache-2.0
"""A notice channel is the name of a connector (S94-02, ADR 0294 §2)

`organizations.settings["notice_connectors"]` was `{"teams": <name>, "slack": <name>, "email": <name>}` and
becomes the ordered list of those names; `notice_channels.channels` held `teams`, `slack` and `email` and holds
the names that carried them, `web_push` unchanged. A word nothing carried is dropped, since it reached nobody; an
order left with nothing by that is deleted, so the person has the organisation's order and not "tell me nowhere".
`personal_notices.channel` is widened to a connector's name; a notice still queued starts its channels again.

The downgrade turns each name back into the word of its connector's type, keeps the first of each, and drops
the names of any other type.

Revision ID: b7e3c95d1a24
Revises: c7d1a5e93f28
Create Date: 2026-12-13 15:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from tranibor_api.db.base import Json

revision: str = "b7e3c95d1a24"
down_revision: str | Sequence[str] | None = "c7d1a5e93f28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SETTING = "notice_connectors"
WEB_PUSH = "web_push"
#: The channels of before, in their order, and the connector type each one was.
WORD_OF = {("chat", "teams"): "teams", ("chat", "slack"): "slack", ("notify", "email"): "email"}
WORDS = tuple(WORD_OF.values())

organizations = sa.table("organizations", sa.column("id", sa.String), sa.column("settings", Json()))
connectors = sa.table(
    "org_connectors",
    sa.column("org_id", sa.String),
    sa.column("name", sa.String),
    sa.column("kind", sa.String),
    sa.column("type", sa.String),
)
orders = sa.table(
    "notice_channels",
    sa.column("id", sa.String),
    sa.column("org_id", sa.String),
    sa.column("channels", Json()),
)
notices = sa.table(
    "personal_notices",
    sa.column("id", sa.String),
    sa.column("org_id", sa.String),
    sa.column("status", sa.String),
    sa.column("channel", sa.String),
    sa.column("channel_index", sa.Integer),
    sa.column("attempts", sa.Integer),
)


def _every_organisation() -> None:
    """The chart migrates as the API's role, under forced row-level security: without this, zero rows."""
    if op.get_bind().dialect.name == "postgresql":
        op.execute("SELECT set_config('app.current_orgs', '*', true)")


def _rewrite_orders(translate: Callable[[str, str], str | None]) -> None:
    bind = op.get_bind()
    for row_id, org_id, channels in bind.execute(sa.select(orders)).all():
        before = list(channels or [])
        after = list(dict.fromkeys(n for c in before if (n := translate(org_id, c)) is not None))
        if before and not after:
            bind.execute(orders.delete().where(orders.c.id == row_id))
        elif after != before:
            bind.execute(orders.update().where(orders.c.id == row_id).values(channels=after))


def _start_queued_again() -> None:
    op.get_bind().execute(
        notices.update().where(notices.c.status == "queued").values(channel_index=0, attempts=0)
    )


def upgrade() -> None:
    _every_organisation()
    with op.batch_alter_table("personal_notices") as batch:
        batch.alter_column("channel", existing_type=sa.String(16), type_=sa.String(64), existing_nullable=True)
    bind = op.get_bind()
    carried: dict[str, dict[str, str]] = {}
    for org_id, settings in bind.execute(sa.select(organizations)).all():
        stored = (settings or {}).get(SETTING)
        if not isinstance(stored, dict):
            continue
        named = {w: stored[w] for w in WORDS if isinstance(stored.get(w), str) and stored[w]}
        carried[org_id] = named
        bind.execute(
            organizations.update()
            .where(organizations.c.id == org_id)
            .values(settings={**settings, SETTING: list(dict.fromkeys(named.values()))})
        )

    def name_of(org_id: str, channel: str) -> str | None:
        return channel if channel == WEB_PUSH else carried.get(org_id, {}).get(channel)

    _rewrite_orders(name_of)
    _start_queued_again()


def downgrade() -> None:
    _every_organisation()
    bind = op.get_bind()
    words: dict[str, dict[str, str]] = {}
    for org_id, name, kind, type_name in bind.execute(sa.select(connectors)).all():
        if (kind, type_name) in WORD_OF:
            words.setdefault(org_id, {})[name] = WORD_OF[(kind, type_name)]
    for org_id, settings in bind.execute(sa.select(organizations)).all():
        stored = (settings or {}).get(SETTING)
        if not isinstance(stored, list):
            continue
        before: dict[str, Any] = {}
        for name in stored:
            word = words.get(org_id, {}).get(name)
            if word is not None:
                before.setdefault(word, name)
        bind.execute(
            organizations.update()
            .where(organizations.c.id == org_id)
            .values(settings={**settings, SETTING: before})
        )

    def word_of(org_id: str, channel: str) -> str | None:
        return channel if channel == WEB_PUSH else words.get(org_id, {}).get(channel)

    _rewrite_orders(word_of)
    _start_queued_again()
    sent = sa.select(notices.c.id, notices.c.org_id, notices.c.channel).where(notices.c.channel.is_not(None))
    for row_id, org_id, channel in bind.execute(sent).all():
        if (word := word_of(org_id, channel)) != channel:
            bind.execute(notices.update().where(notices.c.id == row_id).values(channel=word))
    with op.batch_alter_table("personal_notices") as batch:
        batch.alter_column("channel", existing_type=sa.String(64), type_=sa.String(16), existing_nullable=True)
