"""Setting for the e2e scenarios: full in-memory platform, test Temporal server.

These scenarios run **without a cluster**: they exercise the API, the orchestrator, the gates,
the train and the findings, with simulated connectors. The variants on kind (real
provisioning, Tekton, Argo) are marked `integration` and run nightly.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

#: The end-to-end bench environment. It is NO LONGER set at import (#259): a session that
#: collected `tests/e2e` with another directory had these variables imposed on it — an API test
#: that assumed an empty webhook secret got 401. Only the `environnement_e2e` fixture sets them,
#: for the duration of this package's tests, and gives the environment back as it found it.
ENVIRONNEMENT_E2E: dict[str, str] = {
    "TRANIBOR_FAKES": "1",
    "TRANIBOR_ENV": "test",
    # The development login is OFF by default since 2026-09-24: a test that uses it
    # must say so, and name who is admin.
    "TRANIBOR_DEV_LOGIN_ENABLED": "true",
    "TRANIBOR_DEV_ADMIN_EMAILS": "admin@northwind.dev",
    # Webhooks refuse an empty secret since P0-3: the end-to-end bench sets one.
    "TRANIBOR_GENERIC_WEBHOOK_SECRET": "e2e-webhook-secret",
}


@contextlib.contextmanager
def environnement_pose(variables: dict[str, str]) -> Iterator[None]:
    """Set `variables` where the environment says nothing (a value already set wins, like
    `setdefault`), then give each variable back as it was — absent becomes absent again.

    The API settings are cached: the cache is cleared on entry and on exit, so that neither this
    package nor the next reads settings computed under the other environment.
    """
    from tranibor_api.config import reset_settings_cache

    avant = {name: os.environ.get(name) for name in variables}
    for name, value in variables.items():
        os.environ.setdefault(name, value)
    reset_settings_cache()
    try:
        yield
    finally:
        for name, value in avant.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        reset_settings_cache()


@pytest.fixture(scope="package", autouse=True)
def environnement_e2e() -> Iterator[None]:
    """The bench environment, for the duration of the `tests/e2e` tests and no longer.

    `package` scope rather than `session`: a session fixture is only torn down at the end of the
    session, hence AFTER the tests of another directory collected in the same session; this one
    is torn down at the package's last test.
    """
    with environnement_pose(ENVIRONNEMENT_E2E):
        yield


@pytest.fixture(autouse=True)
def isolated_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No e2e scenario reads or writes the developer's git (#891): the workspaces the runner
    creates live under `tmp_path`, with their own `HOME` and no system or global git config, and
    no inherited variable points git at the checkout the tests were started from."""
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_NAMESPACE",
        "GIT_PREFIX",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "home" / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


