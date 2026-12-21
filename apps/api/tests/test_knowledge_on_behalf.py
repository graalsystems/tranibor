"""A run reads a restricted knowledge base on behalf of the person who started it (S42-11e, ADR 0097).

The run is served a restricted base only when its initiator reads it (a grant, a group, ownership,
an administrator); a fan-out child acts for its parent's initiator; a run with nobody behind it is
refused. Checked when the run is prepared and again at every read.

A run a person's standing task started (a schedule, a poll, an event: `subscriber:<email>`, ADR 0273 §12,
S89-59) acts for that person only while the task's standing delegation (ADR 0137) holds, judged at each read;
without one it acts for nobody, and the refusal names the subscriber. The person's own click stays
`person:<email>`.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from .conftest import login
from .kits.assistant_tasks import (  # noqa: F401
    ME,
    TASKS,
    _pass,
    _ready,
    _runs,
    _subscriber,
    at,
    markets,
    offline,
)
from .test_knowledge_files import _pinned, _run
from .test_knowledge_index import _indexed_base
from .test_knowledge_rights import ORG, _uid

READER = "person:reader@northwind.dev"


async def _restricted(client: AsyncClient, slug: str = "architecture", **fields: Any) -> None:
    created = await client.post(ORG, json={"slug": slug, "name": "A", "restricted": True, **fields})
    assert created.status_code == 201, created.text


async def _grant_to(client: AsyncClient, *grants: dict[str, str], slug: str = "architecture") -> None:
    await login(client, "admin@northwind.dev")
    put = await client.put(f"{ORG}/{slug}/grants", json={"grants": list(grants)})
    assert put.status_code == 200, put.text


async def _parent(
    project: dict[str, Any], key: str, initiated_by: str | None, documents: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A work item, and the documents a fan-out child of it carries (`spawn_children`)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = WorkItem(
            project_id=project["id"],
            tracker_key=key,
            title="P",
            state="ready",
            initiated_by=initiated_by,
            documents=documents or {},
        )
        session.add(item)
        await session.flush()
        return {"parent": {"work_item_id": item.id, "key": key}}


@pytest.mark.parametrize(
    "initiated_by",
    [
        "schedule:nightly",
        "tracker:github",
        "a2a:partner",
        "system",
        None,
        "person:",
        "person:nobody@northwind.dev",
    ],
)
async def test_a_run_with_no_reader_behind_it_is_refused_a_restricted_base(
    client: AsyncClient, admin: str, project: dict[str, Any], initiated_by: str | None
) -> None:
    from tranibor_api.knowledge.serving import KnowledgeRefusedError

    await _restricted(client)
    with pytest.raises(KnowledgeRefusedError, match="restricted"):
        await _pinned(project, initiated_by)


async def test_a_base_that_is_not_restricted_is_served_whoever_started_the_run(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    created = await client.post(ORG, json={"slug": "architecture", "name": "A"})
    assert created.status_code == 201, created.text
    assert (await _pinned(project, "schedule:nightly"))[0]["slug"] == "architecture"


async def test_the_initiator_reads_through_a_user_a_group_or_a_project_grant(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.knowledge.serving import KnowledgeRefusedError

    await _restricted(client)
    uid = await _uid(client, "reader@northwind.dev", org_role="viewer", groups=["hr"])
    with pytest.raises(KnowledgeRefusedError):
        await _pinned(project, READER)
    for grant in (
        {"subject_type": "user", "subject": uid, "role": "viewer"},
        {"subject_type": "group", "subject": "hr", "role": "viewer"},
    ):
        await _grant_to(client, grant)
        assert (await _pinned(project, READER))[0]["slug"] == "architecture", grant
    # a project grant counts for a member of that project, not for an organisation-wide viewer
    await _grant_to(client, {"subject_type": "project", "subject": project["slug"], "role": "viewer"})
    with pytest.raises(KnowledgeRefusedError):
        await _pinned(project, READER)
    await _uid(client, "member@northwind.dev", projects={project["slug"]: "contributor"})
    assert await _pinned(project, "mcp:member@northwind.dev")


async def test_an_administrator_reads_every_restricted_base(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _restricted(client)
    assert await _pinned(project, "person:admin@northwind.dev")


async def test_a_fan_out_child_acts_for_its_parents_initiator(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.serving import KnowledgeRefusedError

    await _restricted(client)
    uid = await _uid(client, "reader@northwind.dev", org_role="viewer")
    await _grant_to(client, {"subject_type": "user", "subject": uid, "role": "viewer"})
    of_first = await _parent(project, "BILLING-1", READER)
    of_second = await _parent(project, "BILLING-2", "work_item:BILLING-1", of_first)
    assert await _pinned(project, "work_item:BILLING-2", documents=of_second), "a grandchild follows it"
    of_nightly = await _parent(project, "BILLING-3", "schedule:nightly")
    with pytest.raises(KnowledgeRefusedError, match="acts for nobody"):
        await _pinned(project, "work_item:BILLING-3", documents=of_nightly)
    # A chain that comes back on itself ends.
    of_loop = await _parent(project, "LOOP", "work_item:LOOP")
    async with session_scope(orgs="*") as session:
        loop = await session.get(WorkItem, of_loop["parent"]["work_item_id"])
        assert loop is not None
        loop.documents = of_loop
    with pytest.raises(KnowledgeRefusedError, match="acts for nobody"):
        await _pinned(project, "work_item:LOOP", documents=of_loop)


async def test_a_work_item_follows_the_parent_it_records_and_not_a_key_that_looks_like_one(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """Two projects number their work items alike: only the parent recorded when a child was opened, in the
    child's own project and under the key it names, says whose work it is."""
    from tranibor_api.knowledge.serving import KnowledgeRefusedError

    await _restricted(client)
    uid = await _uid(client, "reader@northwind.dev", org_role="viewer")
    await _grant_to(client, {"subject_type": "user", "subject": uid, "role": "viewer"})
    of_first = await _parent(project, "BILLING-1", READER)
    assert await _pinned(project, "work_item:BILLING-1", documents=of_first)
    created = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "desk", "name": "Desk", "config": {"slug": "desk", "org": "northwind"}},
    )
    assert created.status_code == 201, created.text
    abroad = await _parent(created.json(), "BILLING-1", READER)
    for documents in (None, {}, {"parent": "BILLING-1"}, {"parent": {"key": "BILLING-1"}}, abroad):
        with pytest.raises(KnowledgeRefusedError, match="acts for nobody"):
            await _pinned(project, "work_item:BILLING-1", documents=documents)
    with pytest.raises(KnowledgeRefusedError, match="acts for nobody"):
        await _pinned(project, "work_item:BILLING-9", documents=of_first)


