"""Retention, the reads journal and erasure of an assistant's data (S63-16, ADR 0133 point 6).

Same assistant as the memory tests (`investment-assistant`, with `instrument_views` added) whose manifest also
lists `by_subject` among its erasure modes in the test's copy.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import utcnow
from tranibor_core.domain import aware

from .agent_scopes_kit import as_user
from .conftest import without_postgres
from .kits.assistant_data import (
    _conversation,
    _discussion_artifact,
    _heads,
    _resolved,
    plugin_copy,
    store,  # noqa: F401
)
from .kits.assistant_install import NEWS, ORG, _bind, _connector
from .kits.assistant_memory import (
    ISIN,
    SUBJECT,
    _agent,
    _assistant,
    _open,
    _stored,
    _tool,
    markets,  # noqa: F401
)
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ME = "/api/v1/me/assistants/northwind/investment-assistant"
BY_SUBJECT = {"subject": SUBJECT}


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    """The manifest lists `by_subject` besides `by_user`."""
    yield from plugin_copy(tmp_path, "by_user, by_subject")


@pytest.fixture
def offline_by_user_only(tmp_path: Path) -> Iterator[Path]:
    yield from plugin_copy(tmp_path, "by_user")


async def _audience(email: str) -> None:
    """Puts the person in the installation's audience (a turn is refused outside it since S63-15)."""
    from tranibor_api.db.models import AssistantInstallation, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for row in (await session.execute(select(AssistantInstallation))).scalars():
            row.audience_groups = ["investors"]
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        user.groups = ["investors"]


async def _remember(conversation: str, content: str) -> None:
    written = await _tool(
        conversation,
        "memory_propose",
        space="instrument_views",
        subject=SUBJECT,
        content=content,
        reason="said so",
    )
    assert written["status"] == "active", written


async def _events(conversation: str) -> list[Any]:
    from tranibor_api.db.models import AgentSessionEvent
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return list(
            (
                await session.execute(
                    select(AgentSessionEvent).where(AgentSessionEvent.session_id == conversation)
                )
            ).scalars()
        )


# ───────────────────────── retention ─────────────────────────