class BridgedTemporal:
    """The API's Temporal gateway wired to the test server.

    The e2e scenarios must exercise the **real** path: the API queries and signals the
    workflows actually running. Calls to an absent workflow are tolerated (the scenario did
    not start it), but never silently invented.
    """

    def __init__(self, client: Any) -> None:
        self.client = client
        self.missing: list[tuple[str, str]] = []

    async def start_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("WorkflowInterpreter", workflow_id, payload)

    async def start_provisioning(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("ProjectProvisioning", workflow_id, payload)

    async def start_action(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """An approved action REALLY starts (ADR 0035): it is the API that starts it when a
        person decides, not the scenario — on the bench workers' queue."""
        import contextlib

        from temporalio.exceptions import WorkflowAlreadyStartedError

        with contextlib.suppress(WorkflowAlreadyStartedError):
            await self.client.start_workflow("ActionWorkflow", payload, id=workflow_id, task_queue="e2e")
        return workflow_id

    async def restart_action(self, workflow_id: str, payload: dict[str, Any]) -> str:
        """An action a person settled starts again on the bench workers' queue, as it first did."""
        return await self.start_action(workflow_id, payload)

    # Every other start of the API's gateway (`tranibor_api.temporal.TemporalGateway`) records
    # its intent: a scenario that needs the workflow starts it on its own queue. A start the bench
    # lacked failed in `after_commit` with an AttributeError (#2503);
    # `tests/architecture/test_e2e_bench_gateway_is_complete.py` keeps the list whole.
    async def owner(self, workflow_id: str) -> Any:
        from temporalio.service import RPCError, RPCStatusCode
        from tranibor_api.temporal import WorkflowOwner

        try:
            description = await self.client.get_workflow_handle(workflow_id).describe()
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                return None
            raise
        memo = await description.memo()
        return WorkflowOwner(memo.get("organisation"), description.status.name == "RUNNING")

    async def signal_or_start(
        self,
        workflow: str,
        workflow_id: str,
        name: str,
        payload: dict[str, Any],
        start_payload: dict[str, Any],
    ) -> None:
        await self.signal(workflow_id, name, payload)

    async def restart_interpreter(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("WorkflowInterpreter", workflow_id, payload)

    async def start_trial(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("AgentTrial", workflow_id, payload)

    async def start_knowledge_sync(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("KnowledgeSync", workflow_id, payload)

    async def start_knowledge_audit(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("KnowledgeAudit", workflow_id, payload)

    async def start_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("TrackerReconciliation", workflow_id, payload)

    async def start_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("MemoryIngestion", workflow_id, payload)

    async def ensure_reconciliation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("TrackerReconciliation", workflow_id, payload)

    async def ensure_memory_ingestion(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("MemoryIngestion", workflow_id, payload)

    async def start_hosted_build(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("HostedImageBuild", workflow_id, payload)

    async def start_session_pod(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("AgentSessionPod", workflow_id, payload)

    async def start_knowledge_distill(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("KnowledgeDistill", workflow_id, payload)

    async def start_render_check(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("RenderCheck", workflow_id, payload)

    async def start_run_cancellation(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("RunCancellation", workflow_id, payload)

    async def start_account_check(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("AccountCheck", workflow_id, payload)

    async def start_lent_turn(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("LentTurn", workflow_id, payload)

    async def start_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> str:
        return await self._start("AppRollout", workflow_id, payload)

    async def signal_app_rollout(self, workflow_id: str, payload: dict[str, Any]) -> None:
        await self.signal(workflow_id, "wake", {})

    async def describe(self, workflow_id: str) -> Any:
        return None

    async def _start(self, workflow: str, workflow_id: str, payload: dict[str, Any]) -> str:
        # The scenarios start their own workflows on their task queue; here we merely
        # note the intent, as a worker not yet started would.
        self.missing.append(("start", workflow_id))
        return workflow_id

    async def signal(self, workflow_id: str, name: str, payload: Any) -> None:
        try:
            await self.client.get_workflow_handle(workflow_id).signal(name, payload)
        except Exception:
            self.missing.append((name, workflow_id))

    async def query(self, workflow_id: str, name: str) -> Any:
        try:
            return await self.client.get_workflow_handle(workflow_id).query(name)
        except Exception:
            return None

    async def cancel(self, workflow_id: str) -> None:
        try:
            await self.client.get_workflow_handle(workflow_id).cancel()
        except Exception:
            self.missing.append(("cancel", workflow_id))


@dataclass
class Platform:
    """Everything a scenario handles: the API, the database, the adapters, Temporal."""

    client: Any
    project_id: str
    project_slug: str
    adapters: Any
    env: Any
    #: The API application the client talks to: what another client of the same platform (an
    #: outpost's daemon, S65-19) reaches through its own ASGI transport.
    app: Any = None

    async def work_item(self, key: str) -> Any:
        from sqlalchemy import select
        from tranibor_api.db.models import WorkItem
        from tranibor_api.db.session import session_scope

        async with session_scope() as session:
            return (
                await session.execute(select(WorkItem).where(WorkItem.tracker_key == key))
            ).scalar_one_or_none()


@pytest.fixture
async def platform(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Platform]:
    # Through `monkeypatch`: a scenario's database does not outlive its test (#259).
    monkeypatch.setenv("TRANIBOR_DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/e2e.db")
    from httpx import ASGITransport, AsyncClient
    from tranibor_adapters import AdapterSet
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.db import session as db_session
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import create_all, session_scope
    from tranibor_api.main import create_app
    from tranibor_api.services import ensure_defaults
    from tranibor_api.temporal import FakeTemporal, set_temporal
    from tranibor_orchestrator.activities.base import set_adapters_override
    from tranibor_orchestrator.train_client import clear_fake_signals
    from tranibor_testkit.temporal_dev import start_time_skipping_server

    reset_settings_cache()
    await db_session.dispose_engine()
    await create_all()
    clear_fake_signals()
    set_temporal(FakeTemporal())

    adapters = AdapterSet.fakes()
    adapters.gateway.auto_usage = True
    adapters.tracker.project_slug = "northwind/billing-api"
    set_adapters_override(adapters)

    async with session_scope() as session:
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
                "notify": {"slack_channel": "#billing"},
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
            },
        )
        session.add(project)
        await session.flush()
        await ensure_defaults(session, project)
        project_id, project_slug = project.id, project.slug

    adapters.cd.set_health("billing-api", "Healthy")
    environment = await start_time_skipping_server()
    set_temporal(BridgedTemporal(environment.client))
    application = create_app()
    transport = ASGITransport(app=application)
    async with AsyncClient(transport=transport, base_url="http://e2e") as http:
        yield Platform(
            client=http,
            project_id=project_id,
            project_slug=project_slug,
            adapters=adapters,
            env=environment,
            app=application,
        )
    await environment.shutdown()
    set_adapters_override(None)
    set_temporal(None)
    await db_session.dispose_engine()
    reset_settings_cache()


@pytest.fixture
def worker(platform: Platform) -> Any:
    from tranibor_orchestrator.extension_parts import all_activities, all_workflows
    from tranibor_orchestrator.testing import workers_by_queue

    def factory(task_queue: str = "e2e") -> Any:
        return workers_by_queue(
            platform.env.client,
            activities=all_activities(),
            workflows=all_workflows(),
            workflow_queue=task_queue,
        )

    return factory


async def login(client: Any, email: str = "admin@northwind.dev") -> None:
    start = await client.get("/api/v1/auth/login", params={"as": email})
    await client.get(start.headers["location"])
