"""A personal installation seeds its starter into its owner's personal space (S89-31, ADR 0242 §8).

A fresh personal installation is usable at once: at start-up, once the bootstrap has made its one person, the
API installs the offline plugin `personal-assistant` (PP-01, in the agents repository) from the image's
`plugins.lock`, the plugins it requires first (`requests`), and gives the owner's personal space the
template `personal-request`: its workflow as the default, the runner's values `sandbox.personal_runner:
{placement: required, credential: [subscription]}` written down in its policy (ADR 0264 §2), and every agent
stage naming the `claude-code` backend itself. The seed is recorded once: a second start writes nothing, and
what the person changes, before the seed or after it, stays changed.

PP-01 is not published yet, so `plugins/offline/plugins.lock` cannot carry its signed archive. These tests
pack a stand-in archive from PP-01's own files, vendored from the agents repository at `29ce774`
(`fixtures/personal-assistant/`; the one line changed there says why), into a TEST offline directory beside
the real `requests` archive and its real lock entry, under a test-only lock: never an entry of the real lock.
`build_offline` changes only what a case names, the `requests` range first (PP-01 asks 1.1.4, the real lock
holds 1.1.2). `test_the_real_lock_seeds_the_starter` is the real lock's case, expected to fail until a release
locks PP-01. What both databases must show runs on SQLite and on a PostgreSQL migrated by Alembic, under the
application role and its row-level security. A refusal after the installation is rolled back on PostgreSQL,
the posture's one database: on SQLite, releasing the outermost savepoint commits the transaction
(`docs/load-testing.md`, #2284), so those SQLite cases are expected to fail. The start-up path
(`main.lifespan`, in the posture) and the cases of concurrency run on PostgreSQL only.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import structlog
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

from .conftest import SUITE_ON_POSTGRES, login, without_postgres

ROOT = Path(__file__).resolve().parents[3]
REAL_OFFLINE = ROOT / "plugins" / "offline"
#: PP-01's files at `29ce774` (tranibor-agents), as the stand-in archive packs them.
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "personal-assistant"
#: A plugin that brings a server: the second administrator's gate sends it to a person (ADR 0093 §4).
HELLO = ROOT / "tests" / "fixtures" / "plugins" / "hello"
OWNER = "owner@personal.test"
ORGANISATION = "personal"
STARTER = "personal-assistant"
TEMPLATE = f"plugin:{STARTER}/personal-request"
#: What PP-01 asks of `requests`.
PP01_REQUIRES = ">=1.1.4,<2.0.0"
#: What the stand-in asks of `requests`: a range the core's lock meets, 1.1.2 today and 1.1.4 once it carries
#: PP-01.
REQUIRES = ">=1.1.0,<2.0.0"
#: A range no locked `requests` meets: PP-01's own against today's lock is such a case.
UNMET = ">=99.0.0"
#: The runner's values, as the seed writes them down.
RUNNER = {"placement": "required", "credential": ["subscription"]}
#: SQLite commits when the outermost savepoint is released: a refusal after the installation keeps it there.
#: With `TRANIBOR_TEST_SUITE_ON_POSTGRES` the `app` fixture is PostgreSQL itself: the refusal is rolled back
#: there, so nothing is expected to fail.
ON_SQLITE_THE_INSTALL_IS_COMMITTED = pytest.mark.xfail(
    not SUITE_ON_POSTGRES,
    strict=True,
    reason="on SQLite, releasing the outermost savepoint commits the transaction (docs/load-testing.md, "
    "#2284): the installation's savepoints are kept. The posture runs on PostgreSQL only.",
)


def _replaced(text: str, old: str, new: str) -> str:
    """`text` with `old`, which it holds once, made `new`: a fixture that drifts from PP-01 fails here."""
    assert text.count(old) == 1, f"the fixture holds {old!r} {text.count(old)} times, not once"
    return text.replace(old, new)


def _edit(path: Path, *changes: tuple[str, str]) -> None:
    content = path.read_text(encoding="utf-8")
    for old, new in changes:
        content = _replaced(content, old, new)
    path.write_text(content, encoding="utf-8")


def build_offline(
    directory: Path,
    *,
    version: str = "0.1.0",
    writer_backend: str | None = "claude-code",
    requires: str = REQUIRES,
    default_workflow: str = "personal-request",
    policy: tuple[tuple[str, str], ...] = (),
    server: bool = False,
    requires_hello: bool = False,
    starter: bool = True,
) -> Path:
    """A test offline directory: the stand-in starter's archive (PP-01's files, changed only as asked), the
    real `requests` archive, and a test-only `plugins.lock` naming them (the `requests` entry copied from the
    real lock). `requires_hello` adds `hello`, a plugin that brings a server, to the starter's requirements;
    `starter=False` leaves the starter out of the directory and its lock."""
    from tranibor_core.plugins import pack

    directory.mkdir()
    real = yaml.safe_load((REAL_OFFLINE / "plugins.lock").read_text(encoding="utf-8"))
    shutil.copy(REAL_OFFLINE / real["plugins"]["requests"]["file"], directory)
    entries: dict[str, Any] = {"requests": real["plugins"]["requests"]}
    if requires_hello:
        hello = pack(HELLO, directory / "hello-1.0.0.tar.gz")
        entries["hello"] = {
            "version": hello.version,
            "digest": hello.digest,
            "source": "a test fixture: a plugin that brings a server",
            "file": "hello-1.0.0.tar.gz",
        }
    if starter:
        source = directory.parent / f"{directory.name}-source"
        shutil.copytree(FIXTURE, source)
        template = source / "templates" / "personal-request"
        wanted = f'{{name: requests, version: "{requires}"}}'
        if requires_hello:
            wanted += ', {name: hello, version: "1.0.0"}'
        _edit(
            source / "plugin.yaml",
            (f'{{name: requests, version: "{PP01_REQUIRES}"}}', wanted),
            ("  version: 0.1.0\n", f"  version: {version}\n"),
        )
        if server:
            (source / "servers").mkdir()
            shutil.copy(HELLO / "servers" / "hello.yaml", source / "servers" / "hello.yaml")
            templates = "  templates: [templates/personal-request]\n"
            _edit(source / "plugin.yaml", (templates, templates + "  servers: [servers/hello.yaml]\n"))
        _edit(
            template / "manifest.yaml",
            ("  default_workflow: personal-request\n", f"  default_workflow: {default_workflow}\n"),
        )
        backend = f" backend: {writer_backend}," if writer_backend else ""
        _edit(
            template / "workflows" / "personal-request.yaml",
            ("agent: brief-writer, backend: claude-code,", f"agent: brief-writer,{backend}"),
        )
        if policy:
            _edit(template / "policy.yaml", *policy)
        packed = pack(source, directory / f"{STARTER}-{version}.tar.gz")
        entries[STARTER] = {
            "version": packed.version,
            "digest": packed.digest,
            "source": "a test fixture of S89-31: PP-01 is not published",
            "file": f"{STARTER}-{version}.tar.gz",
        }
    (directory / "plugins.lock").write_text(
        "# A TEST lock (S89-31): never `plugins/offline/plugins.lock`.\n"
        + yaml.safe_dump({"plugins": entries}, sort_keys=False),
        encoding="utf-8",
    )
    return directory


REQUESTS_ENTRY = yaml.safe_load((REAL_OFFLINE / "plugins.lock").read_text(encoding="utf-8"))["plugins"][
    "requests"
]
REQUESTS_VERSION = str(REQUESTS_ENTRY["version"])


# ───────────────────────── fixtures: the offline directory, the database ─────────────────────────


@pytest.fixture(autouse=True)
def personal_posture(monkeypatch: pytest.MonkeyPatch) -> None:
    """The installation these tests start is a personal one (the posture `_the_owner` records), where the
    organisation's space policy is not derived into the owner's space (ADR 0242, ADR 0348 §6): the space
    policy reads that posture so, without every other setting switching to the personal installation's."""
    from tranibor_api.services import space_policy

    monkeypatch.setattr(space_policy, "personal_posture", lambda environment: True)


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[[Path | None], None]]:
    """Points `TRANIBOR_PLUGINS_OFFLINE` at a directory, or at none."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services.plugin_supply import use_plugin_supply

    use_plugin_supply(None)
    monkeypatch.delenv("TRANIBOR_PLUGINS_CONFIG", raising=False)

    def use(directory: Path | None) -> None:
        if directory is None:
            monkeypatch.delenv("TRANIBOR_PLUGINS_OFFLINE", raising=False)
        else:
            monkeypatch.setenv("TRANIBOR_PLUGINS_OFFLINE", str(directory))
        reset_settings_cache()

    yield use
    monkeypatch.delenv("TRANIBOR_PLUGINS_OFFLINE", raising=False)
    reset_settings_cache()


@pytest.fixture
def starter(tmp_path: Path, offline: Callable[[Path | None], None]) -> Path:
    """The test offline directory, in use."""
    directory = build_offline(tmp_path / "offline")
    offline(directory)
    return directory


@pytest.fixture(params=["sqlite", pytest.param("postgresql", marks=without_postgres)])
def database(request: pytest.FixtureRequest) -> Any:
    """The application on SQLite (`app`), then on PostgreSQL under the application role (`pg_app`)."""
    return request.getfixturevalue("app" if request.param == "sqlite" else "pg_app")


@pytest.fixture(
    params=[
        pytest.param("sqlite", marks=ON_SQLITE_THE_INSTALL_IS_COMMITTED),
        pytest.param("postgresql", marks=without_postgres),
    ]
)
def rolled_back(request: pytest.FixtureRequest) -> Any:
    """`database`, for a refusal that comes after the installation: rolled back on PostgreSQL only."""
    return request.getfixturevalue("app" if request.param == "sqlite" else "pg_app")


def _in(environment: str) -> Any:
    """The deployment's settings in `environment`, its one person the bootstrap's. The API refuses the posture
    on SQLite at start only (`main.lifespan`), which the PostgreSQL test below runs."""
    from tranibor_api.config import get_settings

    return get_settings().model_copy(
        update={"env": environment, "bootstrap_org": ORGANISATION, "bootstrap_admins": OWNER}
    )


async def _the_owner() -> None:
    """The installation as its first start leaves it: the posture recorded, the owner bootstrapped."""
    from tranibor_api.bootstrap import bootstrap_installation
    from tranibor_api.config import get_settings
    from tranibor_api.db.session import session_scope
    from tranibor_api.personal_installation import record_posture

    async with session_scope(orgs="*") as session:
        await record_posture(session, "personal", environment="personal")
    await bootstrap_installation(
        get_settings().model_copy(
            update={
                "bootstrap_org": ORGANISATION,
                "bootstrap_org_name": "Personal",
                "bootstrap_admins": OWNER,
            }
        )
    )


async def _seed(environment: str = "personal") -> Any:
    from tranibor_api.personal_seed import seed_personal_starter

    return await seed_personal_starter(_in(environment))


async def _an_earlier_space(*, default_backend: str | None = None) -> tuple[str, str]:
    """The owner's personal space as a conversation opened it before the lock carried the starter (ADR 0134):
    what a space without a template receives (`ensure_defaults`). Returns its id and its default workflow."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import ensure_defaults
    from tranibor_api.services.spaces import space_of

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == ORGANISATION))
        ).scalar_one()
        owner = (await session.execute(select(User).where(User.email == OWNER))).scalar_one()
        space = await space_of(session, org, owner)
        if default_backend is not None:
            space.config = {**(space.config or {}), "agent": {"default_backend": default_backend}}
        await ensure_defaults(session, space)
        return space.id, str(space.default_workflow)


