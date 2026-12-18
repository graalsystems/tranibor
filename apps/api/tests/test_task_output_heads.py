"""A task's output keeps one address (S103-01, ADR 0335).

Each guard has its test, red without it: two successful runs of a subscribed task write versions 1 and 2
of ONE head, the subscriber's, kept and published to nobody, while each work item keeps its own artifact;
the same content makes no version and a pass replayed writes nothing twice; a shared head's readers keep
the published version at the same address until its owner publishes the new one; a run that did not
succeed, a run of a subscription that is gone, a run of a delegated task whose delegation does not hold,
and a run of a task nobody subscribed to write nothing; the head is never unkept; the erasure by user
takes it, the erasure by subject takes the revisions of the runs it erases and leaves the others. Each
runs on SQLite and, where a PostgreSQL is given, under row-level security (`on_postgres`).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .conftest import without_postgres
from .kits.assistant_tasks import (  # noqa: F401
    ME,
    TASKS,
    _installation_id,
    _ready,
    _runs,
    _subscriber,
    markets,
    offline,
)
from .kits.on_postgres import on_postgres  # noqa: F401 - a fixture, used by name

ARTIFACTS = "/api/v1/artifacts"
NAMED = "    deliver: [inbox]\n    deliver_outputs: [brief]\n"


def _delivers_the_brief(plugins: Path) -> None:
    """The fixture's tasks deliver their `brief` output: what the head keeps (`deliver_outputs`)."""
    manifest = plugins / "investment-assistant" / "0.1.0" / "assistants" / "investment-assistant.yaml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        text.replace(
            "    deliver: [inbox]\n", "    deliver: [inbox]\n    deliver_outputs: [brief]\n"
        ).replace(
            "    deliver: [inbox, email, webhook, teams]\n",
            "    deliver: [inbox]\n    deliver_outputs: [brief]\n",
        ),
        encoding="utf-8",
    )
    workflow = plugins / "investment-assistant" / "0.1.0" / "workflows" / "morning-brief.yaml"
    text = workflow.read_text(encoding="utf-8")
    workflow.write_text(text.replace("by: me}", "by: me, outputs: [brief]}"), encoding="utf-8")


async def _produce(work_item_id: str, *, ended: str | None = "success", **outputs: Any) -> None:
    """The kit's `_produce`, with a run id of its own per work item: two runs started within the same moment
    share their id's first characters."""
    from tranibor_api.db.models import Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.artifacts import record_inline_outputs
    from tranibor_api.services.definitions import work_item_workflow, workflow_model
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, work_item_id)
        assert item is not None
        run = Run(
            id=f"run-{work_item_id}",
            work_item_id=item.id,
            project_id=item.project_id,
            stage_role="brief",
            status="succeeded",
        )
        session.add(run)
        await session.flush()
        project = await session.get(Project, item.project_id)
        assert project is not None
        await record_inline_outputs(session, org_id=project.org_id, item=item, run=run, outputs=outputs)
        if ended is not None:
            states = workflow_model(await work_item_workflow(session, item)).states
            item.state = next(
                (n for n, s in states.items() if s.terminal and str(s.outcome) == ended), item.state
            )
            item.closed_at = utcnow()


