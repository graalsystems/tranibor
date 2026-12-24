# SPDX-License-Identifier: Apache-2.0
"""A space follows its member: frozen when they leave, erased after the window (ADR 0348 §10, S105-09).

When a person's last membership of an organisation ends (an administrator's removal, an identity provider's
sign-in that maps the organisation no more, a merge), their space there freezes in the same transaction:
their recipes' schedules, task subscriptions and event rules are paused, their delegations revoked, and no
turn or run starts in it (409 `space_frozen`). A person who comes back finds it unfrozen, everything still
paused. The retention erases a space frozen past its organisation's `frozen_retention_days`, and keeps its
ledger lines in the organisation's report; deleting a user goes through the same erasure. The data is
invented."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.services.run_audit import run_reference

from .kits.assistant_tasks import (  # noqa: F401
    TASKS,
    _installation_id,
    _pass,
    _ready,
    _subscriber,
    at,
    markets,
    offline,
)
from .kits.closed_runs import a_run

ORG = "/api/v1/orgs/northwind"
SPACE = f"{ORG}/me/space"
ANN = "ann@northwind.dev"


@pytest.fixture
async def ann(client: AsyncClient, org: str, app: Any, offline: Path, markets: Any) -> AsyncClient:
    """The assistant installed with its tasks, and Ann, in its audience, in a session of her own; `client`
    stays the organisation's administrator."""
    await _ready(client)
    return await _subscriber(client, app, ANN)


async def _ids(email: str = ANN) -> tuple[str, str]:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        org = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        return str(user), str(org)


async def _space(email: str = ANN, *, owner: str | None = None) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    user_id, org_id = await _ids(email)
    user_id = owner or user_id
    async with session_scope(orgs="*") as session:
        found = select(Project).where(
            Project.org_id == org_id, Project.owner_user_id == user_id, Project.kind == "personal"
        )
        return (await session.execute(found)).scalar_one_or_none()


async def _what_runs_in_her_name(ann: AsyncClient) -> dict[str, str]:
    """A scheduled task, an event rule, a scheduled recipe and a standing delegation of Ann's."""
    from tranibor_api.db.models import ArtifactHead, ArtifactSchedule, Delegation
    from tranibor_api.db.session import session_scope

    put = await ann.put(f"{TASKS}/morning_brief", json={"kind": "schedule", "timezone": "Europe/Paris"})
    assert put.status_code == 200, put.text
    rule = await ann.post(
        "/api/v1/me/event-rules",
        json={"org": "northwind", "name": "When I am mentioned", "action": "notify", "from": "anyone"},
    )
    assert rule.status_code == 201, rule.text
    user_id, org_id = await _ids()
    installation = await _installation_id()
    now = datetime.now(UTC)
    async with session_scope(orgs="*") as session:
        head = ArtifactHead(
            org_id=org_id, owner_user_id=user_id, name="c.html", title="Collections", origin="c-1"
        )
        session.add(head)
        await session.flush()
        session.add(
            ArtifactSchedule(
                org_id=org_id, artifact_id=head.id, owner_user_id=user_id, cron="0 7 * * 1", timezone="UTC"
            )
        )
        delegation = Delegation(
            org_id=org_id,
            installation_id=installation,
            user_id=user_id,
            task="delegated_brief",
            needs=[],
            granted_at=now,
            expires_at=now + timedelta(days=30),
            manifest_digest="0" * 64,
        )
        session.add(delegation)
        await session.flush()
        return {"rule": str(rule.json()["id"]), "artifact": str(head.id), "delegation": str(delegation.id)}


async def _switches() -> dict[str, list[bool]]:
    from tranibor_api.db.models import ArtifactSchedule, EventRule, TaskSubscription
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return {
            "schedules": list((await session.execute(select(ArtifactSchedule.enabled))).scalars()),
            "subscriptions": list((await session.execute(select(TaskSubscription.enabled))).scalars()),
            "rules": list((await session.execute(select(EventRule.enabled))).scalars()),
        }


async def _remove(client: AsyncClient, email: str = ANN) -> None:
    user_id, _ = await _ids(email)
    removed = await client.delete(f"{ORG}/members/{user_id}")
    assert removed.status_code == 204, removed.text


# ───────────────────────── frozen on every membership end ─────────────────────────


