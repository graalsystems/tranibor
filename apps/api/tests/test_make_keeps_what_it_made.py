# SPDX-License-Identifier: Apache-2.0
"""What a make writes is kept (S63-154, ADR 0295 §6 as amended; found in production on 2026-12-21): a deck a
make wrote was absent from its owner's Artifacts page, which lists only what they kept, though they had
confirmed the make that wrote it. The make's delivery keeps the head it writes, with one audit row by the
platform, and its owner may still unkeep it. The data is invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them
from __future__ import annotations

from pathlib import Path

from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.make_jobs import (
    DECK,
    _conversation,
    _deliver,
    _job,
    _revisions,
    _started,
    checker,  # noqa: F401
    store,  # noqa: F401
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

API = "/api/v1"


async def test_what_a_make_wrote_is_listed_with_the_artifacts_its_owner_kept(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _house(client)
    conversation = await _conversation(client)
    item = await _started(client, conversation)
    await _job(item.id, {"Weekly-review.pptx": ("pptx", DECK)})
    await _deliver()
    await _deliver()
    deck = (await _revisions(conversation))["Weekly-review.pptx"]

    listed = await client.get(f"{API}/me/artifacts", params={"kept": "true"})
    assert listed.status_code == 200, listed.text
    (kept,) = [a for a in listed.json()["items"] if a["id"] == deck.head_id]
    assert kept["kept"] is True
    async with session_scope(orgs="*") as session:
        rows = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "artifact.keep", AuditLog.target_id == deck.head_id
                    )
                )
            )
            .scalars()
            .all()
        )
    (row,) = rows
    assert row.payload.get("why") == "made"

    # Its owner may still let it go with its discussion, as any artifact they kept.
    unkept = await client.delete(f"{API}/artifacts/{deck.head_id}/keep")
    assert unkept.status_code in {200, 204}, unkept.text
    listed = await client.get(f"{API}/me/artifacts", params={"kept": "true"})
    assert deck.head_id not in {a["id"] for a in listed.json()["items"]}