async def test_the_purge_deletes_an_expired_conversation_with_its_events_and_keeps_a_fresh_one(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, MemoryFact, MemoryStore
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.agent_sessions import journal
    from tranibor_api.services.assistant_retention import purge_once

    installation = await _assistant(client)
    old, fresh = await _open(installation), await _open(installation)
    async with session_scope(orgs="*") as session:
        for conversation, days in ((old, -1), (fresh, 20)):
            record = await session.get(AgentSessionRecord, conversation)
            assert record is not None
            record.retention_until = utcnow() + timedelta(days=days)
            await journal(session, record, "turn.ended", {"turn": 1})
    # A fact past its store's retention goes too; a pinned one stays.
    conversation = await _open(installation)
    await _resolved(conversation)
    await _remember(conversation, "Old view.")
    await _remember(conversation, "Pinned view.")
    async with session_scope(orgs="*") as session:
        store = (
            await session.execute(select(MemoryStore).where(MemoryStore.slug == "instrument_views"))
        ).scalar_one()
        store.retention_days = 10
        facts = (
            await session.execute(select(MemoryFact).where(MemoryFact.memory_store_id == store.id))
        ).scalars()
        for fact in facts:
            fact.created_at = utcnow() - timedelta(days=30)
            if fact.content == "Pinned view.":
                fact.provenance = {**(fact.provenance or {}), "pinned": True}
        await session.flush()
        done = await purge_once(session)
    assert done["conversations"] == 1 and done["memory_facts"] == 1, done
    assert await _conversation(old) is None and await _events(old) == []
    assert await _conversation(fresh) is not None and len(await _events(fresh)) >= 1
    assert [f.content for f in await _stored("instrument_views")] == ["Pinned view."]
    async with session_scope(orgs="*") as session:
        assert (await purge_once(session))["conversations"] == 0, "nothing left to purge: idempotent"


# ───────────────────────── the reads journal ─────────────────────────


@pytest.mark.usefixtures("synthetic_installation")
async def test_every_tool_call_of_a_conversation_writes_one_line_with_the_subject_and_an_auditor_reads_them(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, markets: Any
) -> None:
    reads_url = f"{ORG}/assistants/investment-assistant/reads"
    await _agent(client, mcp_servers=[{"connector": "markets", "tools": ["lookup_*", "get_quote"]}])
    installation = await _assistant(client, with_markets=True)
    # The manifest's other required need: a turn is refused (409) while the installation is incomplete.
    await _connector("news-feed", NEWS)
    assert (await _bind(client, "news", "news-feed")).json()["status"] == "ready"
    await _audience("admin@northwind.dev")
    conversation = await _open(installation)
    for tool, text in (("lookup_instrument", "Apple?"), ("get_quote", "Quote?")):
        upstream.model.call(f"markets__{tool}", {}).say("Done.")
        said = await client.post(f"/api/v1/me/conversations/{conversation}/messages", json={"input": text})
        assert said.status_code == 200, said.text

    reads = await client.get(reads_url)
    assert reads.status_code == 200, reads.text
    lines = reads.json()["items"]
    assert [(r["need"], r["operation"]) for r in lines] == [
        ("market_data", "get_quote"),
        ("market_data", "lookup_instrument"),
    ], "one line per call, the latest first"
    assert all(r["conversation_id"] == conversation and r["delegation_id"] is None for r in lines)
    by_op = {r["operation"]: r for r in lines}
    assert (by_op["lookup_instrument"]["subject_type"], by_op["lookup_instrument"]["subject_key"]) == (
        "instrument",
        ISIN,
    )
    assert by_op["get_quote"]["subject_key"] == "FR0000120073", "the subject its own result carries"
    assert "Apple" not in reads.text, "never the content"

    only = await client.get(reads_url, params={"subject_key": ISIN, "user_id": lines[0]["user_id"]})
    assert [r["operation"] for r in only.json()["items"]] == ["lookup_instrument"]
    assert (await client.get(reads_url, params={"user_id": "someone-else"})).json()["items"] == []
    first = await client.get(reads_url, params={"limit": 1})
    assert first.json()["meta"]["has_more"] is True
    cursor = first.json()["meta"]["next_cursor"]
    second = await client.get(reads_url, params={"limit": 1, "cursor": cursor})
    assert [r["operation"] for r in second.json()["items"]] == ["lookup_instrument"]
    assert second.json()["meta"]["has_more"] is False

    await as_user(client, "colleague@northwind.dev")
    assert (await client.get(reads_url)).status_code == 403, "a member who is not an auditor reads nothing"


# ───────────────────────── erasure by subject ─────────────────────────


async def _two_people(client: AsyncClient) -> tuple[str, str, str]:
    """An installation and, for the administrator and a colleague, a conversation where the subject was
    resolved with a memory of it; the administrator has a third conversation about nothing."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client)
    await as_user(client, "colleague@northwind.dev")
    mine = await _open(installation, "admin@northwind.dev")
    theirs = await _open(installation, "colleague@northwind.dev")
    other = await _open(installation, "admin@northwind.dev")
    for conversation, content in ((mine, "Admin long."), (theirs, "Colleague short.")):
        await _resolved(conversation, messages=True)
        await _remember(conversation, content)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, other)
        assert record is not None
        record.messages = [{"role": "user", "content": "Unrelated."}]
        record.title = "Unrelated"
    await as_user(client, "admin@northwind.dev")
    return mine, theirs, other


async def test_an_export_by_subject_lists_every_users_memory_and_the_conversations_where_it_was_resolved(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    mine, theirs, other = await _two_people(client)
    exported = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure", json={**BY_SUBJECT, "mode": "export"}
    )
    assert exported.status_code == 200, exported.text
    body = exported.json()
    contents = sorted(f["content"] for m in body["memories"] for f in m["facts"])
    assert contents == ["Admin long.", "Colleague short."]
    assert len({m["user_id"] for m in body["memories"]}) == 2
    assert {c["id"] for c in body["conversations"]} == {mine, theirs}
    assert other not in exported.text
    assert len(await _stored("instrument_views")) == 2, "an export removes nothing"


async def test_an_erasure_by_subject_deletes_its_memories_across_two_users_and_redacts_the_conversations(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    mine, theirs, other = await _two_people(client)
    erased = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure", json={**BY_SUBJECT, "mode": "erase"}
    )
    assert erased.status_code == 200, erased.text
    assert erased.json()["memories_erased"] == 2 and erased.json()["conversations_redacted"] == 2
    assert await _stored("instrument_views") == []
    for conversation in (mine, theirs):
        record = await _conversation(conversation)
        assert record is not None, "the conversation stays: its metadata is kept"
        assert [m["content"] for m in record.messages] == ["[redacted]"] * 3
        assert record.title == "[redacted]" and record.resolved_subjects == []
        assert all(ISIN not in str(e.payload) for e in await _events(conversation))
    untouched = await _conversation(other)
    assert untouched.messages == [{"role": "user", "content": "Unrelated."}]
    assert untouched.title == "Unrelated"
    async with session_scope(orgs="*") as session:
        entries = list(
            (
                await session.execute(select(AuditLog).where(AuditLog.action == "assistant.erase.by_subject"))
            ).scalars()
        )
    assert len(entries) == 1 and entries[0].actor_id, "journaled with who did it"
    assert ISIN not in str(entries[0].payload), "the audit line holds a digest, not the key"
    assert entries[0].payload["conversations"] == 2


async def test_an_erasure_by_subject_can_delete_the_conversations_instead(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    mine, theirs, other = await _two_people(client)
    erased = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure",
        json={**BY_SUBJECT, "mode": "erase", "conversations": "delete"},
    )
    assert erased.json()["conversations_deleted"] == 2
    assert await _conversation(mine) is None and await _conversation(theirs) is None
    assert await _conversation(other) is not None


async def test_a_non_auditor_is_refused_the_erasure_and_the_export(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    await _two_people(client)
    await as_user(client, "colleague@northwind.dev")
    for mode in ("export", "erase"):
        refused = await client.post(
            f"{ORG}/assistants/investment-assistant/erasure", json={**BY_SUBJECT, "mode": mode}
        )
        assert refused.status_code == 403
    assert len(await _stored("instrument_views")) == 2


async def test_a_manifest_that_does_not_list_by_subject_offers_no_erasure_by_subject(
    client: AsyncClient, admin: str, upstream: Upstream, offline_by_user_only: Path
) -> None:
    await _two_people(client)
    for mode in ("export", "erase"):
        refused = await client.post(
            f"{ORG}/assistants/investment-assistant/erasure", json={**BY_SUBJECT, "mode": mode}
        )
        assert refused.status_code == 409, refused.text
    assert len(await _stored("instrument_views")) == 2


# ───────────────────────── erasure by user ─────────────────────────


async def test_an_erasure_by_user_removes_the_callers_data_and_leaves_other_peoples_intact(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    mine, theirs, other = await _two_people(client)
    gone = await client.delete(ME)
    assert gone.status_code == 200, gone.text
    assert gone.json()["conversations"] == 2 and gone.json()["memory_stores"] == 1
    assert gone.json()["memory_facts"] == 1
    assert await _conversation(mine) is None and await _conversation(other) is None
    assert await _events(mine) == []
    assert await _conversation(theirs) is not None, "the colleague's conversation is untouched"
    assert [f.content for f in await _stored("instrument_views")] == ["Colleague short."]
    async with session_scope(orgs="*") as session:
        entries = list(
            (
                await session.execute(select(AuditLog).where(AuditLog.action == "assistant.erasure.by_user"))
            ).scalars()
        )
    assert len(entries) == 1, "journaled"
    again = await client.delete(ME)
    assert again.status_code == 200 and again.json()["conversations"] == 0


# ───────────────────────── PostgreSQL ─────────────────────────


@without_postgres
async def test_the_reads_journal_stays_in_its_organisation_on_postgresql(pg_app: Any) -> None:
    from sqlalchemy.exc import DBAPIError
    from tranibor_api.db.models import AssistantInstallation, AssistantRead, Organization
    from tranibor_api.db.session import session_scope

    def read(org_id: str, installation_id: str, operation: str) -> AssistantRead:
        return AssistantRead(
            org_id=org_id,
            installation_id=installation_id,
            user_id="u",
            need="n",
            operation=operation,
            at=utcnow(),
        )

    async with session_scope(orgs="*") as session:
        for slug in ("a", "b"):
            session.add(Organization(slug=slug, name=slug))
        await session.flush()
        ids = {o.slug: o.id for o in (await session.execute(select(Organization))).scalars()}
        installations = {
            slug: AssistantInstallation(
                org_id=ids[slug],
                slug=f"inv-{slug}",
                plugin="p",
                plugin_version="1",
                manifest_digest="d",
                assistant_name="inv",
            )
            for slug in ("a", "b")
        }
        session.add_all(installations.values())
        await session.flush()
        for slug in ("a", "b"):
            session.add(read(ids[slug], installations[slug].id, f"op-{slug}"))
    async with session_scope(orgs=["a"]) as session:
        assert (await session.execute(select(AssistantRead.operation))).scalars().all() == ["op-a"]
    with pytest.raises(DBAPIError):
        async with session_scope(orgs=["a"]) as session:
            session.add(read(ids["b"], installations["b"].id, "stolen"))
    async with session_scope() as session:
        assert (await session.execute(select(AssistantRead))).scalars().all() == [], "no scope, nothing"


# ───────────────────────── tasks, accounts and delegations (E3) ─────────────────────────


async def _task_artifact(
    email: str, installation_id: str, key: str, *, name: str = "brief", file_bytes: Any = None
) -> str:
    """A task work item in the person's personal space with one artifact; the work item's id. With
    `file_bytes`, a FILE artifact whose bytes are in the object store (`store` fixture)."""
    from tranibor_api.db.models import ArtifactRecord, Membership, Organization, User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        organisation = (await session.execute(select(Organization))).scalar_one()
        member = select(Membership.id).where(
            Membership.user_id == user.id, Membership.org_id == organisation.id
        )
        if (await session.execute(member)).first() is None:
            # A colleague written straight into the table: a member, as a space's owner is (ADR 0348 §3).
            session.add(Membership(user_id=user.id, org_id=organisation.id, role="viewer"))
            await session.flush()
        space = await space_of(session, organisation, user)
        item = WorkItem(
            project_id=space.id,
            tracker_key=key,
            title=key,
            state="brief",
            documents={"task": {"installation_id": installation_id, "task": "morning_brief"}},
        )
        session.add(item)
        await session.flush()
        file_key = f"orgs/{organisation.id}/work-items/{item.id}/artifacts/{name}/0" if file_bytes else None
        if file_key:
            from tranibor_api.object_store import object_store

            await object_store().put(file_key, file_bytes, "application/pdf")
        session.add(
            ArtifactRecord(
                org_id=organisation.id, work_item_id=item.id, name=name, version=1, type="report",
                kind="file" if file_key else "inline", media_type="text/markdown", digest="sha256:0",
                size=3, content=None if file_key else "abc", storage_key=file_key, run_id="r",
            )
        )  # fmt: skip
        return item.id


async def _artifacts() -> list[str]:
    from tranibor_api.db.models import ArtifactRecord, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(WorkItem.tracker_key).join(ArtifactRecord, ArtifactRecord.work_item_id == WorkItem.id)
        )
        return sorted(rows.scalars())


async def test_an_erasure_by_user_reaches_accounts_delegations_subscriptions_and_task_artifacts(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, markets: Any
) -> None:
    from tranibor_api.db.models import (
        AssistantToolBinding,
        ConnectedAccount,
        Delegation,
        Organization,
        TaskSubscription,
        User,
    )
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client, with_markets=True)
    async with session_scope(orgs="*") as session:
        me = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        org = (await session.execute(select(Organization))).scalar_one()
        binding = (await session.execute(select(AssistantToolBinding))).scalars().all()[-1]
        binding.identity = "user_consent"  # the installation reads `markets` as the person
        colleague = User(email="colleague@northwind.dev", display_name="c", oidc_sub="c")
        session.add(colleague)
        await session.flush()
        for owner in (me, colleague):
            session.add(
                ConnectedAccount(
                    org_id=org.id, user_id=owner.id, connector="markets", secret_ref=f"store:{owner.id}",
                    status="connected",
                )
            )  # fmt: skip
            session.add(
                TaskSubscription(
                    org_id=org.id, installation_id=installation, user_id=owner.id, task="morning_brief",
                    trigger={"kind": "on_demand"}, seen_keys=[],
                )
            )  # fmt: skip
            session.add(
                Delegation(
                    org_id=org.id, installation_id=installation, user_id=owner.id, task="morning_brief",
                    needs=[], granted_at=utcnow(), expires_at=utcnow() + timedelta(days=5),
                    manifest_digest="d",
                )
            )  # fmt: skip
    await _task_artifact("admin@northwind.dev", installation, "TASK-mine")
    await _task_artifact("colleague@northwind.dev", installation, "TASK-theirs")

    gone = await client.delete(ME)
    assert gone.status_code == 200, gone.text
    others = gone.json()["others"]
    assert others["connected_accounts"] == 1 and others["delegations"] == 1, others
    assert others["task_subscriptions"] == 1 and others["task_artifacts"] == 1, others
    assert await _artifacts() == ["TASK-theirs"], "the colleague's artifact stays"
    async with session_scope(orgs="*") as session:
        for model in (ConnectedAccount, TaskSubscription, Delegation):
            owners = (await session.execute(select(model.user_id))).scalars().all()
            assert owners == [colleague.id], model.__name__


async def test_an_erasure_by_subject_deletes_the_artifacts_of_the_task_runs_that_read_about_it(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import AssistantRead, Organization, User
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client)
    await _task_artifact("admin@northwind.dev", installation, "TASK-about", name="brief")
    await _task_artifact("admin@northwind.dev", installation, "TASK-other", name="brief")
    async with session_scope(orgs="*") as session:
        me = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        org = (await session.execute(select(Organization))).scalar_one()
        for key, subject_key in (("TASK-about", SUBJECT["key"]), ("TASK-other", "ISIN-OTHER")):
            session.add(
                AssistantRead(
                    org_id=org.id, installation_id=installation, user_id=me.id, work_item_key=key,
                    need="market_data", operation="market_data__get_quote", subject_type=SUBJECT["type"],
                    subject_key=subject_key, at=utcnow(),
                )
            )  # fmt: skip
    erased = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure", json={**BY_SUBJECT, "mode": "erase"}
    )
    assert erased.status_code == 200, erased.text
    assert erased.json()["task_artifacts_erased"] == 1
    assert await _artifacts() == ["TASK-other"]


async def test_the_purge_deletes_old_task_artifacts_and_old_profile_versions(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import ArtifactRecord, MemoryProfile, MemoryStore, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_retention import purge_once

    installation = await _assistant(client)
    old = await _task_artifact("admin@northwind.dev", installation, "TASK-old")
    await _task_artifact("admin@northwind.dev", installation, "TASK-fresh")
    async with session_scope(orgs="*") as session:
        me = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        org = (await session.execute(select(Organization))).scalar_one()
        for artifact in (
            await session.execute(select(ArtifactRecord).where(ArtifactRecord.work_item_id == old))
        ).scalars():
            artifact.created_at = utcnow() - timedelta(days=60)
        store = MemoryStore(
            org_id=org.id, slug="profile", display_name="p", scope="user", owner_key="x", kind="profile",
            installation_id=installation, user_id=me.id,
        )  # fmt: skip
        session.add(store)
        await session.flush()
        for version in range(1, 15):
            session.add(
                MemoryProfile(
                    org_id=org.id,
                    memory_store_id=store.id,
                    version=version,
                    document={"v": version},
                    status="active" if version == 14 else "superseded",
                )
            )
        # An old version that is still live (proposed, waiting for the person) is never purged.
        session.add(
            MemoryProfile(org_id=org.id, memory_store_id=store.id, version=0, document={}, status="proposed")
        )
        await session.flush()
        done = await purge_once(session)
    assert done["task_artifacts"] == 1 and done["profile_versions"] == 4, done
    assert await _artifacts() == ["TASK-fresh"]
    async with session_scope(orgs="*") as session:
        versions = sorted((await session.execute(select(MemoryProfile.version))).scalars().all())
    assert versions == [0, *range(5, 15)], "the newest ten stay, and the live ones"
    async with session_scope(orgs="*") as session:
        assert (await purge_once(session))["profile_versions"] == 0, "idempotent"


# ───────────────────── the audit surface, unspoken conversations, pseudonyms (F2) ─────────────────────


async def _read_lines(installation: str, *specs: tuple[str, str, str, int]) -> str:
    """Journal lines `(need, operation, subject_key, days_ago)` for the admin; returns the admin's id."""
    from tranibor_api.db.models import AssistantRead, Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        me = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        org = (await session.execute(select(Organization))).scalar_one()
        for need, operation, subject_key, days_ago in specs:
            session.add(
                AssistantRead(
                    org_id=org.id, installation_id=installation, user_id=me.id, need=need,
                    operation=operation, subject_type="instrument", subject_key=subject_key,
                    at=utcnow() - timedelta(days=days_ago),
                )
            )  # fmt: skip
        return me.id


async def test_the_reads_journal_filters_by_need_and_period_and_the_read_is_itself_audited(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client)
    await _read_lines(
        installation,
        ("market_data", "get_quote", "A", 10),
        ("market_data", "get_quote", "B", 3),
        ("news", "search_news", "B", 1),
    )
    url = f"{ORG}/assistants/investment-assistant/reads"
    assert len((await client.get(url)).json()["items"]) == 3
    by_need = (await client.get(url, params={"need": "news"})).json()["items"]
    assert [r["operation"] for r in by_need] == ["search_news"]
    since = (utcnow() - timedelta(days=5)).isoformat()
    until = (utcnow() - timedelta(days=2)).isoformat()
    inside = (await client.get(url, params={"since": since, "until": until})).json()["items"]
    assert [r["subject_key"] for r in inside] == ["B"] and inside[0]["need"] == "market_data"
    recent = (await client.get(url, params={"since": since})).json()["items"]
    assert len(recent) == 2, "from a date on"

    async with session_scope(orgs="*") as session:
        audited = list(
            (await session.execute(select(AuditLog).where(AuditLog.action == "assistant.reads.read")))
            .scalars()
            .all()
        )
    assert len(audited) == 4, "every read of the journal is a line of the audit log"
    last = audited[-1].payload
    assert last["returned"] == 2 and last["since"] and last["until"] is None
    filtered = [a for a in audited if a.payload.get("need") == "news"]
    assert len(filtered) == 1 and filtered[0].payload["returned"] == 1
    keyed = await client.get(url, params={"subject_key": "A"})
    assert keyed.status_code == 200
    async with session_scope(orgs="*") as session:
        newest = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "assistant.reads.read").order_by(AuditLog.ts.desc())
            )
        ).scalars().first()  # fmt: skip
    assert newest is not None and "A" not in str(newest.payload.values()).replace("'A'", "")
    assert newest.payload["subject_digest"] and newest.payload["subject_digest"] != "A", "never in clear"

    await as_user(client, "colleague@northwind.dev")
    assert (await client.get(url, params={"need": "news"})).status_code == 403
    async with session_scope(orgs="*") as session:
        count = len(
            (await session.execute(select(AuditLog).where(AuditLog.action == "assistant.reads.read"))).all()
        )
    assert count == 5, "the refused read was not served (it is not a read of the journal)"


