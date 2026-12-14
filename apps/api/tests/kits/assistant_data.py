# SPDX-License-Identifier: Apache-2.0
"""What the tests of an assistant's data protection share (S63-16, S95-08): the plugin whose manifest offers
an erasure mode, the object store of the test, a subject resolved in a discussion, and the artifacts a
discussion wrote for its person."""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_adapters.storage import ObjectStoreError

from .assistant_install import FIXTURE
from .assistant_memory import EXTRA, ISIN, SUBJECT
from .person_artifacts import _ids


class Refusing(FakeObjectStore):
    """An object store that will not delete the objects whose key holds `refused`: the bytes of one head."""

    refused: str | None = None
    #: Set, a deletion says it started (`deleting`) and waits for this before it goes on.
    hold: asyncio.Event | None = None
    deleting: asyncio.Event

    async def delete(self, key: str) -> None:
        if self.refused and self.refused in key:
            raise ObjectStoreError("delete refused")
        if self.hold is not None:
            self.deleting.set()
            await self.hold.wait()
        await super().delete(key)


def plugin_copy(tmp_path: Path, erasure: str) -> Iterator[Path]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    target = root / "investment-assistant" / "0.1.0"
    shutil.copytree(FIXTURE, target)
    manifest = target / "assistants" / "investment-assistant.yaml"
    text = manifest.read_text(encoding="utf-8")
    marker = "  - { name: preferred_sources"
    assert marker in text and "erasure: [by_user]" in text
    text = text.replace(marker, EXTRA + marker, 1)
    manifest.write_text(text.replace("erasure: [by_user]", f"erasure: [{erasure}]"), encoding="utf-8")
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


@pytest.fixture
def store() -> Iterator[Any]:
    """A fresh in-memory object store, the platform's for the test (S63-24)."""
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


async def _resolved(conversation: str, *, messages: bool = False) -> None:
    """Marks the subject as resolved in the conversation, as a resolver tool would have."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        record.resolved_subjects = [{**SUBJECT, "need": "market_data"}]
        record.title = f"About {ISIN}"
        if messages:
            record.messages = [
                {"role": "system", "content": "Be helpful."},
                {"role": "user", "content": f"What about {ISIN}?"},
                {"role": "assistant", "content": f"{ISIN} is Apple."},
            ]


async def _journaled(
    installation: str,
    email: str,
    conversation: str | None,
    key: str,
    at: datetime,
    *,
    task: str | None = None,
) -> None:
    """A line of the reads journal: the discussion, or the run of the task work item `task`, read about the
    subject `key` at `at`."""
    from tranibor_api.db.models import AssistantRead
    from tranibor_api.db.session import session_scope

    org_id, user_id = await _ids(email)
    async with session_scope(orgs="*") as session:
        session.add(
            AssistantRead(
                org_id=org_id, installation_id=installation, user_id=user_id, conversation_id=conversation,
                work_item_key=task, need="market_data", operation="market_data__get_quote",
                subject_type=SUBJECT["type"], subject_key=key, at=at,
            )
        )  # fmt: skip


async def _conversation(conversation: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        if record is not None:
            session.expunge(record)
        return record


async def _discussion_artifact(store: Any, conversation: str, data: bytes | None, **what: Any) -> str:
    """A file artifact the discussion's owner holds, as the assistant's tools write it; its head's id. With
    `what`, another revision than the file `report` (a name, a type, a content)."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import person_artifacts

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        head, _ = await person_artifacts.write_revision(
            session,
            store,
            org_id=record.org_id,
            owner_user_id=record.user_id,
            origin=conversation,
            **{"name": "report", "type_": "pdf", "data": data, **what},
        )
        return head.id


async def _heads() -> list[str]:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return sorted((await session.execute(select(ArtifactHead.id))).scalars())
