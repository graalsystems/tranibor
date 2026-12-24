"""The age of the signed checkpoints (ADR 0363): the moment `/metrics` serves and what `audit verify` says."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from .kits.audit_chain import new_key

T = datetime(2026, 12, 1, tzinfo=UTC)


def _sample() -> float | None:
    from tranibor_api import metrics

    name = "tranibor_audit_checkpoint_timestamp_seconds "
    found = [line for line in metrics.expose().decode().splitlines() if line.startswith(name)]
    return float(found[0].removeprefix(name)) if found else None


async def test_the_metric_is_the_least_recently_signed_chain(app: Any) -> None:
    from tranibor_api import metrics
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import AuditChainHead, AuditCheckpoint, AuditLog, Organization
    from tranibor_api.db.session import session_scope

    if not get_settings().is_sqlite:
        pytest.skip("places and heads are written by hand: PostgreSQL's trigger writes its own")

    def entry(org_id: str | None, seq: int, days: int) -> AuditLog:
        return AuditLog(org_id=org_id, seq=seq, action="a.thing", payload={}, ts=T + timedelta(days=days))

    def signed(org_id: str | None, days: int) -> AuditCheckpoint:
        return AuditCheckpoint(
            org_id=org_id, seq=1, hash="0" * 64, kind="signed", created_at=T + timedelta(days=days)
        )

    await metrics.refresh()
    assert _sample() is None, "no chain, no sample"
    async with session_scope(orgs="*") as session:
        organisation = Organization(slug="acme", name="Acme")
        session.add(organisation)
        await session.flush()
        session.add_all([AuditChainHead(chain="", seq=1, hash="0" * 64), entry(None, 1, 0)])
        session.add_all(
            [
                AuditChainHead(chain=organisation.id, org_id=organisation.id, seq=2, hash="0" * 64),
                entry(organisation.id, 2, 9),
                entry(organisation.id, 1, 3),
            ]
        )
        # The platform's chain is signed twice; the organisation's never: it counts from its first entry.
        session.add_all([signed(None, 5), signed(None, 7)])
    await metrics.refresh()
    assert _sample() == (T + timedelta(days=3)).timestamp()
    async with session_scope(orgs="*") as session:
        session.add(signed(organisation.id, 20))
    await metrics.refresh()
    assert _sample() == (T + timedelta(days=7)).timestamp()


def test_verify_says_the_last_signed_checkpoint_and_its_age() -> None:
    from tranibor_api.admin_cli import _line
    from tranibor_api.audit_chain import GENESIS, ChainWalker, link_hash, sign

    from .kits.audit_chain import ORG, unlinked

    link = unlinked(1)
    hash_ = link_hash(GENESIS, link)
    key = new_key()
    now = datetime.now(UTC)
    checkpoints = [sign(ORG, 1, hash_, now - timedelta(days=days), key) for days in (3, 30)]
    walker = ChainWalker(ORG, "acme", checkpoints)
    assert walker.feed(type(link)(**{**link.__dict__, "prev_hash": GENESIS, "hash": hash_}))
    report = walker.finish((1, hash_))
    said = report.as_dict()
    assert said["last_signed_seq"] == 1
    assert said["last_signed_at"].startswith(f"{now - timedelta(days=3):%Y-%m-%d}")
    assert "(3 days ago)" in _line(report)
    unsigned = ChainWalker(ORG, "acme").finish(None)
    assert unsigned.as_dict()["last_signed_at"] is None
    assert "no signed checkpoint" in _line(unsigned)