async def test_a_conversation_never_spoken_in_has_a_retention_and_is_purged(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_retention import purge_once

    installation = await _assistant(client)
    empty = await _open(installation)
    record = await _conversation(empty)
    assert record.turns == 0 and record.retention_until is not None, "the clock starts at the opening"
    assert aware(record.retention_until) > utcnow() + timedelta(days=20)
    # A conversation older than the policy's days, with no turn: purged; a fresh one stays.
    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, empty)
        assert row is not None
        row.retention_until = utcnow() - timedelta(minutes=1)
    fresh = await _open(installation)
    async with session_scope(orgs="*") as session:
        assert (await purge_once(session))["conversations"] == 1
    assert await _conversation(empty) is None and await _conversation(fresh) is not None
    # One opened before the clock was set (no `retention_until`) is purged by its creation date.
    legacy = await _open(installation)
    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, legacy)
        assert row is not None
        row.retention_until = None
        row.created_at = utcnow() - timedelta(days=60)
    async with session_scope(orgs="*") as session:
        assert (await purge_once(session))["conversations"] == 1
    assert await _conversation(legacy) is None and await _conversation(fresh) is not None


async def test_an_export_by_subject_lists_the_artifacts_of_the_task_runs_that_read_about_it(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    from tranibor_api.db.models import AssistantRead, Organization, User
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client)
    await _task_artifact("admin@northwind.dev", installation, "TASK-about", name="brief")
    await _task_artifact("admin@northwind.dev", installation, "TASK-other", name="other-brief")
    async with session_scope(orgs="*") as session:
        me = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        org = (await session.execute(select(Organization))).scalar_one()
        for key, subject_key in (("TASK-about", SUBJECT["key"]), ("TASK-other", "ISIN-OTHER")):
            session.add(
                AssistantRead(
                    org_id=org.id, installation_id=installation, user_id=me.id, work_item_key=key,
                    task="morning_brief", need="market_data", operation="market_data__get_quote",
                    subject_type=SUBJECT["type"], subject_key=subject_key, at=utcnow(),
                )
            )  # fmt: skip
    exported = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure", json={**BY_SUBJECT, "mode": "export"}
    )
    assert exported.status_code == 200, exported.text
    (artifact,) = exported.json()["task_artifacts"]
    assert (artifact["work_item_key"], artifact["task"], artifact["name"]) == (
        "TASK-about",
        "morning_brief",
        "brief",
    )
    assert artifact["content"] == "abc", "the inline content is in the export"
    assert await _artifacts() == ["TASK-about", "TASK-other"], "an export deletes nothing"