async def _put_policy(app: Any, space_id: str, change: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    """The owner edits their space's policy through the route a person uses; returns what it answered and the
    document sent."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await login(client, OWNER)
        current = await client.get(f"/api/v1/projects/{space_id}/policy")
        assert current.status_code == 200, current.text
        document = yaml.safe_load(current.json()["yaml"])
        change(document)
        put = await client.put(
            f"/api/v1/projects/{space_id}/policy",
            json={"yaml": yaml.safe_dump(document, sort_keys=False), "activate": True},
        )
        assert put.status_code == 200, put.text
        return {**put.json(), "document": document}


async def _pre_install(*archives: Path) -> None:
    """Plugins the organisation has before the seed, installed through the installer, not as defaults."""
    from tranibor_api.config import get_settings
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import plugin_installer as installer
    from tranibor_core.plugins import opened

    async with session_scope(orgs="*") as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == ORGANISATION))
        ).scalar_one()
        for archive in archives:
            with opened(archive) as plugin:
                await installer.install(session, org_id, plugin, "offline", get_settings(), None)


def _starter_of(state: dict[str, Any]) -> str | None:
    """The template the seed gave the owner's space, if any: the space exists in every posture, since it
    comes with the membership (ADR 0348 §3)."""
    space = state["space"]
    return None if space is None else space.template_ref


async def _state() -> dict[str, Any]:
    """What the seed may have written, read without the module under test."""
    from tranibor_api.db.models import AuditLog, Organization, OrgPlugin, Project, User, WorkflowDef
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import active_policy, policy_model

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == ORGANISATION))
        ).scalar_one()
        owner = (await session.execute(select(User).where(User.email == OWNER))).scalar_one()
        rows = (await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == org.id))).scalars()
        space = (
            await session.execute(
                select(Project).where(
                    Project.org_id == org.id, Project.kind == "personal", Project.owner_user_id == owner.id
                )
            )
        ).scalar_one_or_none()
        state: dict[str, Any] = {
            "org": org,
            "owner": owner,
            "plugins": {row.name: (row.version, row.is_default) for row in rows},
            "record": (org.settings or {}).get("personal_starter"),
            "space": space,
            "audit": list(
                (
                    await session.execute(
                        select(AuditLog.action).where(AuditLog.action.like("personal_seed.%"))
                    )
                ).scalars()
            ),
        }
        if space is not None:
            active = (
                await session.execute(
                    select(WorkflowDef).where(
                        WorkflowDef.project_id == space.id, WorkflowDef.is_active.is_(True)
                    )
                )
            ).scalars()
            state["workflows"] = {row.name: row for row in active}
            policy = await active_policy(session, space.id)
            state["policy_row"] = policy
            state["policy"] = policy_model(policy)
        return state


async def _audited(action: str) -> list[dict[str, Any]]:
    """The audit entries of `action`, in their order: who wrote each, its target, its payload."""
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.ts))
        ).scalars()
        return [
            {"actor": row.actor_kind, "target": row.target_id, "payload": dict(row.payload or {})}
            for row in rows
        ]


async def _counts() -> dict[str, Any]:
    """What a seed writes, and a second one or a refused one must not: the rows of its tables, the
    organisation's settings and the personal spaces' own columns."""
    from tranibor_api.db.models import (
        Agent,
        AuditLog,
        Organization,
        OrgPlugin,
        OrgPluginApproval,
        PolicyDef,
        Project,
        WorkflowDef,
    )
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        counts: dict[str, Any] = {
            model.__tablename__: int(
                (await session.execute(select(func.count()).select_from(model))).scalar_one()
            )
            for model in (OrgPlugin, OrgPluginApproval, Project, WorkflowDef, PolicyDef, Agent, AuditLog)
        }
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == ORGANISATION))
        ).scalar_one_or_none()
        counts["settings"] = dict(organisation.settings or {}) if organisation is not None else None
        spaces = (await session.execute(select(Project).where(Project.kind == "personal"))).scalars()
        counts["spaces"] = [(p.template_ref, p.default_workflow, p.config) for p in spaces]
        return counts


def _seed_events(logs: list[dict[str, Any]]) -> list[str]:
    return [str(entry["event"]) for entry in logs if str(entry.get("event", "")).startswith("personal_seed.")]


def _agent_stage_backends(state: dict[str, Any], workflow: str | None = None) -> dict[str, str | None]:
    """Each agent stage of the space's active workflows (or of `workflow`) and the backend its actor names
    itself. The seed requires `claude-code` there: the actor's own wins over the agent's spec and the
    space's default (`stage_backend._agent_plan`, `activities/stage.py`), so neither moves a pinned stage."""
    from tranibor_api.services.definitions import workflow_model

    return {
        f"{name}/{actor_name}": actor.backend
        for name, row in state["workflows"].items()
        if workflow is None or name == workflow
        for actor_name, actor in workflow_model(row).actors.items()
        if actor.type == "agent"
    }


# ───────────────────────── personal: the starter, in the owner's personal space ─────────────────────────


async def test_the_starter_is_seeded_into_the_owner_s_personal_space(database: Any, starter: Path) -> None:
    await _the_owner()
    outcome = await _seed()
    assert outcome.outcome == "seeded", outcome

    state = await _state()
    # What the starter requires, and the starter, at the lock's versions, each recorded as the platform's.
    assert state["plugins"] == {"requests": (REQUESTS_VERSION, True), STARTER: ("0.1.0", True)}
    space = state["space"]
    assert space is not None, "the owner has their space (created with their membership, ADR 0348 §3)"
    assert (space.kind, space.owner_user_id) == ("personal", state["owner"].id)
    assert space.template_ref == TEMPLATE
    assert space.default_workflow == "personal-request"
    assert set(state["workflows"]) == {"personal-request"}
    # The template's own policy (no host, the CLI's web tools off), with the runner's values written down.
    policy = state["policy"]
    assert policy.metadata.name == "personal-request"
    assert (policy.sandbox.network.allow_domains, policy.sandbox.network.builtin_web_tools) == ([], "deny")
    runner = policy.sandbox.personal_runner
    assert (runner.placement, runner.credential) == ("required", ["subscription"])
    assert yaml.safe_load(state["policy_row"].yaml)["sandbox"]["personal_runner"] == RUNNER, (
        "the stored YAML says it too: what the console shows and a person edits"
    )
    # Every agent stage names the vendor's own CLI itself.
    assert _agent_stage_backends(state) == {
        "personal-request/writer": "claude-code",
        "personal-request/assistant": "claude-code",
    }
    # Recorded once, naming what it seeded; no other project (the space is listed nowhere, ADR 0134).
    assert state["record"]["plugin"] == STARTER and state["record"]["version"] == "0.1.0"
    assert state["record"]["space"] == space.slug
    assert state["audit"] == ["personal_seed.seeded"]
    assert (await _counts())["projects"] == 1
    # Nothing approved on anyone's behalf: neither plugin needed a second administrator.
    assert await _audited("plugin.default.preapproved") == []


async def test_a_second_seed_writes_nothing(database: Any, starter: Path) -> None:
    await _the_owner()
    assert (await _seed()).outcome == "seeded"
    before = await _counts()
    with structlog.testing.capture_logs() as logs:
        again = await _seed()
    assert again.outcome == "already_seeded", again
    assert await _counts() == before
    assert "personal_seed.seeded" not in _seed_events(logs)


async def test_a_policy_the_owner_edited_survives_the_next_start(database: Any, starter: Path) -> None:
    """The person moves their space to `preferred` through the policy route; the next start keeps it."""
    await _the_owner()
    assert (await _seed()).outcome == "seeded"
    state = await _state()

    def preferred(document: dict[str, Any]) -> None:
        document["sandbox"]["personal_runner"]["placement"] = "preferred"

    put = await _put_policy(database, state["space"].id, preferred)
    assert (await _seed()).outcome == "already_seeded"
    after = await _state()
    assert after["policy"].sandbox.personal_runner.placement == "preferred"
    assert after["policy_row"].id == put["id"]


async def test_a_stage_of_the_seeded_workflow_is_placed_on_the_owner_s_runner(
    database: Any, starter: Path
) -> None:
    """The orchestrator's own placement (`activities.placement.place_run`), given the bundle and the work item
    it reads: the space's effective policy, the stage's backend. `required`, and never the platform: without a
    runner the run is refused. The values hold outside the posture's defaults too, since they are written
    down."""
    from temporalio.exceptions import ApplicationError
    from tranibor_api.db.models import Outpost, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import effective_policy
    from tranibor_api.services.personal_runners import runner_slug
    from tranibor_contracts.enums import RunCredential, SubscriptionProvider
    from tranibor_core.placement import NO_PERSONAL_RUNNER
    from tranibor_orchestrator.activities.placement import REFUSED_TYPE, place_run

    await _the_owner()
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    space_id, owner = state["space"].id, state["owner"]
    backend = _agent_stage_backends(state)["personal-request/writer"]

    async def placed(environment: str | None) -> Any:
        async with session_scope(orgs="*") as session:
            space = await session.get(Project, space_id)
            assert space is not None
            space_policy = await effective_policy(session, space_id)
            bundle = SimpleNamespace(project=space, policy=space_policy, slug=space.slug)
            item = SimpleNamespace(
                tracker_key="T-1",
                initiated_by=None,
                documents=None,
                project_id=space_id,
                responsible_user_id=None,
                responsible_state=None,
            )
            return await place_run(
                session,
                bundle,
                item,
                backend=str(backend),
                environment=environment,
                # The run's deny list (S89-24): the starter's policy has no `deny_domains`, and the space has
                # no ceiling or instance list here.
                deny=tuple(space_policy.sandbox.network.deny_domains),
            )

    for environment in ("personal", None):
        with pytest.raises(ApplicationError) as refused:
            await placed(environment)
        assert refused.value.type == REFUSED_TYPE and refused.value.non_retryable
        assert NO_PERSONAL_RUNNER in str(refused.value), "no runner: refused, never the platform"

    async with session_scope(orgs="*") as session:
        runner = Outpost(
            org_id=state["space"].org_id,
            slug=runner_slug(owner.id),
            display_name="my runner",
            capabilities=["runs"],
            owner_user_id=owner.id,
        )
        session.add(runner)
        await session.flush()
        runner_id = runner.id
    for environment in ("personal", None):
        placement = await placed(environment)
        assert placement.policy == "required"
        assert placement.executed_at == f"outpost:{runner_id}"
        assert placement.credential is RunCredential.SUBSCRIPTION
        assert placement.provider is SubscriptionProvider.ANTHROPIC
        assert placement.work_owner_user_id == owner.id, "the work owner is the space's owner"


async def test_a_space_opened_before_the_starter_receives_it(database: Any, starter: Path) -> None:
    """A space a conversation opened before the lock carried the starter keeps its workflows and its policy;
    the starter's workflow becomes its default, and the runner's values, still the schema's defaults there,
    are written down in that same policy as its next version, audited `policy.put` by the platform."""
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    await _the_owner()
    space_id, earlier = await _an_earlier_space()
    assert earlier and earlier != "personal-request"
    before = await _state()
    earlier_policy = yaml.safe_load(before["policy_row"].yaml)

    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert set(state["workflows"]) == {earlier, "personal-request"}, "nothing of the space is removed"
    assert state["space"].default_workflow == "personal-request"
    assert state["space"].template_ref == TEMPLATE
    runner = state["policy"].sandbox.personal_runner
    assert (runner.placement, runner.credential) == ("required", ["subscription"])
    expected = copy.deepcopy(earlier_policy)
    expected.setdefault("sandbox", {})["personal_runner"] = {
        **(expected["sandbox"].get("personal_runner") or {}),
        **RUNNER,
    }
    expected["sandbox"]["llm_security_analyzer"] = False  # nobody wrote it: the posture's default (S89-18b)
    assert yaml.safe_load(state["policy_row"].yaml) == expected, "the space's own policy, runner written down"
    assert state["policy"].metadata.name == before["policy"].metadata.name != "personal-request"
    async with session_scope(orgs="*") as session:
        versions = (
            await session.execute(
                select(PolicyDef.version, PolicyDef.is_active)
                .where(PolicyDef.project_id == space_id)
                .order_by(PolicyDef.version)
            )
        ).all()
    assert [tuple(v) for v in versions] == [(1, False), (2, True)], "the former policy is kept as a version"
    written = {"name": expected["metadata"]["name"], "reason": "personal_seed"}
    assert await _audited("policy.put") == [
        {"actor": "system", "target": state["policy_row"].id, "payload": written}
    ]
    assert set(_agent_stage_backends(state, "personal-request").values()) == {"claude-code"}


async def test_a_policy_the_owner_wrote_before_the_seed_is_kept(database: Any, starter: Path) -> None:
    """Finding of the review: the seed replaced it with the starter's. What the person set before the seed
    stands (memory off, a command denied, the LLM security analyser on); only the runner's values, still the
    schema's defaults there, are written down beside it, by the platform and audited so."""
    await _the_owner()
    space_id, _ = await _an_earlier_space()

    def the_owner_s(document: dict[str, Any]) -> None:
        document.setdefault("memory", {})["enabled"] = False
        sandbox = document.setdefault("sandbox", {})
        sandbox["deny_commands"] = [*sandbox.get("deny_commands", []), "rm -rf"]
        sandbox["llm_security_analyzer"] = True

    put = await _put_policy(database, space_id, the_owner_s)
    assert (await _seed()).outcome == "seeded"

    state = await _state()
    policy = state["policy"]
    assert policy.memory.enabled is False
    assert "rm -rf" in policy.sandbox.deny_commands
    assert policy.sandbox.llm_security_analyzer is True
    assert (policy.sandbox.personal_runner.placement, policy.sandbox.personal_runner.credential) == (
        "required",
        ["subscription"],
    )
    expected = copy.deepcopy(put["document"])
    expected["sandbox"]["personal_runner"] = {**(expected["sandbox"].get("personal_runner") or {}), **RUNNER}
    assert yaml.safe_load(state["policy_row"].yaml) == expected
    assert state["policy_row"].version == put["version"] + 1
    by_the_platform = [e for e in await _audited("policy.put") if e["actor"] == "system"]
    written = {"name": put["name"], "reason": "personal_seed"}
    assert by_the_platform == [{"actor": "system", "target": state["policy_row"].id, "payload": written}]


@pytest.mark.parametrize("runner", ["none written", "the schema's defaults written"])
async def test_the_owner_s_text_is_kept_around_the_runner_s_two_values(
    database: Any, starter: Path, runner: str
) -> None:
    """Finding of the integration's check: the seed rendered the owner's policy again from its data, so the
    version they read and edit afterwards had lost every comment and its layout. Its next version is the
    text the owner wrote, its comments and its order kept, with only `placement` and `credential` set under
    `sandbox.personal_runner`: inserted when the owner wrote none, replaced in place (a trailing comment kept)
    when they wrote the schema's defaults, a block sequence included."""
    await _the_owner()
    space_id, _ = await _an_earlier_space()
    async with AsyncClient(transport=ASGITransport(app=database), base_url="http://test") as client:
        await login(client, OWNER)
        current = await client.get(f"/api/v1/projects/{space_id}/policy")
        assert current.status_code == 200, current.text
        document = yaml.safe_load(current.json()["yaml"])
        # The owner's own order: the top-level keys and the sandbox's, each reversed.
        document = {key: document[key] for key in reversed(list(document))}
        document["sandbox"] = {key: document["sandbox"][key] for key in reversed(list(document["sandbox"]))}
        document["sandbox"].pop("personal_runner", None)
        if runner == "the schema's defaults written":
            document["sandbox"]["personal_runner"] = {"placement": "never", "credential": ["gateway"]}
        text = "# My policy, as I wrote it.\n" + "".join(
            f"\n# {key}: mine\n" + yaml.safe_dump({key: value}, sort_keys=False)
            for key, value in document.items()
        )
        text = text.replace("placement: never", "placement: never  # until my runner is set up")
        put = await client.put(f"/api/v1/projects/{space_id}/policy", json={"yaml": text, "activate": True})
        assert put.status_code == 200, put.text
    assert (await _seed()).outcome == "seeded"

    written = (await _state())["policy_row"]
    assert written.version == put.json()["version"] + 1
    expected = copy.deepcopy(document)
    expected["sandbox"]["personal_runner"] = {**(expected["sandbox"].get("personal_runner") or {}), **RUNNER}
    expected["sandbox"]["llm_security_analyzer"] = False  # the posture's default, none written (S89-18b)
    read_back = yaml.safe_load(written.yaml)
    assert read_back == expected
    assert list(read_back) == list(document), "the owner's order is kept"
    added_keys = ("personal_runner", "llm_security_analyzer")
    assert [key for key in read_back["sandbox"] if key not in added_keys] == [
        key for key in document["sandbox"] if key not in added_keys
    ], "and the sandbox's"
    sent, kept = text.splitlines(), written.yaml.splitlines()
    comments = [line for line in sent if line.lstrip().startswith("#")]
    assert comments and [line for line in kept if line.lstrip().startswith("#")] == comments
    dropped = [line.strip() for line in sent if line not in kept]
    assert all(line.startswith(("placement:", "credential:", "- gateway")) for line in dropped), dropped
    added = [line.strip() for line in kept if line not in sent]
    assert all(
        line.startswith(("personal_runner:", "placement:", "credential:", "llm_security_analyzer:"))
        for line in added
    ), added
    if runner == "the schema's defaults written":
        replaced = [line.strip() for line in written.yaml.splitlines() if "until my runner" in line]
        assert replaced == ["placement: required  # until my runner is set up"], "its comment is kept"


async def test_a_runner_the_owner_chose_before_the_seed_is_kept(database: Any, starter: Path) -> None:
    """A policy whose `sandbox.personal_runner` is no longer the schema's defaults is a person's choice: the
    seed writes no version of it at all."""
    await _the_owner()
    space_id, _ = await _an_earlier_space()

    def preferred(document: dict[str, Any]) -> None:
        document.setdefault("sandbox", {})["personal_runner"] = {"placement": "preferred"}

    put = await _put_policy(database, space_id, preferred)
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert state["policy_row"].id == put["id"]
    assert state["policy"].sandbox.personal_runner.placement == "preferred"
    assert [e for e in await _audited("policy.put") if e["actor"] == "system"] == []


async def test_a_template_policy_sets_only_the_runner_s_two_values(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """The seed writes `sandbox.personal_runner` as exactly `{placement, credential}`: a template's other keys
    there, such as `native: accepted` (ADR 0222's opt-out, the organisation's, never the deployment's, ADR
    0262 §10), are not written by the platform."""
    await _the_owner()
    analyser = "  llm_security_analyzer: false\n"
    native = (analyser, analyser + "  personal_runner:\n    native: accepted\n    prefer_wait_minutes: 30\n")
    offline(build_offline(tmp_path / "offline", policy=(native,)))
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert yaml.safe_load(state["policy_row"].yaml)["sandbox"]["personal_runner"] == RUNNER
    assert state["policy"].sandbox.personal_runner.native == "refused"


# ───────────────────── the posture's policy lets a subscription run be placed (S89-18b) ─────────────────────

ANALYSER_OFF = "  llm_security_analyzer: false\n"


async def _placing_of(policy: Any) -> Any:
    """Where a subscription run of this policy is placed for its work owner whose runner is online: the
    decision itself (`tranibor_core.placement.decide`), read from the stored policy as the orchestrator
    does."""
    from tranibor_core.placement import RunFacts, RunnerSeen, decide, effective_runner_policy

    return decide(
        policy=effective_runner_policy(policy.sandbox.personal_runner, "personal"),
        work_owner="u1",
        owner_name="Ada",
        runner=RunnerSeen(outpost_id="o1", status="active", online=True),
        facts=RunFacts(
            backend="claude-code",
            runtime=str(policy.sandbox.runtime),
            llm_guard=bool(policy.sandbox.llm_security_analyzer),
        ),
    )


async def test_a_first_start_seeds_a_policy_whose_subscription_run_is_placed_on_the_runner(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """Since S91-07 `sandbox.llm_security_analyzer` defaults to true and a subscription run, whose model calls
    never cross the gateway that masks, is refused for it: the personal posture refused every run. A template
    that says nothing of it gets it off from the seed, written where the person reads it, and the run is
    placed on the owner's runner."""
    await _the_owner()
    offline(build_offline(tmp_path / "offline", policy=((ANALYSER_OFF, ""),)))
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert yaml.safe_load(state["policy_row"].yaml)["sandbox"]["llm_security_analyzer"] is False
    assert state["policy"].sandbox.llm_security_analyzer is False
    assert state["policy_row"].json_doc["sandbox"]["llm_security_analyzer"] is False
    placed = await _placing_of(state["policy"])
    assert placed.executed_at == "outpost:o1" and placed.subscription


async def test_a_template_that_turns_the_analyser_on_keeps_it_and_refuses_the_run_with_the_way_out(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """What a policy writes stands: a template (or an owner) that says `true` keeps masking, a subscription
    run
    is refused for it, and the refusal names the setting and how to turn it off."""
    from tranibor_core.placement import PlacementRefused

    await _the_owner()
    offline(build_offline(tmp_path / "offline", policy=((ANALYSER_OFF, "  llm_security_analyzer: true\n"),)))
    assert (await _seed()).outcome == "seeded"
    policy = (await _state())["policy"]
    assert policy.sandbox.llm_security_analyzer is True
    with pytest.raises(PlacementRefused) as refused:
        await _placing_of(policy)
    assert refused.value.code == "not_for_a_runner"
    assert "`sandbox.llm_security_analyzer: false`" in str(refused.value), str(refused.value)


async def test_an_earlier_space_that_never_wrote_the_analyser_gets_it_off_with_its_runner(
    database: Any, starter: Path
) -> None:
    """A space a conversation opened before the seed holds the schema's defaults, the analyser's included,
    and its stored document is a full dump: only its text tells whether a person wrote the key. Not written:
    its next version, the one that sets the runner, sets it off. (Written, `true`: kept, see
    `test_a_policy_the_owner_wrote_before_the_seed_is_kept`.)"""
    await _the_owner()
    await _an_earlier_space()
    before = (await _state())["policy"]
    assert before.sandbox.llm_security_analyzer is True
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert state["policy"].sandbox.llm_security_analyzer is False
    assert (await _placing_of(state["policy"])).subscription


async def _refused_with_the_way_out(policy: Any) -> None:
    from tranibor_core.placement import PlacementRefused

    with pytest.raises(PlacementRefused) as refused:
        await _placing_of(policy)
    assert refused.value.code == "not_for_a_runner"
    assert "`sandbox.llm_security_analyzer: false`" in str(refused.value), str(refused.value)


def _the_analyser_is_unwritten(state: dict[str, Any], secrets: str) -> None:
    stored = yaml.safe_load(state["policy_row"].yaml)
    assert "llm_security_analyzer" not in (stored.get("sandbox") or {}), stored["sandbox"]
    assert stored["content"]["secrets"] == secrets, "the two names of one setting do not differ (ADR 0257 §7)"
    assert state["policy"].sandbox.llm_security_analyzer is True


SECRETS = [
    "mask",
    pytest.param(
        "off",
        marks=pytest.mark.xfail(
            strict=True,
            reason="finding (s89-notes/findings.md): `content.secrets: off` alone cannot be stored, its full "
            "dump "
            "writes `llm_security_analyzer: true` beside it and reloads as two names that differ",
        ),
    ),
]


@pytest.mark.parametrize("secrets", SECRETS)
async def test_a_template_that_writes_content_secrets_keeps_the_analyser_unwritten(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path, secrets: str
) -> None:
    """`content.secrets` is the second name of `sandbox.llm_security_analyzer`: a text that writes it, as the
    template here, is not given the first name beside it (S89-18b). Its subscription run is refused with the
    way out."""
    await _the_owner()
    changes = ((ANALYSER_OFF, ""), ("attempts:\n", f"content:\n  secrets: {secrets}\nattempts:\n"))
    offline(build_offline(tmp_path / "offline", policy=changes))
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    _the_analyser_is_unwritten(state, secrets)
    await _refused_with_the_way_out(state["policy"])


@pytest.mark.parametrize("secrets", SECRETS)
async def test_an_earlier_space_that_writes_content_secrets_keeps_the_analyser_unwritten(
    database: Any, starter: Path, secrets: str
) -> None:
    """The same for a space the owner opened before the seed and whose text writes `content.secrets`."""
    await _the_owner()
    space_id, _ = await _an_earlier_space()
    await _put_policy(database, space_id, lambda document: document.update(content={"secrets": secrets}))
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    _the_analyser_is_unwritten(state, secrets)
    await _refused_with_the_way_out(state["policy"])


async def _a_ceiling(guardrails: dict[str, Any] | None = None, content: dict[str, Any] | None = None) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import CEILING_KEY

    ceiling: dict[str, Any] = {}
    if guardrails:
        ceiling["guardrails"] = guardrails
    if content:
        ceiling["content"] = content
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == ORGANISATION))
        ).scalar_one()
        org.settings = {**(org.settings or {}), CEILING_KEY: {"ceiling": ceiling}}


CEILINGS = [
    pytest.param({"guardrails": {"secret_masking": "required"}}, id="guardrails"),
    pytest.param({"content": {"secrets": "mask"}}, id="content"),
]


@pytest.mark.parametrize("ceiling", CEILINGS)
async def test_a_ceiling_that_requires_masking_keeps_the_seed_from_writing_false(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path, ceiling: dict[str, Any]
) -> None:
    """The policy route refuses `false` where the organisation requires masking and the load forces it back to
    `true`: the seed writes none, the stored policy is one the route would accept, and the run is refused with
    the way out (which the message says the ceiling may refuse)."""
    from tranibor_core.policy_ceiling import PolicyCeiling, widenings

    await _the_owner()
    await _a_ceiling(**ceiling)
    offline(build_offline(tmp_path / "offline", policy=((ANALYSER_OFF, ""),)))
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert "llm_security_analyzer" not in yaml.safe_load(state["policy_row"].yaml)["sandbox"]
    assert widenings(state["policy"], PolicyCeiling.model_validate(ceiling)) == []
    await _refused_with_the_way_out(state["policy"])


@pytest.mark.parametrize("ceiling", CEILINGS)
async def test_a_ceiling_that_requires_masking_keeps_the_runner_s_version_from_writing_false(
    database: Any, starter: Path, ceiling: dict[str, Any]
) -> None:
    await _the_owner()
    await _an_earlier_space()
    await _a_ceiling(**ceiling)
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert "llm_security_analyzer" not in (yaml.safe_load(state["policy_row"].yaml).get("sandbox") or {})
    assert (
        state["policy"].sandbox.personal_runner.placement,
        state["policy"].sandbox.personal_runner.credential,
    ) == (
        "required",
        ["subscription"],
    )
    await _refused_with_the_way_out(state["policy"])


# ───────────────────────── the space read by its owner only ─────────────────────────


@without_postgres
async def test_the_seeded_space_is_read_by_its_owner_only(pg_app: Any, starter: Path) -> None:
    """Under the application role: the owner reads the space, its workflow and its policy; a session that
    names nobody, or another user, reads none of them (ADR 0134's restrictive policy, seeded or not)."""
    from tranibor_api.db.models import PolicyDef, Project, WorkflowDef
    from tranibor_api.db.session import name_the_user, session_scope

    await _the_owner()
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    space_id, owner_id = state["space"].id, state["owner"].id

    async def seen(user_id: str | None) -> tuple[bool, int, int]:
        async with session_scope(orgs=[ORGANISATION]) as session:
            await name_the_user(session, user_id)
            project = await session.get(Project, space_id)
            workflows = (
                await session.execute(select(func.count()).where(WorkflowDef.project_id == space_id))
            ).scalar_one()
            policies = (
                await session.execute(select(func.count()).where(PolicyDef.project_id == space_id))
            ).scalar_one()
            return project is not None, int(workflows), int(policies)

    assert await seen(owner_id) == (True, 1, 1)
    assert await seen(None) == (False, 0, 0)
    assert await seen("another-person") == (False, 0, 0)


# ───────────────────────── elsewhere, and when the starter is not there ─────────────────────────


@pytest.mark.parametrize("environment", ["test", "dev", "staging", "prod"])
async def test_nothing_is_seeded_outside_the_personal_posture(
    app: Any, starter: Path, environment: str
) -> None:
    await _the_owner()
    with structlog.testing.capture_logs() as logs:
        outcome = await _seed(environment)
    assert outcome.outcome == "not_personal", outcome
    state = await _state()
    assert (state["plugins"], _starter_of(state), state["record"]) == ({}, None, None)
    assert _seed_events(logs) == [], "outside the posture the seed says nothing either"


async def test_the_start_up_of_another_environment_seeds_nothing(
    app: Any, starter: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`main.lifespan` of a `test` installation whose offline directory carries the starter, its bootstrap
    making the same person: no plugin, no space, no record."""
    from tranibor_api import main
    from tranibor_api.config import reset_settings_cache

    monkeypatch.setenv("TRANIBOR_BOOTSTRAP_ORG", ORGANISATION)
    monkeypatch.setenv("TRANIBOR_BOOTSTRAP_ADMINS", OWNER)
    reset_settings_cache()
    async with main.lifespan(app):
        pass
    state = await _state()
    assert (state["plugins"], _starter_of(state), state["record"]) == ({}, None, None)


async def test_without_the_starter_in_the_lock_it_logs_once_and_does_nothing(
    app: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """A lock with no `personal-assistant` entry (the core's own, until PP-01 is published), or no offline
    directory at all: one line, nothing else, and nothing recorded, so the first start of a release whose lock
    carries the starter seeds it."""
    await _the_owner()
    for directory in (build_offline(tmp_path / "no-starter", starter=False), None):
        offline(directory)
        with structlog.testing.capture_logs() as logs:
            outcome = await _seed()
        assert outcome.outcome == "starter_unavailable", outcome
        assert _seed_events(logs) == ["personal_seed.starter_unavailable"], logs
        state = await _state()
        assert (state["plugins"], _starter_of(state), state["record"]) == ({}, None, None)

    offline(build_offline(tmp_path / "offline"))
    assert (await _seed()).outcome == "seeded"


async def test_the_real_lock_seeds_the_starter(database: Any, offline: Callable[[Path | None], None]) -> None:
    """The acceptance criterion, on the image's own lock and no stand-in."""
    await _the_owner()
    offline(REAL_OFFLINE)
    outcome = await _seed()
    assert outcome.outcome == "seeded", outcome
    state = await _state()
    assert state["plugins"][STARTER][1] is True and state["space"].template_ref == TEMPLATE
    assert set(_agent_stage_backends(state).values()) == {"claude-code"}


@pytest.mark.parametrize("requests_installed", [False, True], ids=["from-the-lock", "installed-earlier"])
async def test_a_starter_whose_requirement_the_lock_cannot_meet_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path, requests_installed: bool
) -> None:
    """PP-01 itself is such a starter against today's lock: it asks `requests >=1.1.4`, the lock holds 1.1.2.
    The same holds when the organisation installed `requests` earlier, at a version outside the range: the
    default plugins' path finds it present at any version and would accept it. Nothing is kept, the API
    starts, and the reason names the plugin the lock must move with the starter."""
    await _the_owner()
    directory = build_offline(tmp_path / "offline", requires=UNMET)
    offline(directory)
    if requests_installed:
        await _pre_install(directory / str(REQUESTS_ENTRY["file"]))
    before = await _counts()
    with structlog.testing.capture_logs() as logs:
        outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "`requests`" in outcome.detail, outcome.detail
    assert _seed_events(logs) == ["personal_seed.failed"], logs
    assert await _counts() == before


async def test_a_starter_installed_earlier_at_another_version_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """The archive checked is the one published: a `personal-assistant` the organisation installed earlier at
    another version would otherwise be kept (present at any version) and its template seeded, unchecked."""
    await _the_owner()
    older = build_offline(tmp_path / "older", version="0.0.9")
    await _pre_install(older / str(REQUESTS_ENTRY["file"]), older / f"{STARTER}-0.0.9.tar.gz")
    offline(build_offline(tmp_path / "offline"))
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "0.0.9" in outcome.detail and "0.1.0" in outcome.detail, outcome.detail
    assert await _counts() == before


@without_postgres
async def test_a_starter_installed_at_another_version_meanwhile_is_refused_whole(
    pg_app: Any, starter: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The check runs again once the default plugins' path has run: a version installed between the first
    check and the installation (a person's install at the same instant) is refused too, and rolled back."""
    from tranibor_api.config import get_settings
    from tranibor_api.services import plugin_defaults
    from tranibor_api.services import plugin_installer as installer
    from tranibor_core.plugins import opened

    await _the_owner()
    older = build_offline(tmp_path / "older", version="0.0.9")
    real = plugin_defaults.reconcile_org

    async def a_person_installs_meanwhile(session: Any, org_id: str, *args: Any, **kwargs: Any) -> Any:
        for archive in (older / str(REQUESTS_ENTRY["file"]), older / f"{STARTER}-0.0.9.tar.gz"):
            with opened(archive) as plugin:
                await installer.install(session, org_id, plugin, "offline", get_settings(), None)
        return await real(session, org_id, *args, **kwargs)

    monkeypatch.setattr(plugin_defaults, "reconcile_org", a_person_installs_meanwhile)
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "0.0.9" in outcome.detail, outcome.detail
    assert await _counts() == before


async def test_a_starter_whose_agent_stage_leaves_claude_code_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """A subscription run is the vendor's own CLI (ADR 0264 §5): a starter one of whose agent stages names
    another backend is not seeded, nothing of it is kept (the plugins installed first included), and the API
    still starts."""
    await _the_owner()
    offline(build_offline(tmp_path / "offline", writer_backend="codex"))
    before = await _counts()
    with structlog.testing.capture_logs() as logs:
        outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "`writer`" in outcome.detail and "codex" in outcome.detail, outcome.detail
    assert _seed_events(logs) == ["personal_seed.failed"], logs
    assert await _counts() == before


@pytest.mark.parametrize("space_default", [None, "codex"], ids=["new-space", "space-defaulting-to-codex"])
async def test_an_agent_stage_that_names_no_backend_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path, space_default: str | None
) -> None:
    """An actor that names no backend runs on its agent's spec or runtime, else on the space's default
    (`stage_backend._agent_plan`): the seed cannot tell which from the workflow, so it refuses the starter
    whole, whatever the space's default is."""
    await _the_owner()
    if space_default is not None:
        await _an_earlier_space(default_backend=space_default)
    offline(build_offline(tmp_path / "offline", writer_backend=None))
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "`writer`" in outcome.detail and "names no backend" in outcome.detail, outcome.detail
    assert await _counts() == before


async def test_a_starter_whose_policy_promises_an_unenforced_guard_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """ADR 0101: a template's policy with a guard nobody enforces is refused at a project's creation, and the
    starter's is checked the same way, from its archive, before anything is written."""
    await _the_owner()
    guard = ("  cross_backend: false\n", "  cross_backend: false\n  require_human_for_risk: [high]\n")
    offline(build_offline(tmp_path / "offline", policy=(guard,)))
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "require_human_for_risk" in outcome.detail, outcome.detail
    assert await _counts() == before


async def test_a_starter_that_brings_a_server_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """A plugin that brings a server waits for a second administrator (ADR 0093 §4, ADR 0231): the seed
    approves nothing on anyone's behalf, so such a starter is refused, nothing written, no preapproval
    recorded."""
    await _the_owner()
    offline(build_offline(tmp_path / "offline", server=True))
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "server `hello`" in outcome.detail, outcome.detail
    assert await _counts() == before
    assert await _audited("plugin.default.preapproved") == []


async def test_a_starter_requiring_a_plugin_that_brings_a_server_is_refused_whole(
    rolled_back: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """The same gate on what the starter requires: the default plugins' path asks for the second approval
    (`pending_approval`) instead of installing, and the seed takes that as a refusal and rolls everything
    back, the request included. A person may still install it, through the gate."""
    await _the_owner()
    offline(build_offline(tmp_path / "offline", requires_hello=True))
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "`hello` pending_approval" in outcome.detail and "server" in outcome.detail, outcome.detail
    assert await _counts() == before
    assert await _audited("plugin.default.preapproved") == []


async def test_a_refusal_after_the_install_keeps_nothing(
    rolled_back: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """A template that names a default workflow it does not ship is refused once the plugins are installed and
    the space is made (`_publish_what_template_delivers`): the whole seed is rolled back."""
    await _the_owner()
    offline(build_offline(tmp_path / "offline", default_workflow="not-shipped"))
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "template" in outcome.detail and "not-shipped" in outcome.detail, outcome.detail
    assert await _counts() == before


async def test_before_the_owner_exists_nothing_is_seeded(app: Any, starter: Path) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Organization(slug=ORGANISATION, name="Personal"))
    outcome = await _seed()
    assert outcome.outcome == "no_owner", outcome
    assert (await _counts())["org_plugins"] == 0


async def test_a_person_who_is_not_a_member_of_the_organisation_is_not_its_owner(
    database: Any, starter: Path
) -> None:
    """The owner is the bootstrap's address AND a member of the bootstrap organisation: a user row of that
    address without the membership seeds nothing."""
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Organization(slug=ORGANISATION, name="Personal"))
        session.add(User(email=OWNER, display_name="owner"))
    before = await _counts()
    outcome = await _seed()
    assert outcome.outcome == "no_owner", outcome
    assert await _counts() == before


# ───────────────────────── concurrency, on PostgreSQL ─────────────────────────


@without_postgres
async def test_the_seed_does_not_hold_up_a_write_that_names_the_organisation(
    pg_app: Any, starter: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The seed serialises on the organisation's row without blocking the foreign-key checks on it: a write of
    another transaction that names the organisation (an audit entry here; a plugin, a project) goes through
    while the seed holds the row. `FOR UPDATE` blocked it for the whole seed, and could deadlock against the
    audit chain's head."""
    from tranibor_api import personal_seed
    from tranibor_api.audit import record
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import SYSTEM

    await _the_owner()
    org_id = (await _state())["org"].id
    real = personal_seed._the_starter
    meanwhile: list[str] = []

    async def another_write_meanwhile(*args: Any, **kwargs: Any) -> Any:
        async with session_scope(orgs="*") as other:
            await other.execute(text("SET LOCAL lock_timeout = '3s'"))
            await record(other, SYSTEM, "test.meanwhile", org_id=org_id)
            await other.flush()
        meanwhile.append("written")
        return await real(*args, **kwargs)

    monkeypatch.setattr(personal_seed, "_the_starter", another_write_meanwhile)
    outcome = await _seed()
    assert meanwhile == ["written"], outcome
    assert outcome.outcome == "seeded", outcome


@without_postgres
async def test_two_starts_at_once_seed_once(
    pg_app: Any, starter: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two starts at once (two replicas, a restart overlapping): the second waits on the organisation's row
    and reads the first one's record under it. Each start waits up to two seconds for the other at the
    starter's check, so without the lock both pass the record's check before either writes."""
    from tranibor_api import personal_seed

    await _the_owner()
    real = personal_seed._the_starter
    arrived: list[int] = []
    both = asyncio.Event()

    async def wait_for_the_other(*args: Any, **kwargs: Any) -> Any:
        arrived.append(1)
        if len(arrived) == 2:
            both.set()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(both.wait(), 2)
        return await real(*args, **kwargs)

    monkeypatch.setattr(personal_seed, "_the_starter", wait_for_the_other)
    outcomes = await asyncio.gather(_seed(), _seed())
    assert sorted(o.outcome for o in outcomes) == ["already_seeded", "seeded"], outcomes
    assert (await _state())["audit"] == ["personal_seed.seeded"]


# ───────────────────────── the start-up, on PostgreSQL, in the posture ─────────────────────────


@without_postgres
async def test_the_start_up_seeds_the_starter_once_under_the_application_role(
    pg_app: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`main.lifespan` as `uvicorn` runs it, `TRANIBOR_ENV=personal`, on a migrated PostgreSQL under row-level
    security: the first start bootstraps the owner and seeds the starter; the second writes nothing."""
    from tranibor_api import main
    from tranibor_api.config import reset_settings_cache
    from tranibor_api.services.plugin_supply import use_plugin_supply

    use_plugin_supply(None)
    for name, value in {
        "TRANIBOR_ENV": "personal",
        "TRANIBOR_FAKES": "0",
        "TRANIBOR_DEV_LOGIN_ENABLED": "false",
        "TRANIBOR_TEMPORAL_ALLOW_CLEAR_PAYLOADS": "true",
        "TRANIBOR_BOOTSTRAP_ORG": ORGANISATION,
        "TRANIBOR_BOOTSTRAP_ADMINS": OWNER,
        "TRANIBOR_PLUGINS_OFFLINE": str(build_offline(tmp_path / "offline")),
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("TRANIBOR_PLUGINS_CONFIG", raising=False)
    reset_settings_cache()
    try:
        async with main.lifespan(pg_app):
            pass
        state = await _state()
        assert state["plugins"] == {"requests": (REQUESTS_VERSION, True), STARTER: ("0.1.0", True)}
        assert state["space"] is not None and state["space"].template_ref == TEMPLATE
        runner = state["policy"].sandbox.personal_runner
        assert (runner.placement, runner.credential) == ("required", ["subscription"])
        before = await _counts()
        async with main.lifespan(pg_app):
            pass
        assert await _counts() == before
    finally:
        reset_settings_cache()