async def test_a_grant_revoked_during_the_run_holds_at_its_next_files_read(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _restricted(client)
    uid = await _uid(client, "reader@northwind.dev", org_role="viewer")
    await _grant_to(client, {"subject_type": "user", "subject": uid, "role": "viewer"})
    token = await _run(project, await _pinned(project, READER), READER)
    headers = {"Authorization": f"Bearer {token}"}
    client.cookies.clear()
    assert (await client.get("/api/v1/internal/runs/run-kb/knowledge", headers=headers)).status_code == 200
    await _grant_to(client)
    client.cookies.clear()
    assert (await client.get("/api/v1/internal/runs/run-kb/knowledge", headers=headers)).status_code == 404


async def test_a_grant_revoked_during_the_run_holds_at_its_next_search(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _indexed_base(client, "architecture", restricted=True)
    uid = await _uid(client, "reader@northwind.dev", org_role="viewer")
    await _grant_to(client, {"subject_type": "user", "subject": uid, "role": "viewer"})
    token = await _run(project, [{"slug": "architecture", "mode": "index"}], READER)
    headers = {"Authorization": f"Bearer {token}"}

    async def hits() -> int:
        client.cookies.clear()
        answer = await client.post(
            "/api/v1/internal/runs/run-kb/knowledge/search", json={"query": "TLS"}, headers=headers
        )
        assert answer.status_code == 200, answer.text
        return len(answer.json()["hits"])

    assert await hits() > 0
    await _grant_to(client)
    assert await hits() == 0


# ───────────────────────── a standing task's run (ADR 0273 §12, S89-59) ─────────────────────────

PARIS = "paris@northwind.dev"
ASSISTANT = "/api/v1/orgs/northwind/assistants/investment-assistant"
#: Long enough for the simulated clock of `kits.assistant_tasks` (2030) and for today's reads.
LONG = 3650
#: A delegated task that reads only `news`, bound under the connector's own identity: a person agrees to it
#: without an identity provider (the kit's delegated tasks read a `user_consent` need).
DELEGATED_NEWS = """  - name: delegated_news
    workflow: workflows/morning-brief.yaml
    triggers: [{ kind: schedule, cron: "30 7 * * 1-5", user_timezone: true }]
    delegation: read_only
    needs: [news]
    deliver: [inbox]
"""


@pytest.fixture
def standing(offline: Path) -> Path:
    """The kit's tasks, and `delegated_news`."""
    manifest = offline / "investment-assistant" / "0.1.0" / "assistants" / "investment-assistant.yaml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(text.replace("tasks:\n", "tasks:\n" + DELEGATED_NEWS, 1), encoding="utf-8")
    return offline


async def _paris_subscribed(
    client: AsyncClient, app: Any, task: str, *, indexed: bool = False
) -> AsyncClient:
    """Paris is in the assistant's audience, reads the restricted base (served as files, or `indexed`) by a
    grant, and runs `task` on a schedule (07:30 in Paris, 06:30 UTC on the kit's Monday)."""
    await _ready(client)
    if indexed:
        await _indexed_base(client, "architecture", restricted=True)
    else:
        await _restricted(client)
    person = await _subscriber(client, app, PARIS)
    await _grant_to(client, {"subject_type": "user", "subject": PARIS, "role": "viewer"})
    put = await person.put(f"{TASKS}/{task}", json={"kind": "schedule", "timezone": "Europe/Paris"})
    assert put.status_code == 200, put.text
    return person


async def _task_run(item: Any, run_id: str) -> str:
    """A run of the task's work item, prepared with the base as an administrator pins it; its token. What the
    read door serves it then depends on the run's own initiator, judged at the read."""
    from tranibor_api.db.models import Project, Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.on_behalf import OnBehalf
    from tranibor_api.knowledge.serving import pin
    from tranibor_api.security import mint_run_token

    async with session_scope(orgs="*") as session:
        space = await session.get(Project, item.project_id)
        assert space is not None
        as_admin = OnBehalf(session, space.org_id, space.id, "person:admin@northwind.dev")
        refs = await pin(session, space.org_id, space.slug, ["architecture"], as_admin)
        session.add(
            Run(
                id=run_id,
                work_item_id=item.id,
                project_id=space.id,
                stage_role="brief",
                status="running",
                stage_input={"knowledge": [ref.model_dump(mode="json") for ref in refs]},
            )
        )
        slug = space.slug
    return mint_run_token(run_id, project_slug=slug, work_item_key=item.tracker_key, ttl_minutes=30)


async def _door(client: AsyncClient, run_id: str, token: str) -> int:
    """What the run's read door answers for its pinned files (`GET /internal/runs/{id}/knowledge`)."""
    client.cookies.clear()
    answer = await client.get(
        f"/api/v1/internal/runs/{run_id}/knowledge", headers={"Authorization": f"Bearer {token}"}
    )
    return answer.status_code


async def _search(client: AsyncClient, run_id: str, token: str) -> int:
    """How many passages the run's search door (`POST /internal/runs/{id}/knowledge/search`) answers; a base
    the run does not act for is filtered out, so none."""
    client.cookies.clear()
    answer = await client.post(
        f"/api/v1/internal/runs/{run_id}/knowledge/search",
        json={"query": "Which TLS version in transit?"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert answer.status_code == 200, answer.text
    return len(answer.json()["hits"])


async def _read(client: AsyncClient, run_id: str, token: str) -> int:
    """What the run's read door (`POST /internal/runs/{id}/knowledge/read`) answers for one document of the
    indexed base."""
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, KnowledgeDocument
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        document_id = (
            await session.execute(
                select(KnowledgeDocument.id)
                .join(KnowledgeBase, KnowledgeBase.id == KnowledgeDocument.knowledge_base_id)
                .where(KnowledgeBase.slug == "architecture", KnowledgeDocument.status == "ready")
                .limit(1)
            )
        ).scalar_one()
    client.cookies.clear()
    answer = await client.post(
        f"/api/v1/internal/runs/{run_id}/knowledge/read",
        json={"knowledge_base": "architecture", "document_id": document_id},
        headers={"Authorization": f"Bearer {token}"},
    )
    return answer.status_code


async def _prepared(item: Any) -> list[dict[str, Any]]:
    """The base pinned for a run of `item` by the orchestrator's stage start (`_knowledge_of_agent`), for an
    agent that reads `architecture`; a refusal is its `KnowledgeRefused` error."""
    from types import SimpleNamespace

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.stage_tools import _knowledge_of_agent

    agent = SimpleNamespace(
        agent=SimpleNamespace(slug="brief"),
        spec=SimpleNamespace(knowledge=[SimpleNamespace(slug="architecture")]),
    )
    async with session_scope(orgs="*") as session:
        space = await session.get(Project, item.project_id)
        assert space is not None
        refs = await _knowledge_of_agent(session, SimpleNamespace(project=space), agent, item)
    return [ref.model_dump(mode="json") for ref in refs]


async def _child(item: Any, key: str) -> Any:
    """A fan-out child of the task's work item, in the same personal space."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        child = WorkItem(
            project_id=item.project_id,
            tracker_key=key,
            title="C",
            state="ready",
            initiated_by=f"work_item:{item.tracker_key}",
            documents={"parent": {"work_item_id": item.id, "key": item.tracker_key}},
        )
        session.add(child)
        await session.flush()
        session.expunge(child)
        return child


async def test_a_scheduled_task_run_without_delegation_reads_no_restricted_base(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any
) -> None:
    """`morning_brief` has no delegation. Its scheduled run is the subscriber's, not the person's: though
    Paris reads the base, the run acts for nobody, at the read door and at a stage start, and the sentence
    names Paris. The same task on Paris's click is `person:` and is served the base."""
    from temporalio.exceptions import ApplicationError

    person = await _paris_subscribed(client, app, "morning_brief")
    assert list((await _pass(at(6, 30))).values()) == ["schedule:20300107T0630Z"]
    ((item, _),) = await _runs(PARIS)
    token = await _task_run(item, "run-standing")

    assert await _door(client, "run-standing", token) == 404, "a standing run reads no restricted base"
    assert item.initiated_by == f"subscriber:{PARIS}"
    assert item.documents["task"]["delegation_id"] is None
    with pytest.raises(ApplicationError, match="acts for nobody") as refused:
        await _prepared(item)
    assert refused.value.type == "KnowledgeRefused" and refused.value.non_retryable
    assert f"a standing task or rule of `{PARIS}`" in str(refused.value)
    child = await _child(item, "CHILD-1")
    with pytest.raises(ApplicationError, match=PARIS):
        await _prepared(child)

    # On demand: the session's identity, and the person reads the base.
    # `again`: the scheduled run is still open, and a plain click would answer it (ADR 0348 §9).
    ran = await person.post(f"{TASKS}/morning_brief/run", params={"again": "true"})
    assert ran.status_code == 201, ran.text
    (manual,) = [i for i, _ in await _runs(PARIS) if i.documents["task"]["trigger"] == "on_demand"]
    assert manual.initiated_by == f"person:{PARIS}"
    assert await _door(client, "run-manual", await _task_run(manual, "run-manual")) == 200
    assert (await _prepared(manual))[0]["slug"] == "architecture"


async def test_a_scheduled_task_run_under_a_valid_delegation_reads_it_while_the_delegation_holds(
    client: AsyncClient, org: str, app: Any, standing: Path, markets: Any
) -> None:
    """`delegated_news` runs under Paris's standing delegation: its run acts for Paris (and so does a
    fan-out child) while the delegation holds, judged at each read; revoked, the next read is refused and says
    why. The delegation backs its own person's run of its own task only."""
    from types import SimpleNamespace

    from temporalio.exceptions import ApplicationError
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.on_behalf import acts_for

    person = await _paris_subscribed(client, app, "delegated_news")
    capped = await client.patch(ASSISTANT, json={"policy_overrides": {"delegation": {"max_days": LONG}}})
    assert capped.status_code == 200, capped.text
    agreement = {
        "org": "northwind",
        "assistant": "investment-assistant",
        "task": "delegated_news",
        "agree_to": ["news"],
        "expires_in_days": LONG,
    }
    agreed = await person.post(f"{ME}/delegations", json=agreement)
    assert agreed.status_code == 201, agreed.text
    delegation = agreed.json()["id"]
    assert list((await _pass(at(6, 30))).values()) == ["schedule:20300107T0630Z"]
    ((item, _),) = await _runs(PARIS)
    assert item.initiated_by == f"subscriber:{PARIS}"
    assert item.documents["task"]["delegation_id"] == delegation
    token = await _task_run(item, "run-delegated")

    assert await _door(client, "run-delegated", token) == 200
    assert (await _prepared(item))[0]["slug"] == "architecture"
    child = await _child(item, "CHILD-2")
    assert (await _prepared(child))[0]["slug"] == "architecture", "a fan-out child, under the same delegation"
    # Paris's delegation backs Paris's runs, not another subscriber's work item that names it.
    borrowed = SimpleNamespace(
        project_id=item.project_id, initiated_by="subscriber:bogota@northwind.dev", documents=item.documents
    )
    with pytest.raises(ApplicationError, match="acts for nobody"):
        await _prepared(borrowed)
    # Nor does it back another task, another installation or another organisation.
    task = item.documents["task"]
    for other in ({"task": "morning_brief"}, {"installation_id": "another-installation"}):
        elsewhere = SimpleNamespace(
            project_id=item.project_id,
            initiated_by=item.initiated_by,
            documents={**item.documents, "task": {**task, **other}},
        )
        with pytest.raises(ApplicationError, match="acts for nobody") as refused:
            await _prepared(elsewhere)
        assert "is not this task's" in str(refused.value), other
    async with session_scope(orgs="*") as session:
        abroad = await acts_for(
            session, "another-organisation", item.project_id, item.initiated_by, item.documents
        )
    assert abroad.email is None and abroad.why == "the delegation its work item names is not this task's"

    revoked = await person.delete(f"{ME}/delegations/{delegation}")
    assert revoked.status_code == 204, revoked.text
    assert await _door(client, "run-delegated", token) == 404, "judged again at the next read"
    with pytest.raises(ApplicationError, match="revoked") as refused:
        await _prepared(item)
    assert PARIS in str(refused.value)


async def test_a_standing_run_searches_and_reads_an_indexed_base_by_its_delegation(
    client: AsyncClient, org: str, app: Any, standing: Path, markets: Any
) -> None:
    """The search door and the read door judge a standing run (`subscriber:`) by the delegation its work item
    names, like the files door: under a valid delegation the run searches and reads the restricted indexed
    base (200); a standing task with none reads nothing (no passage, 404); once the delegation is revoked the
    next search and read are refused."""
    person = await _paris_subscribed(client, app, "delegated_news", indexed=True)
    await client.patch(ASSISTANT, json={"policy_overrides": {"delegation": {"max_days": LONG}}})
    agreement = {
        "org": "northwind",
        "assistant": "investment-assistant",
        "task": "delegated_news",
        "agree_to": ["news"],
        "expires_in_days": LONG,
    }
    agreed = await person.post(f"{ME}/delegations", json=agreement)
    assert agreed.status_code == 201, agreed.text
    assert list((await _pass(at(6, 30))).values()) == ["schedule:20300107T0630Z"]
    ((item, _),) = await _runs(PARIS)
    assert item.documents["task"]["delegation_id"] == agreed.json()["id"]
    token = await _task_run(item, "run-indexed")

    assert await _search(client, "run-indexed", token) > 0
    assert await _read(client, "run-indexed", token) == 200

    revoked = await person.delete(f"{ME}/delegations/{agreed.json()['id']}")
    assert revoked.status_code == 204, revoked.text
    assert await _search(client, "run-indexed", token) == 0, "judged again at the next search"
    assert await _read(client, "run-indexed", token) == 404, "and at the next read"


async def test_a_standing_run_without_delegation_searches_and_reads_nothing_of_an_indexed_base(
    client: AsyncClient, org: str, app: Any, offline: Path, markets: Any
) -> None:
    """`morning_brief` has no delegation: its scheduled run acts for nobody, so its search finds nothing and
    its read is 404, though Paris herself reads the base; her own click on the same task is served."""
    person = await _paris_subscribed(client, app, "morning_brief", indexed=True)
    assert list((await _pass(at(6, 30))).values()) == ["schedule:20300107T0630Z"]
    ((item, _),) = await _runs(PARIS)
    token = await _task_run(item, "run-bare")

    assert await _search(client, "run-bare", token) == 0
    assert await _read(client, "run-bare", token) == 404

    # `again`: the scheduled run is still open, and a plain click would answer it (ADR 0348 §9).
    ran = await person.post(f"{TASKS}/morning_brief/run", params={"again": "true"})
    assert ran.status_code == 201, ran.text
    (manual,) = [i for i, _ in await _runs(PARIS) if i.documents["task"]["trigger"] == "on_demand"]
    manual_token = await _task_run(manual, "run-click")
    assert await _search(client, "run-click", manual_token) > 0
    assert await _read(client, "run-click", manual_token) == 200


# ───────────────── the accepted responsible person (ADR 0248 §1-2, S89-81) ─────────────────

HOLDER, NEXT, WRITER = "holder@northwind.dev", "next@northwind.dev", "reader@northwind.dev"


async def _held(
    project_id: str,
    key: str,
    holder: str | None,
    state: str = "accepted",
    initiated_by: str | None = "schedule:nightly",
) -> str:
    """A work item of the project held by `holder` in `state`, as the gestures of S89-76 leave it."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(
            project_id=project_id, tracker_key=key, title="T", state="ready", initiated_by=initiated_by
        )
        session.add(item)
        await session.flush()
        item_id = str(item.id)
    if holder is not None:
        await _hand_to(item_id, holder, state)
    return item_id


async def _hand_to(item_id: str, holder: str | None, state: str = "accepted") -> None:
    """The item changes hands, or is released (`holder` None), as `hand over` and `release` leave it."""
    from sqlalchemy import select
    from tranibor_api.db.models import User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        if holder is None:
            item.responsible_user_id = item.responsible_state = None
            item.responsible_since = item.responsible_source = None
            return
        item.responsible_user_id = (
            await session.execute(select(User.id).where(User.email == holder))
        ).scalar_one()
        item.responsible_state, item.responsible_since, item.responsible_source = state, utcnow(), "handover"


async def _subject(project_id: str, item_id: str) -> tuple[str | None, str | None, str | None]:
    """What a stage start pins `architecture` for: the person the item acts for, the subject that names them
    and, when refused, the sentence."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.on_behalf import OnBehalf
    from tranibor_api.knowledge.serving import KnowledgeRefusedError, pin

    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        space = await session.get(Project, project_id)
        assert item is not None and space is not None
        on_behalf = OnBehalf.for_item(session, space.org_id, item)
        try:
            await pin(session, space.org_id, space.slug, ["architecture"], on_behalf)
        except KnowledgeRefusedError as refusal:
            return on_behalf.email, on_behalf.subject, str(refusal)
        return on_behalf.email, on_behalf.subject, None


async def _contributors(client: AsyncClient, project: dict[str, Any], *emails: str) -> dict[str, str]:
    """Each person, a contributor of the project (who holds `item:control`) and no more: their ids."""
    return {email: await _uid(client, email, projects={project["slug"]: "contributor"}) for email in emails}


def _viewer(user_id: str) -> dict[str, str]:
    return {"subject_type": "user", "subject": user_id, "role": "viewer"}


async def test_an_accepted_responsible_person_is_the_runs_subject(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The holder's rights decide, not the initiator's: an item nobody started is served to its holder, and
    an item started by a reader of the base is refused when its holder does not read it."""
    await _restricted(client)
    ids = await _contributors(client, project, HOLDER, NEXT, WRITER)
    await _grant_to(client, _viewer(ids[HOLDER]), _viewer(ids[WRITER]))
    pid = project["id"]

    started_by_nobody = await _held(pid, "ACC-1", HOLDER)
    assert await _subject(pid, started_by_nobody) == (HOLDER, f"responsible:{ids[HOLDER]}", None)

    # `reader` started it and reads the base; `next` holds it and does not: the run is not served.
    not_the_initiators = await _held(pid, "ACC-2", NEXT, initiated_by=f"person:{WRITER}")
    email, subject, refused = await _subject(pid, not_the_initiators)
    assert (email, subject) == (NEXT, f"responsible:{ids[NEXT]}"), "it acts for the holder, not the initiator"
    assert refused is not None and f"`{NEXT}` may not read it" in refused, "the sentence names the holder"

    # the reverse: `holder` reads, the initiator `next` does not
    lent_nothing = await _held(pid, "ACC-3", HOLDER, initiated_by=f"person:{NEXT}")
    assert (await _subject(pid, lent_nothing))[0] == HOLDER


async def test_an_offered_item_names_no_subject(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """An offer is not consent: an item only offered, or held by someone who can no longer hold it, acts for
    its initiator as it did, or for nobody."""
    await _restricted(client)
    ids = await _contributors(client, project, HOLDER, WRITER)
    viewer = await _uid(client, NEXT, org_role="viewer")  # no `item:control` anywhere
    await _grant_to(client, _viewer(ids[HOLDER]), _viewer(ids[WRITER]), _viewer(viewer))
    pid = project["id"]

    offered = await _held(pid, "OFF-1", HOLDER, "offered")
    email, subject, refused = await _subject(pid, offered)
    assert (email, subject) == (None, None) and refused is not None and "acts for nobody" in refused

    offered_to_an_initiator = await _held(pid, "OFF-2", HOLDER, "offered", initiated_by=f"person:{WRITER}")
    assert await _subject(pid, offered_to_an_initiator) == (WRITER, f"initiator:{ids[WRITER]}", None)

    lost_control = await _held(pid, "OFF-3", NEXT, initiated_by=f"person:{WRITER}")
    assert await _subject(pid, lost_control) == (
        WRITER,
        f"initiator:{ids[WRITER]}",
        None,
    ), "an accepted holder who may no longer hold the item counts as nobody (ADR 0247 §3)"


async def test_an_accepted_subscriber_item_keeps_its_delegation_subject(
    client: AsyncClient, org: str, app: Any, standing: Path, markets: Any
) -> None:
    """Paris's standing task runs under her delegation. She then takes charge of the item herself and the
    subject stays `delegation:<id>`: an acceptance neither widens the delegation's bound nor lifts the
    refusal that follows its revocation (ADR 0248 §1)."""
    person = await _paris_subscribed(client, app, "delegated_news")
    capped = await client.patch(ASSISTANT, json={"policy_overrides": {"delegation": {"max_days": LONG}}})
    assert capped.status_code == 200, capped.text
    agreed = await person.post(
        f"{ME}/delegations",
        json={
            "org": "northwind",
            "assistant": "investment-assistant",
            "task": "delegated_news",
            "agree_to": ["news"],
            "expires_in_days": LONG,
        },
    )
    assert agreed.status_code == 201, agreed.text
    delegation = agreed.json()["id"]
    assert list((await _pass(at(6, 30))).values()) == ["schedule:20300107T0630Z"]
    ((item, _),) = await _runs(PARIS)
    await _hand_to(item.id, PARIS)

    assert await _subject(item.project_id, item.id) == (PARIS, f"delegation:{delegation}", None)
    revoked = await person.delete(f"{ME}/delegations/{delegation}")
    assert revoked.status_code == 204, revoked.text
    email, subject, refused = await _subject(item.project_id, item.id)
    assert (email, subject) == (None, None), "no delegation: nobody, though Paris holds the item and reads"
    assert refused is not None and "revoked" in refused and PARIS in refused


async def _placed_run(
    project: dict[str, Any],
    item_id: str,
    key: str,
    run_id: str,
    subject: str,
    knowledge: list[dict[str, Any]] | None = None,
) -> str:
    """A run of the item placed with `subject` as it acted at its stage start, over what an administrator
    pinned (or the `knowledge` given: an `index` base); its token."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_api.security import mint_run_token

    if knowledge is None:
        knowledge = await _pinned(project, "person:admin@northwind.dev")
    async with session_scope(orgs="*") as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=item_id,
                project_id=project["id"],
                stage_role="implement",
                status="running",
                stage_input={"knowledge": knowledge},
                executed_at="platform",
                credential="gateway",
                on_behalf_of=subject,
            )
        )
    return mint_run_token(run_id, project_slug=project["slug"], work_item_key=key, ttl_minutes=30)


async def _run_refusal(run_id: str) -> str | None:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase, Project, Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.on_behalf import OnBehalf

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None
        item, space = (
            await session.get(WorkItem, run.work_item_id),
            await session.get(Project, run.project_id),
        )
        assert item is not None and space is not None
        base = (
            await session.execute(select(KnowledgeBase).where(KnowledgeBase.slug == "architecture"))
        ).scalar_one()
        return await OnBehalf.for_run(session, space.org_id, run, item).refusal(base, space.slug)


async def test_after_a_hand_over_the_previous_subject_reads_nothing(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """A run keeps the subject it started with, compared with the item's at every read: once the item is
    handed over, accepted by the next person, or released, the previous holder's run reads no restricted
    base, though that person still reads it themself. The next holder's own run is served."""
    await _restricted(client)
    ids = await _contributors(client, project, HOLDER, NEXT)
    await _grant_to(client, _viewer(ids[HOLDER]), _viewer(ids[NEXT]))
    item = await _held(project["id"], "HAND-1", HOLDER)
    old = await _placed_run(project, item, "HAND-1", "run-old", f"responsible:{ids[HOLDER]}")
    assert await _door(client, "run-old", old) == 200
    assert await _run_refusal("run-old") is None

    await _hand_to(item, NEXT, "offered")
    assert await _door(client, "run-old", old) == 404, "offered to someone else: the previous subject is out"
    await _hand_to(item, NEXT)
    assert await _door(client, "run-old", old) == 404, "accepted by someone else since the run started"
    refused = await _run_refusal("run-old")
    assert refused is not None and HOLDER in refused and NEXT in refused, "the sentence names both people"

    new = await _placed_run(project, item, "HAND-1", "run-new", f"responsible:{ids[NEXT]}")
    assert await _door(client, "run-new", new) == 200

    await _hand_to(item, None)
    assert await _door(client, "run-new", new) == 404, "released: nobody holds it any more"
    assert await _door(client, "run-old", old) == 404


async def test_after_a_hand_over_the_previous_subject_searches_and_reads_nothing(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """The same hand-over through the two other run knowledge routes (`searchRunKnowledge`,
    `readRunKnowledge`): the previous holder's run finds and reads nothing, the next holder's is served."""
    from .test_knowledge_index import _indexed_base

    await _indexed_base(client, "architecture", restricted=True)
    ids = await _contributors(client, project, HOLDER, NEXT)
    await _grant_to(client, _viewer(ids[HOLDER]), _viewer(ids[NEXT]))
    item = await _held(project["id"], "HAND-2", HOLDER)
    index = [{"slug": "architecture", "mode": "index"}]
    old = await _placed_run(project, item, "HAND-2", "run-old", f"responsible:{ids[HOLDER]}", index)
    new = await _placed_run(project, item, "HAND-2", "run-new", f"responsible:{ids[NEXT]}", index)

    async def search(run_id: str, token: str) -> tuple[int, list[dict[str, Any]]]:
        client.cookies.clear()
        answer = await client.post(
            f"/api/v1/internal/runs/{run_id}/knowledge/search",
            json={"query": "TLS"},
            headers={"Authorization": f"Bearer {token}"},
        )
        return answer.status_code, (answer.json()["hits"] if answer.status_code == 200 else [])

    async def read(run_id: str, token: str, document_id: str) -> int:
        client.cookies.clear()
        answer = await client.post(
            f"/api/v1/internal/runs/{run_id}/knowledge/read",
            json={"knowledge_base": "architecture", "document_id": document_id},
            headers={"Authorization": f"Bearer {token}"},
        )
        return answer.status_code

    status, hits = await search("run-old", old)
    assert status == 200 and hits, "before the hand-over the holder's run finds the base"
    document = hits[0]["document_id"]
    assert await read("run-old", old, document) == 200

    await _hand_to(item, NEXT)
    assert (await search("run-old", old))[1] == [], "the previous subject finds nothing"
    assert await read("run-old", old, document) == 404, "and reads nothing"
    assert (await search("run-new", new))[1], "the next holder's run is served"
    assert await read("run-new", new, document) == 200
