# SPDX-License-Identifier: Apache-2.0
"""The orchestrator suite's fixtures (the test kit, ADR 0181 round D): an ephemeral database, a demo
project, a Temporal test server and its workers. `apps/orchestrator/tests/conftest.py` and a plugin's
orchestrator tests re-export them (`from tranibor_testkit.orchestrator import *`)."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from . import postgres as pg_kit
from . import sqlite as sqlite_kit

os.environ.setdefault("TRANIBOR_ENV", "test")
os.environ.setdefault("TRANIBOR_FAKES", "1")


def recording_history() -> str | None:
    """The value of the history-recording switch (`TRANIBOR_RECORD_HISTORY`), or None when off."""
    return os.environ.get("TRANIBOR_RECORD_HISTORY") or None


@dataclass
class Fixture:
    """A test's scene: a project, a work item, the shared fakes."""

    project_id: str
    project_slug: str
    work_item_id: str
    tracker_key: str
    adapters: Any


async def project_notices(project_id: str | None) -> list[Any]:
    """The notices queued for a project (ADR 0294 §8), oldest first; `None`: the organisation's own."""
    from sqlalchemy import select
    from tranibor_api.db.models import PlaceNotice
    from tranibor_api.db.session import session_scope

    whose = PlaceNotice.project_id == project_id if project_id else PlaceNotice.project_id.is_(None)
    query = select(PlaceNotice).where(whose).order_by(PlaceNotice.created_at, PlaceNotice.next_attempt_at)
    async with session_scope(orgs="*") as session:
        return list((await session.execute(query)).scalars())


async def with_a_notifier(project_id: str) -> None:
    """Give the scene's project a `notify` connector: without one, its notices are kept and reach nobody."""
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Connector(project_id=project_id, kind="notify", type="fake", config={}))