async def test_an_erasure_by_user_keeps_the_journal_lines_but_pseudonymises_the_person(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path
) -> None:
    installation = await _assistant(client)
    mine = await _read_lines(
        installation, ("market_data", "get_quote", "A", 2), ("news", "search_news", "B", 1)
    )
    from tranibor_api.db.models import AssistantRead, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (await session.execute(select(Organization))).scalar_one()
        session.add(
            AssistantRead(
                org_id=org.id, installation_id=installation, user_id="colleague-id", need="news",
                operation="search_news", at=utcnow(),
            )
        )  # fmt: skip
    assert (await client.delete(ME)).status_code == 200
    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(AssistantRead).order_by(AssistantRead.at))).scalars())
    assert len(rows) == 3, "the evidence of what was read stays"
    ours = [r for r in rows if r.user_id != "colleague-id"]
    assert len(ours) == 2 and all(r.user_id.startswith("erased-user:") for r in ours)
    assert mine not in {r.user_id for r in rows}, "nothing links a line back to the person"
    assert len({r.user_id for r in ours}) == 1, "the lines still read as one person's"
    assert [r.operation for r in ours] == ["get_quote", "search_news"], "what was read is intact"
    assert any(r.user_id == "colleague-id" for r in rows), "the colleague's line is untouched"


