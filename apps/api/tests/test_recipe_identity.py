"""Who a recipe's calls are made as (ADR 0334 §3-4, S102-03).

A recipe's run (a work item of the `make` task) started by its owner's gesture calls as them, their member
secrets included; a run nobody started by hand (its schedule, `subscriber:`) reaches only what needs no
person, and any other call is `identity_unavailable` (422), reaches nothing, is never made under the
connector's own identity instead, and stops the schedule that started the run, saying which operation and
why. A confirmed action plays as the person who confirmed it, not as its initiator. Each guard removed once
turns a case below red. The connectors and the data are invented.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.recipe_identity import CALL, _recipe, _schedule, seeded  # noqa: F401
from .test_broker import _prepare, supplier  # noqa: F401 - a fixture imported for its use here
from .test_member_secrets import (  # noqa: F401 - fixtures imported for their use here
    ADMIN,
    CAROL,
    FIELDS,
    TOKEN,
    Server,
    _put,
    sealed_store,
    server,
)

# ───────────────────────── a run its owner started ─────────────────────────


async def test_a_recipe_run_its_owner_started_calls_as_them_their_member_secrets_included(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    base, headers = seeded
    found = await _recipe(client, initiated_by=f"person:{ADMIN}", scheduled=False)

    called = await client.post(f"{base}/{CALL}", headers=headers, json={})
    assert called.status_code == 200 and called.json()["status_code"] == 200, called.text
    (sent,) = server.calls
    assert sent.headers["x-tranibor-member-secret-user-token"] == TOKEN, "the owner's own secret travelled"
    assert sent.headers["authorization"] == "Bearer platform-token"
    assert TOKEN not in called.text
    assert (await _schedule(found["artifact"])).enabled is True, "a gesture's run stops no schedule"


async def test_a_recipe_run_its_owner_started_reads_as_them_from_a_connector_with_no_identity_of_its_own(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    # A connector that declares only the person's mode is called as the owner, never as itself.
    from tranibor_api.db.models import OrgConnector, Project, Run
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.broker import BrokerTool
    from tranibor_api.services.identity_exchange import USER_EXCHANGE
    from tranibor_api.services.task_reads import acting_for_read

    found = await _recipe(client, initiated_by=f"person:{ADMIN}", scheduled=False)
    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (await session.execute(select(OrgConnector))).scalar_one()
        connector.config = {
            **(connector.config or {}),
            "identity_modes": [USER_EXCHANGE],
            "token_exchange": {"audience": "ledger"},
        }
        (run,) = (await session.execute(select(Run))).scalars().all()
        project = await session.get(Project, run.project_id)
        assert project is not None
        project.kind, project.owner_user_id = "personal", found["owner"]  # a make runs in a personal space
        tool = BrokerTool(CALL, connector, SimpleNamespace(name="stock"))  # type: ignore[arg-type]
        acting, task_run, _ = await acting_for_read(session, run, tool)
    assert task_run is not None
    assert acting is not None and acting.mode == USER_EXCHANGE and acting.user_id == found["owner"]


# ───────────────────────── a run its schedule started ─────────────────────────


async def test_a_scheduled_run_never_calls_a_server_that_needs_a_person_and_its_schedule_stops_saying_why(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    base, headers = seeded
    found = await _recipe(client, initiated_by=f"subscriber:{ADMIN}")

    refused = await client.post(f"{base}/{CALL}", headers=headers, json={})
    assert refused.status_code == 200, refused.text
    answer = refused.json()
    assert answer["status_code"] == 422 and answer["result"]["type"] == "identity_unavailable", answer
    # No fallback: nothing reached the server, neither with a person's secret nor under its own account.
    assert server.requests == [], "the call was made all the same"
    stopped = await _schedule(found["artifact"])
    assert stopped.enabled is False
    assert CALL in str(stopped.stopped) and "secret of their own" in str(stopped.stopped), stopped.stopped
    assert "connector's own account" in str(stopped.stopped)
    assert TOKEN not in json.dumps(answer)

    # Stopped once: the next call of the same run is refused the same way and leaves the sentence as it was.
    again = await client.post(f"{base}/{CALL}", headers=headers, json={})
    assert again.json()["status_code"] == 422 and server.requests == []
    assert (await _schedule(found["artifact"])).stopped == stopped.stopped


async def test_a_scheduled_run_reaches_a_connector_in_its_own_identity_that_asks_no_person(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    base, headers = seeded
    found = await _recipe(client, initiated_by=f"subscriber:{ADMIN}", member_secrets=False)

    called = await client.post(f"{base}/{CALL}", headers=headers, json={})
    assert called.json()["status_code"] == 200, called.text
    (sent,) = server.calls
    assert sent.headers["authorization"] == "Bearer platform-token"
    assert not [h for h in sent.headers if "member-secret" in h]
    assert (await _schedule(found["artifact"])).enabled is True


async def test_a_scheduled_run_never_reads_as_its_owner_without_a_delegation(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    # A connector with no identity of its own would be read as the owner: with nobody behind the run, refused.
    from tranibor_api.db.models import OrgConnector, Project, Run
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.broker import BrokerTool
    from tranibor_api.services.identity_exchange import USER_EXCHANGE
    from tranibor_api.services.task_reads import NobodyBehind, acting_for_read

    found = await _recipe(client, initiated_by=f"subscriber:{ADMIN}", member_secrets=False)
    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (await session.execute(select(OrgConnector))).scalar_one()
        connector.config = {
            **(connector.config or {}),
            "identity_modes": [USER_EXCHANGE],
            "token_exchange": {"audience": "ledger"},
        }
        (run,) = (await session.execute(select(Run))).scalars().all()
        project = await session.get(Project, run.project_id)
        assert project is not None
        project.kind, project.owner_user_id = "personal", found["owner"]
        tool = BrokerTool(CALL, connector, SimpleNamespace(name="stock"))  # type: ignore[arg-type]
        with pytest.raises(NobodyBehind) as refused:
            await acting_for_read(session, run, tool)
    assert refused.value.code == "identity_unavailable" and refused.value.status == 422
    assert "reads as you" in str(refused.value)
    stopped = await _schedule(found["artifact"])
    assert stopped.enabled is False and CALL in str(stopped.stopped)


def test_a_valid_delegation_is_what_lets_a_scheduled_run_read_as_its_owner() -> None:
    from tranibor_api.services.identity_exchange import SERVICE, USER_CONSENT, USER_EXCHANGE, Acting
    from tranibor_api.services.task_reads import _why_a_person

    plain = SimpleNamespace(connector=SimpleNamespace(name="ledger", plugin_server=None))
    asking = SimpleNamespace(
        connector=SimpleNamespace(name="ledger", plugin_server={"member_secret_fields": FIELDS})
    )
    for mode in (USER_EXCHANGE, USER_CONSENT):
        person = Acting(mode, user_id="u1")
        assert _why_a_person(plain, person, delegated=False) is not None  # type: ignore[arg-type]
        assert _why_a_person(plain, person, delegated=True) is None  # type: ignore[arg-type]
    for acting in (None, Acting(SERVICE)):
        assert _why_a_person(plain, acting, delegated=False) is None  # type: ignore[arg-type]
        # A delegation carries no member secret: a server that asks one has nobody to send it for.
        assert _why_a_person(asking, acting, delegated=True) is not None  # type: ignore[arg-type]


async def test_a_schedule_that_already_moved_on_is_not_stopped_by_an_older_run(
    client: AsyncClient, seeded: tuple[str, dict[str, str]], server: Server
) -> None:
    from tranibor_api.db.models import ArtifactSchedule
    from tranibor_api.db.session import ALL_ORGS, session_scope

    base, headers = seeded
    found = await _recipe(client, initiated_by=f"subscriber:{ADMIN}")
    async with session_scope(orgs=ALL_ORGS) as session:
        row = (await session.execute(select(ArtifactSchedule))).scalar_one()
        row.last_work_item_id = "a-later-run"
    refused = await client.post(f"{base}/{CALL}", headers=headers, json={})
    assert refused.json()["status_code"] == 422 and server.requests == []
    assert (await _schedule(found["artifact"])).enabled is True


# ───────────────────── a task that is not a recipe (ADR 0137 point 5, #3404) ─────────────────────


async def _task_not_a_recipe(client: AsyncClient, *, initiated_by: str) -> dict[str, str]:
    """The scene of `_recipe`, but its work item is a plain assistant task (ADR 0137) started with no
    delegation, its need bound in `user_exchange`, and its subscription the one that started the run."""
    from tranibor_api.db.models import (
        AssistantToolBinding,
        OrgConnector,
        Project,
        Run,
        TaskSubscription,
        WorkItem,
    )
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.identity_exchange import USER_EXCHANGE

    found = await _recipe(client, initiated_by=initiated_by, member_secrets=False)
    async with session_scope(orgs=ALL_ORGS) as session:
        item = await session.get(WorkItem, found["item"])
        assert item is not None
        task = dict((item.documents or {})["task"])
        installation_id = task["installation_id"]
        connector = (await session.execute(select(OrgConnector))).scalar_one()
        connector.config = {
            **(connector.config or {}),
            "identity_modes": [USER_EXCHANGE],
            "token_exchange": {"audience": "ledger"},
        }
        session.add(
            AssistantToolBinding(
                org_id=connector.org_id,
                installation_id=installation_id,
                need="ledger",
                connector_id=connector.id,
                operations=["stock"],
                identity=USER_EXCHANGE,
            )
        )
        sub = TaskSubscription(
            org_id=connector.org_id,
            installation_id=installation_id,
            user_id=found["owner"],
            task="brief",
            trigger={"kind": "schedule", "cron": "0 7 * * *", "timezone": "UTC"},
            delegation_id=None,
        )
        session.add(sub)
        await session.flush()
        item.documents = {"task": {**task, "task": "brief", "subscription_id": sub.id}}
        run = (await session.execute(select(Run))).scalars().one()
        project = await session.get(Project, run.project_id)
        assert project is not None
        project.kind, project.owner_user_id = "personal", found["owner"]
        found["subscription"] = sub.id
    return found


async def _read_as_task(*, expect_refusal: bool = False) -> Any:
    """The task's step reads `CALL`; a refusal is caught inside the session, as the broker's route does, so
    that what the refusal wrote (the stopped subscription) is committed."""
    from tranibor_api.db.models import OrgConnector, Run
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.broker import BrokerTool
    from tranibor_api.services.task_reads import NobodyBehind, acting_for_read

    async with session_scope(orgs=ALL_ORGS) as session:
        connector = (await session.execute(select(OrgConnector))).scalar_one()
        run = (await session.execute(select(Run))).scalars().one()
        tool = BrokerTool(CALL, connector, SimpleNamespace(name="stock"))  # type: ignore[arg-type]
        if not expect_refusal:
            return await acting_for_read(session, run, tool)
        with pytest.raises(NobodyBehind) as refused:
            await acting_for_read(session, run, tool)
        return refused.value


async def test_a_scheduled_task_with_no_delegation_never_reads_as_its_owner_and_its_subscription_stops(
    client: AsyncClient, seeded: tuple[str, dict[str, str]]
) -> None:
    from tranibor_api.db.models import TaskSubscription
    from tranibor_api.db.session import ALL_ORGS, session_scope

    found = await _task_not_a_recipe(client, initiated_by=f"subscriber:{ADMIN}")

    refused = await _read_as_task(expect_refusal=True)
    assert refused.code == "identity_unavailable" and refused.status == 422
    assert "reads as you" in str(refused) and "standing delegation" in str(refused)
    async with session_scope(orgs=ALL_ORGS) as session:
        sub = await session.get(TaskSubscription, found["subscription"])
        assert sub is not None
        assert sub.enabled is False
        assert CALL in str(sub.last_refusal) and "reads as you" in str(sub.last_refusal)


async def test_a_task_the_person_started_by_hand_still_reads_as_them_with_no_delegation(
    client: AsyncClient, seeded: tuple[str, dict[str, str]]
) -> None:
    from tranibor_api.db.models import TaskSubscription
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.identity_exchange import USER_EXCHANGE

    found = await _task_not_a_recipe(client, initiated_by=f"person:{ADMIN}")

    acting, task_run, _ = await _read_as_task()
    assert task_run is not None
    assert acting is not None and acting.mode == USER_EXCHANGE and acting.user_id == found["owner"]
    async with session_scope(orgs=ALL_ORGS) as session:
        sub = await session.get(TaskSubscription, found["subscription"])
        assert sub is not None and sub.enabled is True


# ───────────────────────── a confirmed action ─────────────────────────


async def test_a_confirmed_action_plays_as_its_confirmer_and_an_approval_keeps_the_initiator(
    client: AsyncClient, seeded: tuple[str, dict[str, str]]
) -> None:
    from tranibor_api.db.models import Organization, User, WorkItem
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.member_secrets import CONFIRMS, person_of_action

    async with session_scope(orgs=ALL_ORGS) as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        ids = {u.email: u.id for u in (await session.execute(select(User))).scalars()}
        item = (await session.execute(select(WorkItem))).scalars().one()
        item.initiated_by = f"person:{ADMIN}"
        await session.flush()

        def action(*decisions: dict[str, Any]) -> Any:
            return SimpleNamespace(work_item_id=item.id, run_id=None, decisions=list(decisions))

        approved = {"by": CAROL, "decision": "approve"}
        confirmed = {**approved, CONFIRMS: True}
        assert await person_of_action(session, action(), org_id) == ids[ADMIN], "no decision: the initiator"
        assert await person_of_action(session, action(approved), org_id) == ids[ADMIN], (
            "an approver is not the person the write is made for"
        )
        assert await person_of_action(session, action(confirmed), org_id) == ids[CAROL], "its confirmer"
        assert await person_of_action(session, action(approved, confirmed), org_id) == ids[CAROL]
        refused = {**confirmed, "decision": "reject"}
        assert await person_of_action(session, action(refused), org_id) == ids[ADMIN]
        gone = {**confirmed, "by": "nobody@elsewhere.dev"}
        assert await person_of_action(session, action(gone), org_id) is None, (
            "a confirmer who is not a member sends nothing, never the initiator's secrets"
        )