async def test_a_removal_pauses_everything_in_her_name_revokes_her_delegations_and_nothing_fires(
    ann: AsyncClient, client: AsyncClient
) -> None:
    from tranibor_api.db.models import Delegation, Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.event_rules import decide
    from tranibor_contracts import ChatEvent

    held = await _what_runs_in_her_name(ann)
    assert await _switches() == {"schedules": [True], "subscriptions": [True], "rules": [True]}

    await _remove(client)

    assert await _switches() == {"schedules": [False], "subscriptions": [False], "rules": [False]}
    async with session_scope(orgs="*") as session:
        delegation = await session.get(Delegation, held["delegation"])
        assert delegation is not None and delegation.status == "revoked" and delegation.revoked_at is not None
    space = await _space()
    assert space is not None and space.frozen_at is not None, "kept, and dated for the retention"
    assert await _pass(at(6, 30)) == {}, "07:30 in Paris comes: nothing of hers fires"
    user_id, _ = await _ids()
    event = ChatEvent.model_validate(
        {
            "source": "slack",
            "connector": "slack",
            "instance": "T0TEAM",
            "event_id": "Ev1",
            "kind": "mention",
            "actor": {"id": "U0SOMEONE", "instance": "T0TEAM"},
            "addressed": [{"id": "U0ANN", "instance": "T0TEAM", "why": "mentioned"}],
            "text": "can you look at this?",
            "ts": datetime.now(UTC),
        }
    )
    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        assert (await decide(session, org_id, event, user_id)).outcome == "no_rule"

    # The administrator sees it frozen; its former member does not read it.
    listed = await client.get(f"{ORG}/spaces", params={"state": "frozen"})
    assert [row["user"]["email"] for row in listed.json()["items"]] == [ANN], listed.text
    assert (await ann.get(SPACE)).status_code == 404


async def test_a_turn_and_a_run_in_a_frozen_space_are_refused_space_frozen(
    ann: AsyncClient, client: AsyncClient
) -> None:
    from tranibor_api.db.models import AgentSessionRecord, AssistantInstallation, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services import assistant_tasks, assistants, conversations, spaces

    space = await _space()
    user_id, org_id = await _ids()
    now = datetime.now(UTC)
    async with session_scope(orgs="*") as session:
        record = AgentSessionRecord(
            org_id=org_id,
            project_id=space.id,
            agent_slug="investment-assistant",
            agent_version=1,
            user_id=user_id,
            status="open",
            kind="conversation",
            expires_at=now + timedelta(hours=1),
        )
        session.add(record)
        await session.flush()
        record_id = record.id

    await _remove(client)

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        user = await session.get(User, user_id)
        assert user is not None
        with pytest.raises(spaces.SpaceFrozenError):
            await spaces.space_of(session, organisation, user)
        row = (await session.execute(select(AssistantInstallation))).scalar_one()
        declared = assistant_tasks.task_declaration(
            await assistants.manifest(session, row) or {}, "morning_brief"
        )
        assert declared is not None
        with pytest.raises(ApiError) as run:
            await assistant_tasks.start_run(
                session,
                organisation=organisation,
                row=row,
                user=user,
                declared=declared,
                key_suffix="x",
                trigger="schedule",
            )
        assert run.value.status_code == 409 and run.value.extra["code"] == "space_frozen"
        conversation = await session.get(AgentSessionRecord, record_id)
        assert conversation is not None
        with pytest.raises(ApiError) as turn:
            await conversations.converse(session, conversation, "are you there?")
        assert turn.value.status_code == 409 and turn.value.extra["code"] == "space_frozen"


async def test_an_identity_provider_sign_in_that_maps_her_no_more_freezes_her_space(ann: AsyncClient) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers.auth import _revoke_unmapped_memberships

    await _what_runs_in_her_name(ann)
    user_id, _ = await _ids()
    async with session_scope(orgs="*") as session:
        for row in (await session.execute(select(Membership).where(Membership.user_id == user_id))).scalars():
            row.source = "idp"
    async with session_scope(orgs="*") as session:
        user = await session.get(User, user_id)
        assert user is not None
        await _revoke_unmapped_memberships(session, user, set())
    assert await _switches() == {"schedules": [False], "subscriptions": [False], "rules": [False]}
    space = await _space()
    assert space is not None and space.frozen_at is not None


