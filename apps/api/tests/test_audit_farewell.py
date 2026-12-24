"""An organisation's audit log outlives it (ADR 0363): nothing deletes the row without the export, the export
holds the whole chain, a store that cannot keep it refuses the deletion, and `org.delete` says what there was.

SQLite here, which keeps no chain; `test_audit_farewell_postgres.py` asks the database's own.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_adapters.fakes.storage import FakeObjectStore
from tranibor_adapters.storage import ObjectStoreError


@pytest.fixture
def store() -> Any:
    from tranibor_api.object_store import use_object_store

    kept = FakeObjectStore("memory://tranibor")
    use_object_store(kept)
    yield kept
    use_object_store(None)


@pytest.fixture
async def acme(app: Any) -> str:
    """An organisation with three entries, its id."""
    from tranibor_api.audit import record
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = Organization(slug="acme", name="Acme")
        session.add(organisation)
        await session.flush()
        for n in range(3):
            await record(session, None, "a.thing", org_id=organisation.id, n=n)
        return organisation.id


async def _delete(org_id: str, **seal: Any) -> Any:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.audit_farewell import record_organisation_deletion, seal_organisation_audit

    async with session_scope(orgs="*") as session:
        organisation = await session.get(Organization, org_id)
        assert organisation is not None
        farewell = await seal_organisation_audit(session, None, organisation, **seal)
        await session.delete(organisation)
        await session.flush()
        await record_organisation_deletion(session, None, farewell, projects=0)
        return farewell


async def _exists(org_id: str) -> bool:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return await session.get(Organization, org_id) is not None


async def _platform_delete() -> Any:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return (
            await session.execute(select(AuditLog).where(AuditLog.action == "org.delete"))
        ).scalar_one_or_none()


async def test_a_deletion_without_the_seal_is_refused(acme: str) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError

    with pytest.raises(ApiError, match="State conflict"):
        async with session_scope(orgs="*") as session:
            organisation = await session.get(Organization, acme)
            assert organisation is not None
            await session.delete(organisation)
    assert await _exists(acme)


async def test_a_seal_does_not_outlast_its_transaction(acme: str, store: FakeObjectStore) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.audit_farewell import seal_organisation_audit

    with pytest.raises(ApiError):
        async with session_scope(orgs="*") as session:
            organisation = await session.get(Organization, acme)
            assert organisation is not None
            await seal_organisation_audit(session, None, organisation)
            await session.commit()
            await session.delete(organisation)
    assert await _exists(acme)


async def test_the_export_is_whole_and_org_delete_says_what_it_was(
    acme: str, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("tranibor_api.services.audit_farewell.PART_ENTRIES", 3)
    farewell = await _delete(acme)
    assert not await _exists(acme)
    assert len(farewell.parts) == 2, "four entries (three, and the seal) in parts of three"
    data = b"".join([await store.get(key) for key in farewell.parts])
    lines = [json.loads(line) for line in data.decode().splitlines()]
    assert sorted(line["action"] for line in lines) == ["a.thing"] * 3 + ["org.audit.seal"]
    assert {line["org"] for line in lines} == {"acme"}
    said = (await _platform_delete()).payload
    assert said["audit_sha256"] == hashlib.sha256(data).hexdigest()
    assert (said["audit_exported"], said["audit_entries"], said["slug"], said["projects"]) == (
        True,
        4,
        "acme",
        0,
    )
    assert said["audit_parts"] == list(farewell.parts)


class _Refusing(FakeObjectStore):
    async def put(self, key: str, data: bytes, media_type: str) -> str:
        raise ObjectStoreError("the bucket refuses")


class _Lying(FakeObjectStore):
    async def get(self, key: str) -> bytes:
        return (await super().get(key))[:-1]


@pytest.mark.parametrize("broken", [_Refusing, _Lying])
async def test_a_store_that_does_not_keep_the_file_refuses_the_deletion(
    acme: str, broken: type[FakeObjectStore]
) -> None:
    from tranibor_api.errors import ApiError
    from tranibor_api.object_store import use_object_store

    use_object_store(broken("memory://tranibor"))
    try:
        with pytest.raises(ApiError) as refused:
            await _delete(acme)
    finally:
        use_object_store(None)
    assert refused.value.extra["code"] == "audit_export_required"
    assert await _exists(acme) and await _platform_delete() is None


async def test_a_store_in_memory_is_refused_outside_the_fakes(
    acme: str, store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings
    from tranibor_api.errors import ApiError

    monkeypatch.setattr(get_settings(), "fakes", False)
    monkeypatch.setattr(get_settings(), "object_store_url", "memory://tranibor")
    with pytest.raises(ApiError):
        await _delete(acme)
    assert await _exists(acme)


async def test_deleting_without_an_export_is_explicit_and_recorded(acme: str) -> None:
    from tranibor_api.object_store import use_object_store

    use_object_store(_Refusing("memory://tranibor"))
    try:
        await _delete(acme, without_export=True)
    finally:
        use_object_store(None)
    assert not await _exists(acme)
    said = (await _platform_delete()).payload
    assert (said["audit_exported"], said["audit_sha256"], said["audit_entries"]) == (False, None, 4)
    assert said["audit_parts"] == []
