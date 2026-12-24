"""The farewell and the scheduled checkpoint on PostgreSQL's own chain (ADR 0363).

The verifications are the ones the documentation hands a third party, run as they are written there.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tranibor_adapters.fakes.storage import FakeObjectStore

from .conftest import without_postgres
from .kits.audit_chain import new_key
from .kits.audit_chain_postgres import fetch, two_organisations, verify_chain, write_entry

pytestmark = without_postgres

DOC = Path(__file__).resolve().parents[3] / "docs" / "deployment.md"


@pytest.fixture
async def orgs(pg_app: Any) -> dict[str, str]:
    return await two_organisations()


@pytest.fixture
def store() -> Any:
    from tranibor_api.object_store import use_object_store

    kept = FakeObjectStore("memory://tranibor")
    use_object_store(kept)
    yield kept
    use_object_store(None)


def _documented(heading: str, tmp_path: Path, *arguments: str) -> str:
    """Runs the Python block under `heading` of the deployment guide."""
    section = DOC.read_text(encoding="utf-8").split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]
    script = tmp_path / "documented.py"
    script.write_text(re.search(r"```python\n(.*?)```", section, re.S)[1], encoding="utf-8")  # type: ignore[index]
    done = subprocess.run(
        [sys.executable, str(script), *arguments], capture_output=True, text=True, check=False
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


async def test_the_farewell_verifies_as_documented(
    orgs: dict[str, str],
    store: FakeObjectStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.audit_farewell import record_organisation_deletion, seal_organisation_audit

    monkeypatch.setattr("tranibor_api.services.audit_farewell.PART_ENTRIES", 2)
    for n in range(4):
        await write_entry(["b"], orgs["b"], "b.thing", n=n, note='é "quoted"')  # lang: fr-ok
    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, orgs["b"])
        assert organisation is not None
        farewell = await seal_organisation_audit(session, None, organisation)
        await session.delete(organisation)
        await session.flush()
        await record_organisation_deletion(session, None, farewell)
    files = []
    for number, key in enumerate(farewell.parts):
        files.append(tmp_path / f"audit-{number}.ndjson")
        files[-1].write_bytes(await store.get(key))
    said = _documented("Deleting an organisation keeps its audit log", tmp_path, *map(str, files)).split()
    assert said == [farewell.sha256, farewell.last_hash]
    assert (farewell.entries, farewell.last_seq) == (5, 5)
    [(payload,)] = await fetch("SELECT payload::text FROM audit_log WHERE action = 'org.delete'")
    assert json.loads(payload)["audit_last_hash"] == farewell.last_hash
    data = b"".join(path.read_bytes() for path in files)
    assert hashlib.sha256(data).hexdigest() == farewell.sha256
    assert (await verify_chain("")).intact


async def test_nothing_is_added_between_the_export_and_the_deletion(
    orgs: dict[str, str],
    store: FakeObjectStore,
) -> None:
    """The seal holds the chain's head: a writer waits for the deletion, then finds no organisation."""
    from sqlalchemy.exc import IntegrityError
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.audit_farewell import seal_organisation_audit

    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, orgs["b"])
        assert organisation is not None
        await seal_organisation_audit(session, None, organisation)
        writer = asyncio.create_task(write_entry(["b"], orgs["b"], "late.thing"))
        done, _ = await asyncio.wait({writer}, timeout=1)
        assert not done, "the writer wrote while the export was being read"
        await session.delete(organisation)
    with pytest.raises(IntegrityError):
        await writer


async def test_a_scheduled_checkpoint_leaves_the_database_and_has_an_age(
    orgs: dict[str, str],
    tmp_path: Path,
) -> None:
    from tranibor_api.admin_cli import checkpoint_chains
    from tranibor_api.audit_chain import read_anchors, signed_since
    from tranibor_api.config import ed25519_public_key
    from tranibor_api.db.session import session_scope

    await write_entry(["a"], orgs["a"], "a.thing")
    await write_entry("*", None, "platform.thing")
    async with session_scope(orgs="*") as session:
        before = await signed_since(session)
    key = new_key()
    results = await checkpoint_chains(["a"], True, key, [])
    lines = [json.dumps(signed.as_anchor(report.label)) for report, signed in results]
    assert len(lines) == 2
    carried = await fetch("SELECT payload::text FROM audit_log WHERE action = 'audit.checkpoint' ORDER BY ts")
    assert [json.loads(payload) for (payload,) in carried] == [json.loads(line) for line in lines]
    anchors = read_anchors(lines, "log")
    report = await verify_chain(orgs["a"], anchors=anchors, trusted=[ed25519_public_key(key)])
    assert report.intact and report.last_signed is not None and report.entries == 2
    async with session_scope(orgs="*") as session:
        after = await signed_since(session)
    assert before is not None and after is not None and after > before
    anchor_file = tmp_path / "anchors.jsonl"
    anchor_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    said = _documented(
        "Signed checkpoints of the audit log", tmp_path, ed25519_public_key(key), str(anchor_file)
    )
    assert said.count("signed:") == 2
