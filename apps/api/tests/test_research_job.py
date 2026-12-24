# SPDX-License-Identifier: Apache-2.0
"""The Research switch of a discussion: `POST|GET /me/conversations/{id}/jobs` (S63-77, ADR 0239).

Each guard has its test. A person session starts the research task (the focus card and the discussion's
files go in as inputs, a discussion with files marks the run restricted); an API token is refused and starts
nothing; the run lives in the person's personal space and is charged to it, with no delegation, so it never
reads platform data as them; the model's proposal starts nothing until the person confirms it; `GET` shows
the state, the step, counts from the run's journal and the elapsed time; stop is the work item's own action;
and the report still reaches the discussion when the API process that started the run is gone.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from .kits.assistant_install import FIXTURE
from .kits.assistant_tasks import (  # noqa: F401
    ME,
    _produce,
    _ready,
    _runs,
    as_admin,
    markets,
)
from .kits.task_inputs import (
    PERSON,
    REPORT,
    SUMMARY,
    _actions,
    _call,
    _messages,
    _report_data,
    _setup,
)
from .test_agent_sessions import Upstream, upstream  # noqa: F401

WORKFLOW = """apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: research
  version: 1
  inputs:
    type: object
    properties:
      question: {type: string, minLength: 1, maxLength: 2000}
      focus: {type: string, maxLength: 20000}
      files: {type: array, maxItems: 20, items: {type: string, maxLength: 500}}
      restricted: {type: boolean, default: false}
      check_plan: {type: boolean, default: false}
    required: [question]
    additionalProperties: false
actors:
  me: {type: human, group: investors}
states:
  brief: {display: Gathering, kind: wait}
  done: {display: Report ready, terminal: true}
transitions:
  - {id: t-done, from: brief, to: done, by: me}
"""

TASKS_BLOCK = """tasks:
  - name: research
    workflow: workflows/research.yaml
    triggers: [{ kind: on_demand }]
    delegation: none
    confirm: proposal
    deliver: [inbox, conversation]
    max_cost_usd: 2
"""

CONVERSATIONS = f"{ME}/conversations"


@pytest.fixture
def research_plugin(tmp_path: Path) -> Iterator[Path]:
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    target = root / "investment-assistant" / "0.1.0"
    shutil.copytree(FIXTURE, target)
    manifest = target / "assistants" / "investment-assistant.yaml"
    text = manifest.read_text(encoding="utf-8")
    start, end = text.index("tasks:\n"), text.index("surfaces:\n")
    manifest.write_text(text[:start] + TASKS_BLOCK + text[end:], encoding="utf-8")
    (target / "workflows" / "research.yaml").write_text(WORKFLOW, encoding="utf-8")
    use_plugin_supply(OfflineDirectory(root))
    yield root
    use_plugin_supply(None)


def _bearer(app: Any, token: str) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers={"Authorization": f"Bearer {token}"}
    )


async def _jobs(client: AsyncClient, conversation: str) -> list[dict[str, Any]]:
    listed = await client.get(f"{CONVERSATIONS}/{conversation}/jobs")
    assert listed.status_code == 200, listed.text
    return list(listed.json()["items"])


QUESTION = {"task": "research", "question": "Is the sector overheated?"}


async def test_the_switch_starts_the_research_run_and_the_list_shows_its_progress(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
) -> None:
    mine, conversation = await _setup(client, app)
    assert await _jobs(mine, conversation) == []

    started = await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)
    assert started.status_code == 201, started.text
    ((item, owner),) = await _runs()
    assert owner == PERSON and item.initiated_by == f"person:{PERSON}"
    assert item.fields["question"] == QUESTION["question"]
    assert item.fields["restricted"] is False, "no file, nothing restricted: the input's default"
    # S63-94 (ADR 0235 §3 and ADR 0239 §2 as amended): a discussion about everything has no card, so its
    # research has no focus input; the question alone says what it is about.
    assert "focus" not in item.fields, "no focus card for a discussion about everything"
    assert item.documents["task"]["conversation_id"] == conversation

    (job,) = await _jobs(mine, conversation)
    assert job["id"] == item.id == started.json()["id"]
    assert (job["task"], job["status"], job["step"]) == ("research", "running", "Gathering")
    assert job["counts"] == {"steps": 0, "sources_read": 0, "searches": 0}
    assert job["elapsed_seconds"] >= 0 and job["ended_at"] is None

    await _journal(item.id, [{"tool": "web_search"}, {"tool": "web_fetch"}, {"tool": "web_fetch"}, {}])
    (job,) = await _jobs(mine, conversation)
    assert job["counts"] == {"steps": 4, "sources_read": 2, "searches": 1}, "counted from the run's events"

    stopped = await mine.post(f"/api/v1/work-items/{item.id}/actions", json={"action": "stop"})
    assert stopped.status_code == 202, stopped.text
    assert (await mine.post(f"{CONVERSATIONS}/{conversation}/jobs/{item.id}/stop")).status_code == 404

    refused = await mine.post(
        f"{CONVERSATIONS}/{conversation}/jobs", json={"task": "research", "question": " "}
    )
    assert refused.status_code == 422
    assert (
        await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json={"task": "other", "question": "q"})
    ).status_code == 422
    assert len(await _runs()) == 1


async def test_an_old_job_is_found_whatever_else_the_person_has_made_since(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
) -> None:
    """S63-95: the list used to read the person's 300 newest personal work items and filter in Python, so
    the job of a long-lived discussion dropped out once 300 other items were newer."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    mine, conversation = await _setup(client, app)
    started = await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)
    assert started.status_code == 201, started.text
    ((item, _owner),) = await _runs()
    async with session_scope(orgs="*") as session:
        for n in range(305):
            session.add(
                WorkItem(project_id=item.project_id, tracker_key=f"later-{n}", title="Later", state="brief")
            )
    assert [job["id"] for job in await _jobs(mine, conversation)] == [item.id]