# ───────────────────────── the bytes of a FILE artifact (S63-24) ─────────────────────────


async def test_an_erasure_by_user_deletes_the_bytes_of_their_file_artifacts_and_keeps_the_colleagues(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Any
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client)
    async with session_scope(orgs="*") as session:
        session.add(User(email="colleague@northwind.dev", display_name="c", oidc_sub="c"))
    mine = await _task_artifact("admin@northwind.dev", installation, "TASK-mine", file_bytes=b"%PDF-mine")
    theirs = await _task_artifact(
        "colleague@northwind.dev", installation, "TASK-theirs", file_bytes=b"%PDF-theirs"
    )
    assert len(store.objects) == 2

    store.fail_next("store down")  # the first delete is refused: nothing is erased
    refused = await client.delete(ME)
    assert refused.status_code == 502, refused.text
    assert await _artifacts() == ["TASK-mine", "TASK-theirs"], "a row is never deleted ahead of its bytes"

    gone = await client.delete(ME)
    assert gone.status_code == 200, gone.text
    assert gone.json()["others"]["task_artifacts"] == 1
    assert [k for k in store.objects if f"/{mine}/" in k] == [], "the bytes are gone from the store"
    assert [k for k in store.objects if f"/{theirs}/" in k] != [], "the colleague's bytes stay"
    assert await _artifacts() == ["TASK-theirs"]