async def _pass() -> int:
    """One delivery pass of the task loop, which writes the heads first; the revisions the heads gained."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.task_delivery import deliver_pending
    from tranibor_api.services.task_outputs import write_pending

    async with session_scope(orgs="*") as session:
        await deliver_pending(session)
    async with session_scope(orgs="*") as session:
        return await write_pending(session)  # what is left once the delivery pass ran: nothing


async def _run(
    person: AsyncClient, brief: str, *, task: str = "morning_brief", ended: str = "success"
) -> str:
    ran = await person.post(f"{TASKS}/{task}/run")
    assert ran.status_code == 201, ran.text
    await _produce(ran.json()["work_item_id"], ended=ended, brief=brief)
    return str(ran.json()["work_item_id"])


async def _heads(person: AsyncClient) -> list[dict[str, Any]]:
    answer = await person.get(f"{ME}/artifacts")
    assert answer.status_code == 200, answer.text
    return list(answer.json()["items"])


async def _content(person: AsyncClient, head_id: str, version: int) -> str:
    answer = await person.get(f"{ARTIFACTS}/{head_id}/versions/{version}/content")
    assert answer.status_code == 200, answer.text
    return answer.text


async def _ledger(work_item_id: str) -> dict[str, Any]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, work_item_id)
        assert item is not None
        return dict((item.documents or {}).get("task_head") or {})


async def _subscription_id(email: str) -> str:
    from tranibor_api.db.models import TaskSubscription, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(TaskSubscription.id)
            .join(User, User.id == TaskSubscription.user_id)
            .where(User.email == email)
        )
        return str(found.scalar_one())


async def _subscribed(client: AsyncClient, app: Any, email: str, task: str = "morning_brief") -> AsyncClient:
    person = await _subscriber(client, app, email)
    put = await person.put(f"{TASKS}/{task}", json={})
    assert put.status_code == 200, put.text
    return person


async def _one_head(client: AsyncClient, app: Any, plugins: Path) -> None:
    _delivers_the_brief(plugins)
    await _ready(client)
    mine = await _subscribed(client, app, "mine@northwind.dev")
    other = await _subscriber(client, app, "other@northwind.dev")
    first = await _run(mine, "# Week 1")
    await _pass()
    second = await _run(mine, "# Week 2")
    await _pass()

    (head,) = await _heads(mine)
    assert (
        head["origin"] == f"task:{await _subscription_id('mine@northwind.dev')}" and head["name"] == "brief"
    )
    assert head["title"] == "morning_brief: brief"
    assert head["version"] == 2 and head["kept"] is True
    assert head["shared"] is False and head["published_version"] is None, "nothing publishes by itself"
    detail = (await mine.get(f"{ARTIFACTS}/{head['id']}")).json()
    assert [r["version"] for r in detail["versions"]["items"]] == [2, 1]
    assert [await _content(mine, head["id"], n) for n in (1, 2)] == ["# Week 1", "# Week 2"]
    assert (await _ledger(first))["brief"] == {"artifact": head["id"], "version": 1, "made": True}
    assert (await _ledger(second))["brief"] == {"artifact": head["id"], "version": 2, "made": True}
    # The work items keep their own artifact: the inbox is unchanged.
    inbox = (await mine.get(f"{ME}/inbox")).json()["items"]
    assert sorted(i["work_item_id"] for i in inbox) == sorted([first, second])
    assert await _heads(other) == [] and (await other.get(f"{ARTIFACTS}/{head['id']}")).status_code == 404

    # The same content makes no version, and a pass replayed writes nothing twice.
    third = await _run(mine, "# Week 2")
    assert await _pass() == 0
    assert (await _ledger(third))["brief"] == {"artifact": head["id"], "version": 2, "made": False}
    assert (await _heads(mine))[0]["version"] == 2
    unkept = await mine.delete(f"{ARTIFACTS}/{head['id']}/keep")
    assert unkept.status_code == 409 and unkept.json()["code"] == "from_a_task"


async def _readers(client: AsyncClient, app: Any, plugins: Path) -> None:
    _delivers_the_brief(plugins)
    await _ready(client)
    mine = await _subscribed(client, app, "mine@northwind.dev")
    reader = await _subscriber(client, app, "reader@northwind.dev")
    await _run(mine, "# Week 1")
    await _pass()
    (head,) = await _heads(mine)
    shared = await mine.post(
        f"{ARTIFACTS}/{head['id']}/grants", json={"subject_type": "user", "subject": "reader@northwind.dev"}
    )
    assert shared.status_code == 201, shared.text

    await _run(mine, "# Week 2")
    await _pass()
    read = (await reader.get(f"{ARTIFACTS}/{head['id']}")).json()
    assert read["published_version"] == 1 and await _content(reader, head["id"], 1) == "# Week 1"
    assert read["revision"]["produced_by"]["run_id"] == "work-item", "the run is not named to a reader"
    assert (await reader.get(f"{ARTIFACTS}/{head['id']}/versions/2")).status_code == 404

    published = await mine.post(f"{ARTIFACTS}/{head['id']}/publish", json={"version": 2})
    assert published.status_code == 200, published.text
    read = (await reader.get(f"{ARTIFACTS}/{head['id']}")).json()
    assert read["published_version"] == 2 and await _content(reader, head["id"], 2) == "# Week 2"
    assert len(await _heads(mine)) == 1, "one address"


async def _nothing(client: AsyncClient, app: Any, plugins: Path) -> None:
    _delivers_the_brief(plugins)
    await _ready(client)
    mine = await _subscribed(client, app, "mine@northwind.dev")
    await _run(mine, "# Week 1")
    await _pass()
    (head,) = await _heads(mine)

    cancelled = await _run(mine, "# Skipped", ended="cancelled")
    await _pass()
    assert await _ledger(cancelled) == {"brief": {"skipped": "cancelled"}}

    # A run that ends after its subscription was removed writes nothing, and the head stays.
    ran = await mine.post(f"{TASKS}/morning_brief/run")
    assert (await mine.delete(f"{TASKS}/morning_brief")).status_code == 204
    await _produce(ran.json()["work_item_id"], brief="# Week 2")
    await _pass()
    assert await _ledger(ran.json()["work_item_id"]) == {"brief": {"skipped": "subscription_removed"}}
    (still,) = await _heads(mine)
    assert still["id"] == head["id"] and still["version"] == 1 and still["kept"] is True

    # Not subscribed: the run names no subscription, and is not looked at.
    alone = await _run(mine, "# Alone")
    await _pass()
    assert await _ledger(alone) == {}
    assert len(await _heads(mine)) == 1

    # A delegated task whose delegation does not hold: its run on demand writes no head.
    delegated = await _subscribed(client, app, "delegated@northwind.dev", "delegated_brief")
    run = await _run(delegated, "# Delegated", task="delegated_brief")
    await _pass()
    assert await _ledger(run) == {"brief": {"skipped": "delegation_not_holding"}}
    assert await _heads(delegated) == []


async def _erasures(client: AsyncClient, app: Any, plugins: Path) -> None:
    from tranibor_adapters.fakes import FakeObjectStore
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord, AssistantInstallation, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal
    from tranibor_api.services import person_artifacts
    from tranibor_contracts import Role

    _delivers_the_brief(plugins)
    await _ready(client)
    mine = await _subscribed(client, app, "mine@northwind.dev")
    first = await _run(mine, "# Week 1")
    await _pass()
    await _run(mine, "# Week 2")
    await _pass()
    (head,) = await _heads(mine)

    async with session_scope(orgs="*") as session:
        installation = await session.get(AssistantInstallation, await _installation_id())
        assert installation is not None
        assert await person_artifacts.count_of_subject(session, installation, {}, [first]) == 1
        await person_artifacts.erase_of_subject(
            session, FakeObjectStore(), installation, {}, work_items=[first]
        )
    detail = (await mine.get(f"{ARTIFACTS}/{head['id']}")).json()
    assert [r["version"] for r in detail["versions"]["items"]] == [2], (
        "the erased run's copy goes, the other stays"
    )

    async with session_scope(orgs="*") as session:
        installation = await session.get(AssistantInstallation, await _installation_id())
        user = (await session.execute(select(User).where(User.email == "mine@northwind.dev"))).scalar_one()
        assert installation is not None
        who = Principal(user_id=user.id, email=user.email, org_roles={"northwind": Role.VIEWER})
        said = await person_artifacts.erase_of_person(session, FakeObjectStore(), installation, who)
        assert said["artifacts"] == 1 and said["artifact_copies"] == 0
    async with session_scope(orgs="*") as session:
        assert (await session.execute(select(ArtifactHead.id))).scalars().all() == []
        assert (
            await session.execute(select(ArtifactRecord.id).where(ArtifactRecord.head_id.is_not(None)))
        ).scalars().all() == []


class _Channel:
    """A channel that takes every notice, and keeps what it was sent."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
        self.sent.append({"to": who.user.email, **payload})
        return "sent"