async def test_a_merge_freezes_the_space_that_stays_with_the_retired_account(
    ann: AsyncClient, client: AsyncClient
) -> None:
    """The target already holds a space in the organisation: the source's stays with the source (ADR 0325),
    which holds no membership any more."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.spaces import is_frozen

    await client.post(f"{ORG}/members", json={"email": "ann@new.test", "role": "viewer"})
    source, _ = await _ids()
    target, _ = await _ids("ann@new.test")
    merged = await client.post(f"/api/v1/platform/users/{source}/merge-into/{target}")
    assert merged.status_code == 200, merged.text
    space = await _space("ann@new.test", owner=source)
    assert space is not None and space.frozen_at is not None
    async with session_scope(orgs="*") as session:
        assert await is_frozen(session, space)
        target_space = await _space("ann@new.test")
        assert target_space.frozen_at is None and not await is_frozen(session, target_space)


async def test_she_comes_back_within_the_window_and_finds_it_unfrozen_with_everything_still_paused(
    ann: AsyncClient, client: AsyncClient
) -> None:
    await _what_runs_in_her_name(ann)
    await _remove(client)
    added = await client.post(f"{ORG}/members", json={"email": ANN, "role": "contributor"})
    assert added.status_code in (200, 201), added.text

    space = await _space()
    assert space is not None and space.frozen_at is None
    shown = await ann.get(SPACE)
    assert shown.status_code == 200 and shown.json()["state"] == "active", shown.text
    assert shown.json()["id"] == space.id, "the same space, its content kept"
    assert await _switches() == {"schedules": [False], "subscriptions": [False], "rules": [False]}


# ───────────────────────── erased after the window ─────────────────────────


async def _content(ann: AsyncClient) -> dict[str, str]:
    """A discussion, a run with a ledger line of 2.50 USD, a memory and an artifact in Ann's space."""
    from tranibor_api.db.models import AgentSessionRecord, ArtifactHead, CostLedger, MemoryStore, WorkItem
    from tranibor_api.db.session import session_scope

    assert (await ann.get(SPACE)).status_code == 200
    space = await _space()
    user_id, org_id = await _ids()
    installation = await _installation_id()
    now = datetime.now(UTC)
    async with session_scope(orgs="*") as session:
        record = AgentSessionRecord(
            org_id=org_id,
            project_id=space.id,
            agent_slug="investment-assistant",
            agent_version=1,
            user_id=user_id,
            status="open",
            kind="conversation",
            expires_at=now + timedelta(hours=1),
        )
        item = WorkItem(project_id=space.id, tracker_key="TASK-1", title="a run", state="open")
        store = MemoryStore(
            org_id=org_id,
            slug="ann",
            display_name="Ann's",
            scope="user",
            owner_key=installation,
            installation_id=installation,
            user_id=user_id,
        )
        head = ArtifactHead(org_id=org_id, owner_user_id=user_id, name="r.html", title="Report", origin="c-9")
        session.add_all([record, item, store, head])
        await session.flush()
        session.add(
            CostLedger(
                project_id=space.id, work_item_id=item.id, cost_usd=2.5, ts=now, provider="p", model="m"
            )
        )
        return {
            "space": space.id,
            "conversation": record.id,
            "item": item.id,
            "store": store.id,
            "head": head.id,
        }


async def _org_total(client: AsyncClient) -> float:
    report = await client.get(f"{ORG}/costs", params={"group_by": "project"})
    assert report.status_code == 200, report.text
    return float(report.json()["total"]["cost_usd"])


async def _still_there(content: dict[str, str]) -> dict[str, bool]:
    from tranibor_api.db.models import AgentSessionRecord, ArtifactHead, MemoryStore, Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return {
            "space": await session.get(Project, content["space"]) is not None,
            "conversation": await session.get(AgentSessionRecord, content["conversation"]) is not None,
            "item": await session.get(WorkItem, content["item"]) is not None,
            "store": await session.get(MemoryStore, content["store"]) is not None,
            "head": await session.get(ArtifactHead, content["head"]) is not None,
        }


async def _purge(days: int) -> int:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.space_erasure import purge_frozen_spaces

    async with session_scope(orgs="*") as session:
        return await purge_frozen_spaces(session, datetime.now(UTC) + timedelta(days=days))