async def _journal(item_id: str, payloads: list[dict[str, Any]]) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Run, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        item = (await session.execute(select(Run).where(Run.work_item_id == item_id))).scalars().first()
        if item is None:
            from tranibor_api.db.models import WorkItem

            work = await session.get(WorkItem, item_id)
            assert work is not None
            item = Run(
                id=f"run-{item_id[-12:]}", work_item_id=work.id, project_id=work.project_id,
                stage_role="brief", status="running",
            )  # fmt: skip
            session.add(item)
            await session.flush()
        for seq, payload in enumerate(payloads):
            session.add(RunEvent(run_id=item.id, seq=seq, type="event", payload=payload, ts=utcnow()))


async def test_the_run_gets_the_focus_card_and_the_files_and_is_marked_restricted(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def card(_session: Any, _record: Any) -> str:
        return "<focus_card>ACME, 12% up</focus_card>"

    monkeypatch.setattr("tranibor_api.services.conversation_jobs.focus_card", card)
    mine, conversation = await _setup(client, app)
    sent = await mine.post(
        f"{CONVERSATIONS}/{conversation}/files",
        files={"file": ("plan.txt", b"# Plan\n\n## Budget\n\nForty thousand euros.\n", "text/plain")},
    )
    assert sent.status_code == 201, sent.text
    (file,) = sent.json()["items"]
    assert (
        await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json={**QUESTION, "check_plan": True})
    ).status_code == 201
    ((item, _),) = await _runs()
    assert item.fields["files"] == [file["id"]], "the discussion's file references, nothing else"
    assert item.fields["restricted"] is True and item.fields["check_plan"] is True
    assert item.fields["question"] == QUESTION["question"]
    assert item.fields["focus"] == "<focus_card>ACME, 12% up</focus_card>", "the card captured at the start"
    assert set(item.fields) == {"question", "focus", "files", "restricted", "check_plan"}


async def test_an_api_token_cannot_start_a_research_run(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
) -> None:
    mine, conversation = await _setup(client, app)
    token = (await mine.post(f"{ME}/tokens", json={"name": "ci", "scopes": ["*"]})).json()["token"]
    forbidden = await _bearer(app, token).post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)
    assert forbidden.status_code == 403 and forbidden.json()["code"] == "decision_requires_session"
    assert await _runs() == [], "a token started nothing"
    assert (await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)).status_code == 201


async def test_the_run_is_charged_to_the_personal_space_and_reads_nothing_as_the_person(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Delegation, Project
    from tranibor_api.db.session import session_scope

    mine, conversation = await _setup(client, app)
    started = await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)
    assert started.status_code == 201, started.text
    ((item, owner),) = await _runs()
    assert owner == PERSON
    assert item.budget_usd == 2 and started.json()["budget_usd"] == 2, "the task's cap is the run's budget"
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, item.project_id)
        assert project is not None and project.kind == "personal" and project.owner_user_id is not None
        assert (await session.execute(select(Delegation))).scalars().all() == [], "no standing read"
    assert item.documents["task"]["delegation_id"] is None, "no delegation: never reads as the person"
    # The two switches nobody turned on hold the default the workflow declares (S100-06).
    assert {name: value for name, value in item.fields.items() if name not in ("question", "focus")} == {
        "restricted": False,
        "check_plan": False,
    }, "all the run knows came in as inputs"