async def _notices() -> list[tuple[str, str, str]]:
    """(kind, reference, status) of every notice of a new version, oldest first."""
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(PersonalNotice)
            .where(PersonalNotice.kind == "artifact_version_ready")
            .order_by(PersonalNotice.created_at)
        )
        return [(n.kind, n.reference, n.status) for n in rows.scalars()]


async def _deliver() -> tuple[dict[str, int], _Channel]:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    async with session_scope(orgs="*") as session:
        for organisation in (await session.execute(select(Organization))).scalars():
            organisation.settings = {**(organisation.settings or {}), personal_notices.SETTING: ["email"]}
    channel = _Channel()
    personal_notices.set_channels({"email": channel})
    try:
        async with session_scope(orgs="*") as session:
            counts = await personal_notices.deliver_due(session)
    finally:
        personal_notices.set_channels(None)
    return counts, channel


async def _told(client: AsyncClient, app: Any, plugins: Path) -> None:
    """S103-02: the owner of a shared head is told once per new version, and not when it no longer waits."""
    _delivers_the_brief(plugins)
    await _ready(client)
    mine = await _subscribed(client, app, "mine@northwind.dev")
    await _subscriber(client, app, "reader@northwind.dev")
    await _run(mine, "# Week 1")
    await _pass()
    assert await _notices() == [], "nobody reads it: nobody waits for a version"
    (head,) = await _heads(mine)
    shared = await mine.post(
        f"{ARTIFACTS}/{head['id']}/grants", json={"subject_type": "user", "subject": "reader@northwind.dev"}
    )
    assert shared.status_code == 201, shared.text

    await _run(mine, "# Week 2")
    await _pass()
    await _pass()
    assert await _notices() == [("artifact_version_ready", f"{head['id']}@2", "queued")]
    await _run(mine, "# Week 3")
    await _pass()
    counts, channel = await _deliver()
    assert counts["moot"] == 1, "version 2 was overtaken by version 3"
    (sent,) = [each for each in channel.sent if each["kind"] == "artifact_version_ready"]
    assert sent["to"] == "mine@northwind.dev" and sent["kind"] == "artifact_version_ready"
    assert sent["line"] == "Version 3 of morning_brief: brief is ready; its readers still read version 1."
    assert sent["url"].endswith(f"/artifacts/{head['id']}") and "# Week" not in str(sent)

    # Published before its notice is delivered: the notice is moot. The same content again tells nothing.
    await _run(mine, "# Week 4")
    await _pass()
    assert (await mine.post(f"{ARTIFACTS}/{head['id']}/publish", json={"version": 4})).status_code == 200
    await _run(mine, "# Week 4")
    await _pass()
    counts, channel = await _deliver()
    assert (counts["sent"], counts["moot"], channel.sent) == (0, 1, [])
    assert [reference for _, reference, _ in await _notices()] == [f"{head['id']}@{n}" for n in (2, 3, 4)]


async def test_two_successful_runs_write_two_versions_of_one_head(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _one_head(client, app, offline)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_two_successful_runs_write_two_versions_of_one_head_under_rls(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _one_head(client, app, offline)


async def test_its_readers_keep_the_published_version_until_the_owner_publishes(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _readers(client, app, offline)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_its_readers_keep_the_published_version_until_the_owner_publishes_under_rls(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _readers(client, app, offline)


async def test_what_writes_nothing(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _nothing(client, app, offline)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_what_writes_nothing_under_rls(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _nothing(client, app, offline)


async def test_the_erasures_take_the_head_or_the_revisions_of_their_runs(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _erasures(client, app, offline)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_the_erasures_take_the_head_or_the_revisions_of_their_runs_under_rls(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _erasures(client, app, offline)


async def test_its_owner_is_told_once_per_version_that_waits(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _told(client, app, offline)


@without_postgres
@pytest.mark.usefixtures("on_postgres")
async def test_its_owner_is_told_once_per_version_that_waits_under_rls(
    client: AsyncClient,
    org: str,
    app: Any,
    offline: Path,  # noqa: F811
    markets: Any,  # noqa: F811
) -> None:
    await _told(client, app, offline)