async def with_an_organisation_destination() -> None:
    """Give the organisation a destination that takes its own events."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        for organisation in (await session.execute(select(Organization))).scalars():
            organisation.settings = {
                **(organisation.settings or {}),
                "notices": {
                    "destinations": [{"name": "ops", "connector": "relay", "target": {}}],
                    "rules": [{"events": ["*"], "to": ["ops"]}],
                },
            }


#: `TRANIBOR_TEST_ORCH_ON_POSTGRES=1` (with `TRANIBOR_TEST_DATABASE_URL`) runs the orchestrator
#: suite's `setup` on a real PostgreSQL (S27-11: the reservation lock is an advisory lock there, which
#: SQLite cannot exercise). The schema is migrated by Alembic and the suite connects as a non-superuser
#: role, so RLS applies (S47-27).
ON_POSTGRES = os.environ.get("TRANIBOR_TEST_ORCH_ON_POSTGRES") == "1"
PG_URL = os.environ.get("TRANIBOR_TEST_DATABASE_URL", "")


@pytest.fixture
async def setup(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Fixture]:
    if ON_POSTGRES:
        os.environ["TRANIBOR_DATABASE_URL"] = pg_kit.app_url(PG_URL)
    else:
        os.environ["TRANIBOR_DATABASE_URL"] = f"sqlite+aiosqlite:///{tmp_path}/orch.db"
    from tranibor_adapters import AdapterSet
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.db.models import Organization, Project, WorkItem
    from tranibor_api.services import ensure_defaults
    from tranibor_orchestrator.activities.base import set_adapters_override
    from tranibor_orchestrator.config import reset_settings_cache as reset_orchestrator_cache
    from tranibor_orchestrator.train_client import clear_fake_signals

    reset_settings_cache()
    reset_orchestrator_cache()
    await db_session.dispose_engine()
    if ON_POSTGRES:
        await pg_kit.reset(PG_URL)
        # In the TESTS, an unscoped `session_scope()` is a shortcut for "as the platform" (setting a
        # scene). Product code never calls it unscoped, as `test_postgres_mode_runs_under_rls.py`
        # proves: translating it here hides no product defect. An explicit scope is forwarded untouched.
        original = db_session.session_scope

        def as_platform(org_slug: str | None = None, *, orgs: Any = None) -> Any:
            if org_slug is None and orgs is None:
                return original(orgs="*")
            return original(org_slug, orgs=orgs)

        monkeypatch.setattr(db_session, "session_scope", as_platform)
    else:
        await sqlite_kit.copy_schema_to(tmp_path / "orch.db")
    clear_fake_signals()

    adapters = AdapterSet.fakes()
    set_adapters_override(adapters)

    async with db_session.session_scope() as session:
        org = Organization(slug="northwind", name="Northwind")
        session.add(org)
        await session.flush()
        project = Project(
            org_id=org.id,
            slug="billing-api",
            name="Billing API",
            status="active",
            config={
                "slug": "billing-api",
                "org": "northwind",
                "delivery": {
                    "repo": {
                        "url": "https://github.com/northwind/billing-api.git",
                        "default_branch": "main",
                        "language": "python",
                        "test_command": "make test",
                    },
                    "gitops": {
                        "repo_url": "https://github.com/northwind/gitops.git",
                        "apps": ["billing-api"],
                    },
                },
                "notify": {"slack_channel": "#billing"},
            },
        )
        session.add(project)
        await session.flush()
        await ensure_defaults(session, project)
        item = WorkItem(
            project_id=project.id,
            tracker_key="northwind/billing-api#123",
            title="Les avoirs ne sont pas déduits du total",  # lang: fr-ok (asserted verbatim)
            body_snapshot="Quand une commande a un avoir, le total affiché ignore la remise.",  # lang: fr-ok
            state="inbox",
            size="M",
            risk="low",
            allowed_paths=["src/orders/**", "tests/orders/**"],
        )
        session.add(item)
        await session.flush()
        fixture = Fixture(
            project_id=project.id,
            project_slug=project.slug,
            work_item_id=item.id,
            tracker_key=item.tracker_key,
            adapters=adapters,
        )

    # the fake tracker knows the same work item, so the state mirror works
    adapters.tracker.items[fixture.tracker_key] = _fake_item(fixture.tracker_key, item.title)  # type: ignore[attr-defined]
    # The work branch's diff, where a source control is installed (the `software-delivery` plugin's `scm`
    # slot, ADR 0181 round D): the core alone has none.
    if "scm" in adapters.extra:
        adapters.scm.set_diff(
            "northwind/billing-api",
            "main",
            "tranibor/123",
            [("src/orders/total.py", 20, 4), ("tests/orders/test_total.py", 30, 0)],
        )

    yield fixture

    set_adapters_override(None)
    await db_session.dispose_engine()
    reset_settings_cache()


def _fake_item(key: str, title: str) -> Any:
    from tranibor_core.domain import WorkItemData

    return WorkItemData(key=key, title=title, state="Todo")


@pytest.fixture
async def temporal_env() -> AsyncIterator[Any]:
    """A test Temporal server with time skipping (timers are instant)."""
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    env = await start_time_skipping_server()
    try:
        yield env
    finally:
        await env.shutdown()


#: The window the orchestrator suite's workers give a workflow activation before Temporal calls it
#: deadlocked (TMPRL1101). The SDK's 2 s failed four tests on runners shared by 14 CI runs, each time on
#: a history replayed for a query or a resumed run, never on a loop (issue #2307). A real deadlock
#: still fails, 10 s later; the replay suite (`tests/replay`) keeps the SDK's 2 s.
SUITE_DEADLOCK_SECONDS = 10.0


@pytest.fixture(autouse=True)
def replays_get_the_suite_s_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """A `Replayer` of these suites gets `SUITE_DEADLOCK_SECONDS` too (issue #3980).

    It builds a workflow worker of its own, which `worker_factory` never sees: a test whose run had passed
    failed at the replay of its history, on a busy runner. For the time of a test only: `tests/replay` may
    run in the same process and keeps the SDK's window."""
    from temporalio.worker import _replayer
    from tranibor_orchestrator.testing import set_deadlock_seconds

    build = _replayer._WorkflowWorker

    def with_the_window(**options: Any) -> Any:
        worker = build(**options)
        set_deadlock_seconds(SimpleNamespace(_workflow_worker=worker), SUITE_DEADLOCK_SECONDS)
        return worker

    monkeypatch.setattr(_replayer, "_WorkflowWorker", with_the_window)


@pytest.fixture
def worker_factory(temporal_env: Any) -> Any:
    """The test's workers, **one per queue**, as the chart deploys one per queue.

    A single worker carrying every activity proves nothing about the split: it answers whatever
    queue is asked. The workflows schedule each activity on its declared queue
    (`workflows.scheduling`), and that is exactly what must be exercised. On 2026-09-27, on the
    dev tenant, `start_run` ran on `orchestrator` while the network policy opened the Kubernetes API
    to `executor` only: the Job was never created.

    Their workflow activations get `SUITE_DEADLOCK_SECONDS` before Temporal calls them deadlocked, not
    the SDK's 2 s (issue #2307).
    """
    from tranibor_orchestrator.extension_parts import all_activities, all_workflows
    from tranibor_orchestrator.testing import workers_by_queue

    def factory(task_queue: str = "test", **kwargs: Any) -> Any:
        kwargs.setdefault("deadlock_seconds", SUITE_DEADLOCK_SECONDS)
        return workers_by_queue(
            temporal_env.client,
            activities=all_activities(),
            workflows=all_workflows(),
            workflow_queue=task_queue,
            **kwargs,
        )

    return factory


def stage_result(summary: str = "done", **kwargs: Any) -> Any:
    """A credible stage result: complete evidence, scope respected."""
    from tranibor_contracts import Evidence, StageResult, StageStatus

    payload: dict[str, Any] = {
        "status": StageStatus.DONE,
        "summary": summary,
        "evidence": Evidence(
            facts={
                "tests_passed": True,
                "tests_run": 412,
                "tests_failed": 0,
                "coverage_delta": 1.2,
                "lint": "ok",
                "typecheck": "ok",
                "security_scan": "ok",
            }
        ),
    }
    payload.update(kwargs)
    return StageResult(**payload)


def refine_result(summary: str = "spec written", **kwargs: Any) -> Any:
    """A `t-refine` result with the outputs the core templates declare: without them the step
    fails (S31-02)."""
    outputs = {
        "spec_markdown": f"## Spec\n\n{summary}",
        "size": "M",
        "risk": "low",
        **kwargs.pop("outputs", {}),
    }
    return stage_result(summary, outputs=outputs, **kwargs)


__all__ = [
    "ON_POSTGRES",
    "PG_URL",
    "SUITE_DEADLOCK_SECONDS",
    "Fixture",
    "recording_history",
    "refine_result",
    "replays_get_the_suite_s_window",
    "setup",
    "stage_result",
    "temporal_env",
    "worker_factory",
]