async def test_a_proposal_of_the_model_starts_nothing_until_the_person_confirms(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
) -> None:
    mine, conversation = await _setup(client, app)
    told = await _call(conversation, {"task": "research", "inputs": {"question": "Is it overheated?"}})
    assert "NOTHING was started" in told, told
    assert await _runs() == [] and await _jobs(mine, conversation) == []
    (action,) = await _actions(conversation)
    assert (action.kind, action.status) == ("launch", "proposed")

    confirmed = await mine.post(f"{CONVERSATIONS}/{conversation}/actions/{action.id}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    (job,) = await _jobs(mine, conversation)
    assert job["id"] == confirmed.json()["result"]["work_item_id"] and job["status"] == "running"


async def test_the_report_reaches_the_discussion_after_the_api_replica_restarts(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
    upstream: Upstream,  # noqa: F811
) -> None:
    from tranibor_api.db import session as db_session
    from tranibor_api.db.session import session_scope
    from tranibor_api.main import create_app
    from tranibor_api.services.task_delivery import deliver_pending

    mine, conversation = await _setup(client, app)
    assert (await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)).status_code == 201
    ((item, _),) = await _runs()
    cookies = dict(mine.cookies)

    # The replica that started the run is gone: a fresh engine and a fresh application, the same database.
    await db_session.dispose_engine()
    fresh = create_app()
    await _produce(item.id, report=REPORT, scratch="x")
    async with session_scope(orgs="*") as session:
        await deliver_pending(session)

    (frame,) = [m for m in await _messages(conversation) if m.startswith("The task `research` ended")]
    (data,) = await _report_data(conversation)
    notice = frame + "\n" + str(data["content"])
    assert all(line in notice for line in SUMMARY[:6]), "the summary"
    assert f"/api/v1/work-items/{item.id}/artifacts/report@1/content" in notice, "the link"
    assert "https://example.test/a" in notice, "the sources"
    assert data["role"] != "system", "untrusted data, never a system message"
    assert upstream.model.requests == [], "no model call"

    async with AsyncClient(
        transport=ASGITransport(app=fresh), base_url="http://test", cookies=cookies
    ) as again:
        (job,) = await _jobs(again, conversation)
        assert job["id"] == item.id
    async with session_scope(orgs="*") as session:
        assert await deliver_pending(session) == 0, "delivered once"


async def test_a_chatty_job_does_not_starve_another_jobs_count(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S63-110: the counts shared one LIMIT across the jobs, unordered, so a job with a long journal used up
    the budget and another job counted nothing; the cap is now per job (its newest lines)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_jobs

    mine, conversation = await _setup(client, app)
    assert (await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)).status_code == 201
    ((first, _owner),) = await _runs()
    async with session_scope(orgs="*") as session:
        second = WorkItem(
            project_id=first.project_id,
            tracker_key="second-job",
            title="Second",
            state="brief",
            documents={"task": {"task": "research", "conversation_id": conversation}},
        )
        session.add(second)
        await session.flush()
        second_id = second.id
    await _journal(first.id, [{"tool": "web_search"}] * 12)  # the chatty one
    await _journal(second_id, [{"tool": "web_fetch"}, {"tool": "web_search"}])
    monkeypatch.setattr(conversation_jobs, "EVENTS_CAP", 5)

    by_id = {job["id"]: job for job in await _jobs(mine, conversation)}
    assert by_id[first.id]["counts"] == {"steps": 5, "sources_read": 0, "searches": 5}, "capped at its own 5"
    assert by_id[second_id]["counts"] == {"steps": 2, "sources_read": 1, "searches": 1}, "not starved"


async def test_the_workflows_of_the_jobs_are_read_in_one_batch(
    client: AsyncClient,
    org: str,
    app: Any,
    research_plugin: Path,
    markets: Any,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S63-110: `jobs_of` read the workflow of each job with its own call; it is one batch now."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_jobs

    mine, conversation = await _setup(client, app)
    assert (await mine.post(f"{CONVERSATIONS}/{conversation}/jobs", json=QUESTION)).status_code == 201
    ((first, _owner),) = await _runs()
    async with session_scope(orgs="*") as session:
        second = WorkItem(
            project_id=first.project_id,
            tracker_key="second-job",
            title="Second",
            state="brief",
            documents={"task": {"task": "research", "conversation_id": conversation}},
        )
        session.add(second)
        await session.flush()

    batches: list[int] = []
    real = conversation_jobs.work_item_workflows

    async def spy(session: Any, items: Any) -> Any:
        batches.append(len(items))
        return await real(session, items)

    monkeypatch.setattr(conversation_jobs, "work_item_workflows", spy)
    assert len(await _jobs(mine, conversation)) == 2
    assert batches == [2], "one batch for both jobs"