async def test_an_erasure_by_subject_deletes_the_bytes_of_the_file_artifacts_it_erases(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Any
) -> None:
    from tranibor_api.db.models import AssistantRead, Organization, User
    from tranibor_api.db.session import session_scope

    installation = await _assistant(client)
    about = await _task_artifact("admin@northwind.dev", installation, "TASK-about", file_bytes=b"%PDF-a")
    other = await _task_artifact("admin@northwind.dev", installation, "TASK-other", file_bytes=b"%PDF-o")
    async with session_scope(orgs="*") as session:
        me = (await session.execute(select(User).where(User.email == "admin@northwind.dev"))).scalar_one()
        org = (await session.execute(select(Organization))).scalar_one()
        session.add(
            AssistantRead(
                org_id=org.id, installation_id=installation, user_id=me.id, work_item_key="TASK-about",
                need="market_data", operation="market_data__get_quote", subject_type=SUBJECT["type"],
                subject_key=SUBJECT["key"], at=utcnow(),
            )
        )  # fmt: skip
    erased = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure", json={**BY_SUBJECT, "mode": "erase"}
    )
    assert erased.status_code == 200, erased.text
    assert [k for k in store.objects if f"/{about}/" in k] == []
    assert [k for k in store.objects if f"/{other}/" in k] != []