async def test_past_the_window_the_content_is_erased_and_the_ledger_lines_still_sum_in_the_org_report(
    ann: AsyncClient, client: AsyncClient
) -> None:
    from tranibor_api.db.models import AuditLog, CostLedger
    from tranibor_api.db.session import session_scope

    content = await _content(ann)
    total = await _org_total(client)
    assert total >= 2.5
    space = await _space()
    run_id = await a_run(
        {"id": space.id}, status="succeeded", ended_at=datetime.now(UTC), spend_collected=False
    )
    await _remove(client)

    assert await _purge(29) == 0, "within the organisation's 30 days nothing goes"
    assert all((await _still_there(content)).values())

    assert await _purge(31) == 1
    assert not any((await _still_there(content)).values()), await _still_there(content)
    async with session_scope(orgs="*") as session:
        (line,) = (
            (await session.execute(select(CostLedger).where(CostLedger.cost_usd == 2.5))).scalars().all()
        )
        _, org_id = await _ids()
        assert (line.project_id, line.org_id, line.work_item_id) == (None, org_id, None)
        actions = (await session.execute(select(AuditLog.action))).scalars().all()
        assert "space.erase" in actions
        # Its run went with the space, and what it did stayed, naming nobody (ADR 0358).
        summary = select(AuditLog).where(AuditLog.target_id == run_reference(run_id))
        assert (await session.execute(summary)).scalar_one().payload["personal"] is True
    assert await _org_total(client) == total, "the organisation's spend does not drop"
    assert await _purge(60) == 0, "nothing left to erase"


async def test_the_organisation_s_window_is_the_one_applied(ann: AsyncClient, client: AsyncClient) -> None:
    policy = (await client.get(f"{ORG}/space-policy")).json()
    put = await client.put(f"{ORG}/space-policy", json={**policy, "frozen_retention_days": 5})
    assert put.status_code == 200, put.text
    content = await _content(ann)
    await _remove(client)
    assert await _purge(4) == 0
    assert await _purge(6) == 1
    assert not (await _still_there(content))["space"]


async def test_a_space_frozen_with_no_date_is_dated_by_the_pass_and_a_stamp_of_a_member_is_cleared(
    ann: AsyncClient,
) -> None:
    from sqlalchemy import delete
    from tranibor_api.db.models import Membership, Project
    from tranibor_api.db.session import session_scope

    content = await _content(ann)
    await _what_runs_in_her_name(ann)
    async with session_scope(orgs="*") as session:  # a stamp the member's return did not clear
        space = await session.get(Project, content["space"])
        space.frozen_at = datetime.now(UTC) - timedelta(days=90)
    assert await _purge(0) == 0 and (await _space()).frozen_at is None, "a member's space is never erased"

    user_id, _ = await _ids()
    async with session_scope(orgs="*") as session:  # a membership ended by a path that did not freeze
        await session.execute(delete(Membership).where(Membership.user_id == user_id))
    assert await _purge(400) == 0, "dated now: it waits its whole window from this pass"
    assert (await _space()).frozen_at is not None
    assert await _switches() == {"schedules": [False], "subscriptions": [False], "rules": [False]}
    assert await _purge(429) == 0
    assert await _purge(431) == 1


# ───────────────────────── the user's deletion ─────────────────────────


async def test_deleting_a_user_goes_through_the_erasure_and_keeps_the_ledger(
    ann: AsyncClient, client: AsyncClient
) -> None:
    from sqlalchemy.exc import IntegrityError
    from tranibor_api.db.models import CostLedger, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.space_erasure import delete_user

    content = await _content(ann)
    total = await _org_total(client)
    user_id, org_id = await _ids()
    with pytest.raises(IntegrityError):  # the foreign key's cascade would take the space and its ledger
        async with session_scope(orgs="*") as session:
            await session.delete(await session.get(User, user_id))
            await session.flush()
    assert (await _still_there(content))["space"]

    async with session_scope(orgs="*") as session:
        user = await session.get(User, user_id)
        assert user is not None
        assert await delete_user(session, user) == 1
    async with session_scope(orgs="*") as session:
        assert await session.get(User, user_id) is None
        (line,) = (
            (await session.execute(select(CostLedger).where(CostLedger.cost_usd == 2.5))).scalars().all()
        )
        assert (line.project_id, line.org_id) == (None, org_id)
    assert not any((await _still_there(content)).values())
    assert await _org_total(client) == total


async def test_a_frozen_space_spends_nothing(ann: AsyncClient, client: AsyncClient) -> None:
    """The reservation of a stage, and the check before a task's run, read the space's rungs: a frozen space
    gets the refusal, whatever the organisation's audience and caps say."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import space_policy
    from tranibor_api.services.spaces import FROZEN_REFUSAL

    space = await _space()
    async with session_scope(orgs="*") as session:
        assert await space_policy.over_budget(session, space) is None
    await _remove(client)
    async with session_scope(orgs="*") as session:
        assert await space_policy.over_budget(session, space) == FROZEN_REFUSAL
        assert await space_policy.spend_rungs(session, space, work_item_id="w-1") == ({}, FROZEN_REFUSAL)