async def test_the_purge_deletes_the_bytes_of_expired_file_artifacts_and_retries_a_refused_one(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Any
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_retention import purge_once

    installation = await _assistant(client)
    old = await _task_artifact("admin@northwind.dev", installation, "TASK-old", file_bytes=b"%PDF-old")
    fresh = await _task_artifact("admin@northwind.dev", installation, "TASK-fresh", file_bytes=b"%PDF-new")
    async with session_scope(orgs="*") as session:
        for artifact in (
            await session.execute(select(ArtifactRecord).where(ArtifactRecord.work_item_id == old))
        ).scalars():
            artifact.created_at = utcnow() - timedelta(days=60)
    store.fail_next("store down")
    async with session_scope(orgs="*") as session:
        assert (await purge_once(session))["task_artifacts"] == 0, "refused: the row stays"
    assert await _artifacts() == ["TASK-fresh", "TASK-old"]
    assert [k for k in store.objects if f"/{old}/" in k] != [], "bytes and row stay together"

    async with session_scope(orgs="*") as session:
        assert (await purge_once(session))["task_artifacts"] == 1, "the next pass retries"
    assert await _artifacts() == ["TASK-fresh"]
    assert [k for k in store.objects if f"/{old}/" in k] == []
    assert [k for k in store.objects if f"/{fresh}/" in k] != []


async def test_a_missing_object_does_not_fail_the_purge(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Any
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_retention import purge_once

    installation = await _assistant(client)
    old = await _task_artifact("admin@northwind.dev", installation, "TASK-old", file_bytes=b"%PDF-old")
    for key in list(store.objects):
        store.forget(key)  # the object is already gone (a lifecycle rule, an earlier pass)
    async with session_scope(orgs="*") as session:
        for artifact in (
            await session.execute(select(ArtifactRecord).where(ArtifactRecord.work_item_id == old))
        ).scalars():
            artifact.created_at = utcnow() - timedelta(days=60)
    async with session_scope(orgs="*") as session:
        assert (await purge_once(session))["task_artifacts"] == 1
    assert await _artifacts() == []


# ───────────────────────── the artifacts a discussion wrote (S95-02, ADR 0295 §6) ─────────────────────────


async def test_the_erasures_by_user_and_by_subject_erase_the_artifacts_of_the_discussions_they_delete(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Any
) -> None:
    mine, theirs, other = await _two_people(client)
    first = await _discussion_artifact(store, mine, b"%PDF-mine")
    colleagues = await _discussion_artifact(store, theirs, b"%PDF-theirs")
    second = await _discussion_artifact(store, other, b"%PDF-other")
    assert len(store.objects) == 3

    store.fail_next("store down")  # the first delete is refused: nothing is erased
    refused = await client.delete(ME)
    assert refused.status_code == 502, refused.text
    assert await _heads() == sorted([first, colleagues, second]), "no row goes ahead of its bytes"
    assert await _conversation(mine) is not None, "nor does the discussion that wrote it"

    gone = await client.delete(ME)
    assert gone.status_code == 200 and gone.json()["conversations"] == 2, gone.text
    assert await _heads() == [colleagues], "the caller's artifacts went with their discussions"
    assert [key.split("/")[5] for key in store.objects] == [colleagues], "and their bytes"

    erased = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure",
        json={**BY_SUBJECT, "mode": "erase", "conversations": "delete"},
    )
    assert erased.json()["conversations_deleted"] == 1, erased.text
    assert await _heads() == [] and store.objects == {}, "a discussion deleted for its subject takes its own"


async def test_a_kept_artifact_outlives_its_discussion_and_is_erased_with_its_owner_or_its_subject(
    client: AsyncClient, admin: str, upstream: Upstream, offline: Path, store: Any
) -> None:
    """S95-04, ADR 0295 §6: in one discussion, an artifact the person kept and one nobody kept. The discussion
    is deleted: what nobody kept goes, bytes first; what was kept is still read, exported and listed by its
    owner, with what it was made from. S95-08, §12: the person's erasure then takes what they kept, and the
    subject's takes what a colleague kept of a discussion that resolved it
    (`test_person_artifacts_erasure.py` is the whole proof)."""
    from tranibor_api.services import artifact_exports

    artifact_exports.CACHE.clear()
    made_from = {"sources": [], "truncated": False, "tainted": True}
    plan = {"name": "plan", "type_": "markdown", "content": "# Plan\n\nKept.\n"}
    mine, theirs, _ = await _two_people(client)
    dropped = await _discussion_artifact(store, mine, b"%PDF-mine")
    kept = await _discussion_artifact(store, mine, None, **plan, provenance=made_from, restricted=True)
    kept_file = await _discussion_artifact(store, mine, b"%PDF-kept", name="annex")
    their_dropped = await _discussion_artifact(store, theirs, b"%PDF-theirs")
    their_kept = await _discussion_artifact(store, theirs, None, **plan)
    for head in (kept, kept_file):
        assert (await client.put(f"/api/v1/artifacts/{head}/keep")).status_code == 200
    await as_user(client, "colleague@northwind.dev")
    assert (await client.put(f"/api/v1/artifacts/{their_kept}/keep")).status_code == 200
    await as_user(client, "admin@northwind.dev")

    store.fail_next("store down")  # the file nobody kept: nothing goes
    assert (await client.delete(f"/api/v1/me/conversations/{mine}")).status_code == 502
    assert len(await _heads()) == 5 and await _conversation(mine) is not None

    assert (await client.delete(f"/api/v1/me/conversations/{mine}")).status_code == 204
    assert await _conversation(mine) is None
    assert await _heads() == sorted([kept, kept_file, their_dropped, their_kept])
    assert sorted(key.split("/")[5] for key in store.objects) == sorted([kept_file, their_dropped])
    assert (await client.get(f"/api/v1/artifacts/{dropped}")).status_code == 404

    head = (await client.get(f"/api/v1/artifacts/{kept}")).json()
    assert (head["kept"], head["origin"], head["origin_exists"]) == (True, mine, False)
    revision = (await client.get(f"/api/v1/artifacts/{kept}/versions/1")).json()
    assert revision["provenance"] == made_from and revision["restricted"] is True
    assert (await client.get(f"/api/v1/artifacts/{kept}/versions/1/content")).text == "# Plan\n\nKept.\n"
    assert (await client.get(f"/api/v1/artifacts/{kept_file}/versions/1/content")).content == b"%PDF-kept"
    exported = await client.get(f"/api/v1/artifacts/{kept}/versions/1/export", params={"format": "docx"})
    assert exported.status_code == 200 and exported.content[:2] == b"PK", exported.text
    listed = (await client.get("/api/v1/me/artifacts", params={"kept": "true"})).json()["items"]
    assert sorted(item["id"] for item in listed) == sorted([kept, kept_file])

    # Erased with its owner: the discussion that wrote them is gone, and the erasure still finds them.
    gone = await client.delete(ME)
    assert gone.status_code == 200 and gone.json()["conversations"] == 1, gone.text
    assert (gone.json()["others"]["artifacts"], gone.json()["others"]["artifact_files"]) == (2, 1)
    assert await _heads() == sorted([their_dropped, their_kept])
    assert [key.split("/")[5] for key in store.objects] == [their_dropped]
    assert (await client.get(f"/api/v1/artifacts/{kept}")).status_code == 404

    # Erased with its subject: the colleague's discussion resolved it, so what it wrote goes, kept or not.
    erased = await client.post(
        f"{ORG}/assistants/investment-assistant/erasure",
        json={**BY_SUBJECT, "mode": "erase", "conversations": "delete"},
    )
    assert erased.json()["conversations_deleted"] == 1, erased.text
    assert erased.json()["person_artifact_revisions_erased"] == 2, erased.text
    assert await _conversation(theirs) is None
    assert await _heads() == [] and store.objects == {}
    await as_user(client, "colleague@northwind.dev")
    assert (await client.get(f"/api/v1/artifacts/{their_kept}")).status_code == 404
    artifact_exports.CACHE.clear()
