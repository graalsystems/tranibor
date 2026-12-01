"""A personal installation seeds its starter into its owner's personal space (S89-31, ADR 0242 §8).

A fresh personal installation is usable at once: at start-up, once the bootstrap has made its one person, the
API installs the offline plugin `personal-assistant` (PP-01, in the agents repository) from the image's
`plugins.lock`, the plugins it requires first (`requests`), and gives the owner's personal space the template
`personal-request`: its workflow as the default, its policy with `sandbox.personal_runner` at `placement:
required` and `credential: [subscription]` written down (ADR 0241 §2), and every agent stage on the
`claude-code` backend. The seed is recorded once: a second start writes nothing, and what the person changes
afterwards stays changed.

PP-01 is not published yet, so `plugins/offline/plugins.lock` cannot carry its signed archive. These tests
build a stand-in archive of the same plugin, whose template is a copy of PP-01's (`ba033a8`), in a TEST
offline directory, beside the real `requests` archive and its real lock entry, under a test-only lock: never
an entry of the real lock. The real lock itself is the starter-unavailable case. What both databases must
show runs on SQLite and on a PostgreSQL migrated by Alembic, under the application role and its row-level
security; the start-up path (`main.lifespan`, in the posture) runs on PostgreSQL, since the posture refuses
SQLite.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import structlog
import yaml
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from .conftest import login, without_postgres

ROOT = Path(__file__).resolve().parents[3]
REAL_OFFLINE = ROOT / "plugins" / "offline"
OWNER = "owner@personal.test"
ORGANISATION = "personal"
STARTER = "personal-assistant"
TEMPLATE = f"plugin:{STARTER}/personal-request"
#: What the stand-in asks of `requests`: a range the core's lock meets, 1.1.2 today and 1.1.4 once it carries
#: PP-01, which asks `>=1.1.4,<2.0.0`.
REQUIRES = ">=1.1.0,<2.0.0"
#: A range no locked `requests` meets: PP-01's own against today's lock is such a case.
UNMET = ">=99.0.0"

PLUGIN_YAML = """\
apiVersion: tranibor/v1
kind: Plugin
metadata:
  name: personal-assistant
  version: 0.1.0
  publisher: GRAAL.SYSTEMS SAS
  license: Apache-2.0
  description: A stand-in for the personal-assistant plugin (PP-01), its template copied from ba033a8.
  homepage: https://plugins.example.test/personal-assistant
  core: ">=0.30.0,<1.0.0"
requires:
  plugins: [{{name: requests, version: "{requires}"}}]
  connectors: {{}}
contents:
  templates: [templates/personal-request]
"""

TEMPLATE_YAML = """\
apiVersion: tranibor/v1
kind: Template
metadata:
  name: personal-request
  version: 0.1.0
  display: Personal assistant · your requests
  description: A brief you approve, then the deliverable you accept. Needs no server.
requires:
  connectors: {}
defaults:
  workflows: [./workflows/personal-request.yaml]
  default_workflow: personal-request
  policy: ./policy.yaml
inputs: []
steps: []
"""

#: PP-01's workflow. `{backend}` is `claude-code` there; a test writes `codex`.
WORKFLOW_YAML = """\
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: personal-request
  version: 1
  description: Your request, a brief you approve, the deliverable, your acceptance. Needs no server.
actors:
  writer: {{ type: agent, role: brief, agent: brief-writer, backend: {backend}, model: "profile:by_size" }}
  owner: {{ type: human, group: owners, sla_hours: 72 }}
  assistant: {{ type: agent, role: deliver, agent: assistant, backend: claude-code,
               model: "profile:by_size" }}
states:
  inbox: {{ display: Request received, kind: wait }}
  refining: {{ display: Brief sent back }}
  awaiting_brief_approval: {{ display: Brief to approve, kind: wait }}
  ready: {{ display: Brief approved }}
  awaiting_acceptance: {{ display: Deliverable to accept, kind: wait }}
  done: {{ display: Done, terminal: true }}
  needs_human: {{ display: Needs you, kind: wait }}
  abandoned: {{ display: Abandoned, terminal: true, outcome: cancelled }}
transitions:
  - id: t-brief
    from: inbox
    to: awaiting_brief_approval
    by: writer
    outputs: [spec_markdown, size, risk]
    gates: [outputs_present]
    on_fail: {{ to: inbox, max_attempts: 2, escalate_to: needs_human }}
  - {{ id: t-approve-brief, from: awaiting_brief_approval, to: ready, by: owner, on_reject: refining,
      timeout_hours: 336 }}
  - id: t-brief-again
    from: refining
    to: awaiting_brief_approval
    by: writer
    inputs: [human_feedback]
    outputs: [spec_markdown, size, risk]
    gates: [outputs_present]
    on_fail: {{ to: refining, max_attempts: 2, escalate_to: needs_human }}
  - id: t-deliver
    from: ready
    to: awaiting_acceptance
    by: assistant
    inputs: [spec_markdown, human_feedback]
    outputs: [deliverable_markdown]
    gates: [outputs_present]
    on_fail: {{ to: ready, max_attempts: 2, escalate_to: needs_human }}
  - {{ id: t-accept, from: awaiting_acceptance, to: done, by: owner, on_reject: ready, timeout_hours: 336 }}
  - {{ id: t-abandon, from: needs_human, to: abandoned, by: owner, timeout_hours: 336 }}
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
    on_timeout: needs_human
  needs_human:
    on_answer: resume
    on_abandon: abandoned
"""

#: PP-01's own policy: the `solo` preset with no network host and the agent CLI's web tools off.
POLICY_YAML = """\
apiVersion: tranibor/v1
kind: Policy
metadata:
  name: personal-request
  version: 1
  description: The solo preset with no network host and the agent CLI's web tools off.
budgets:
  ticket_usd: { S: 8, M: 25, L: 60, XL: 120 }
  stage_usd:
    default: { S: 3, M: 8, L: 18, XL: 30 }
  max_turns: { default: 80 }
  max_minutes: { default: 60 }
  daily_project_usd: 150
  alert_at_ratio: 0.8
scope:
  auto_grant_max_files: 3
  deny_paths: [".tranibor/**", ".github/workflows/**"]
sandbox:
  runtime: default
  deny_commands: [kubectl, terraform apply, git push --force, sudo]
  network:
    allow_domains: []
    deny_by_default: true
    builtin_web_tools: deny
  llm_security_analyzer: false
memory:
  enabled: true
review:
  cross_backend: false
"""


def build_offline(directory: Path, *, backend: str = "claude-code", requires: str = REQUIRES) -> Path:
    """A test offline directory: the stand-in starter's archive, the real `requests` archive, and a test-only
    `plugins.lock` naming both (the `requests` entry copied from the real lock)."""
    from tranibor_core.plugins import pack

    source = directory.parent / f"{directory.name}-source"
    template = source / "templates" / "personal-request"
    (template / "workflows").mkdir(parents=True)
    (source / "plugin.yaml").write_text(PLUGIN_YAML.format(requires=requires), encoding="utf-8")
    (template / "manifest.yaml").write_text(TEMPLATE_YAML, encoding="utf-8")
    (template / "policy.yaml").write_text(POLICY_YAML, encoding="utf-8")
    (template / "workflows" / "personal-request.yaml").write_text(
        WORKFLOW_YAML.format(backend=backend), encoding="utf-8"
    )
    directory.mkdir()
    starter = pack(source, directory / f"{STARTER}-0.1.0.tar.gz")
    real = yaml.safe_load((REAL_OFFLINE / "plugins.lock").read_text(encoding="utf-8"))
    shutil.copy(REAL_OFFLINE / real["plugins"]["requests"]["file"], directory)
    lock = {
        "plugins": {
            "requests": real["plugins"]["requests"],
            STARTER: {
                "version": starter.version,
                "digest": starter.digest,
                "source": "a test fixture of S89-31: PP-01 is not published",
                "file": f"{STARTER}-0.1.0.tar.gz",
            },
        }
    }
    (directory / "plugins.lock").write_text(
        "# A TEST lock (S89-31): never `plugins/offline/plugins.lock`.\n"
        + yaml.safe_dump(lock, sort_keys=False),
        encoding="utf-8",
    )
    return directory


REQUESTS_VERSION = str(
    yaml.safe_load((REAL_OFFLINE / "plugins.lock").read_text(encoding="utf-8"))["plugins"]["requests"][
        "version"
    ]
)


# ───────────────────────── fixtures: the offline directory, the database ─────────────────────────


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


async def _state() -> dict[str, Any]:
    """What the seed may have written, read without the module under test."""
    from tranibor_api.db.models import AuditLog, Organization, OrgPlugin, User, WorkflowDef
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import active_policy, policy_model
    from tranibor_api.services.personal_spaces import find_personal_space

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == ORGANISATION))
        ).scalar_one()
        owner = (await session.execute(select(User).where(User.email == OWNER))).scalar_one()
        rows = (await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == org.id))).scalars()
        space = await find_personal_space(session, org, owner)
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


async def _counts() -> dict[str, Any]:
    """What a seed writes, and a second one must not: the rows of its tables, the organisation's settings and
    the personal spaces' own columns."""
    from tranibor_api.db.models import (
        Agent,
        AuditLog,
        Organization,
        OrgPlugin,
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
            for model in (OrgPlugin, Project, WorkflowDef, PolicyDef, Agent, AuditLog)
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


def _agent_stage_backends(state: dict[str, Any]) -> dict[str, str]:
    """Each agent stage of the space's active workflows and the backend it runs on: the actor's own, else the
    project's default (`activities/stage.py`)."""
    from tranibor_api.services.definitions import workflow_model
    from tranibor_contracts import ProjectConfig

    config = ProjectConfig.model_validate(state["space"].config)
    return {
        f"{name}/{actor_name}": actor.backend or config.agent.default_backend
        for name, row in state["workflows"].items()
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
    assert space is not None, "the owner's personal space is created by the seed"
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
    assert yaml.safe_load(state["policy_row"].yaml)["sandbox"]["personal_runner"] == {
        "placement": "required",
        "credential": ["subscription"],
    }, "the stored YAML says it too: what the console shows and a person edits"
    # Every agent stage on the vendor's own CLI.
    assert _agent_stage_backends(state) == {
        "personal-request/writer": "claude-code",
        "personal-request/assistant": "claude-code",
    }
    # Recorded once, naming what it seeded; no other project (the space is listed nowhere, ADR 0134).
    assert state["record"]["plugin"] == STARTER and state["record"]["version"] == "0.1.0"
    assert state["record"]["space"] == space.slug
    assert state["audit"] == ["personal_seed.seeded"]
    assert (await _counts())["projects"] == 1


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
    edited = yaml.safe_load(state["policy_row"].yaml)
    edited["sandbox"]["personal_runner"]["placement"] = "preferred"
    async with AsyncClient(transport=ASGITransport(app=database), base_url="http://test") as client:
        await login(client, OWNER)
        put = await client.put(
            f"/api/v1/projects/{state['space'].id}/policy",
            json={"yaml": yaml.safe_dump(edited, sort_keys=False), "activate": True},
        )
        assert put.status_code == 200, put.text

    assert (await _seed()).outcome == "already_seeded"
    after = await _state()
    assert after["policy"].sandbox.personal_runner.placement == "preferred"
    assert after["policy_row"].id == put.json()["id"]


async def test_a_stage_of_the_seeded_workflow_is_placed_on_the_owner_s_runner(
    database: Any, starter: Path
) -> None:
    """`tranibor_core.placement.decide`, given what the orchestrator reads (`activities/placement.py`): the
    space's effective policy, its owner as the work owner, their runner. `required`, and never the platform:
    without a runner the run is refused. The values hold outside the posture's defaults too, since they are
    written down."""
    from tranibor_api.db.models import Outpost
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import effective_policy, workflow_model
    from tranibor_api.services.personal_runners import runner_slug
    from tranibor_api.services.run_placement import name_of, runner_of
    from tranibor_contracts.enums import RunCredential, SubscriptionProvider
    from tranibor_core.placement import (
        NO_PERSONAL_RUNNER,
        PlacementRefused,
        RunFacts,
        decide,
        effective_runner_policy,
    )

    await _the_owner()
    assert (await _seed()).outcome == "seeded"
    state = await _state()
    space, owner = state["space"], state["owner"]
    writer = workflow_model(state["workflows"]["personal-request"]).actors["writer"]

    async def placed(environment: str | None) -> Any:
        async with session_scope(orgs="*") as session:
            policy = await effective_policy(session, space.id)
            return decide(
                policy=effective_runner_policy(policy.sandbox.personal_runner, environment),
                work_owner=space.owner_user_id if space.kind == "personal" else None,
                owner_name=await name_of(session, space.owner_user_id),
                runner=await runner_of(session, space.org_id, space.owner_user_id),
                facts=RunFacts(
                    backend=str(getattr(writer, "backend", None) or "claude-code"),
                    runtime=str(policy.sandbox.runtime),
                    llm_guard=bool(policy.sandbox.llm_security_analyzer),
                ),
            )

    for environment in ("personal", None):
        with pytest.raises(PlacementRefused) as refused:
            await placed(environment)
        assert refused.value.code == NO_PERSONAL_RUNNER, "no runner: refused, never the platform"

    async with session_scope(orgs="*") as session:
        runner = Outpost(
            org_id=space.org_id,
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
    """A space a conversation opened before the lock carried the starter keeps its workflows; the starter's
    becomes its default, and its policy the starter's, with the runner's values, as its next version."""
    from tranibor_api.db.models import Organization, PolicyDef, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.definitions import ensure_defaults
    from tranibor_api.services.personal_spaces import personal_space

    await _the_owner()
    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == ORGANISATION))
        ).scalar_one()
        owner = (await session.execute(select(User).where(User.email == OWNER))).scalar_one()
        space = await personal_space(session, org, owner)
        await ensure_defaults(session, space)
        earlier = space.default_workflow
    assert earlier and earlier != "personal-request"

    assert (await _seed()).outcome == "seeded"
    state = await _state()
    assert set(state["workflows"]) == {earlier, "personal-request"}, "nothing of the space is removed"
    assert state["space"].default_workflow == "personal-request"
    assert state["space"].template_ref == TEMPLATE
    runner = state["policy"].sandbox.personal_runner
    assert (runner.placement, runner.credential) == ("required", ["subscription"])
    assert state["policy"].metadata.name == "personal-request"
    async with session_scope(orgs="*") as session:
        versions = (
            await session.execute(
                select(PolicyDef.version, PolicyDef.is_active)
                .where(PolicyDef.project_id == state["space"].id)
                .order_by(PolicyDef.version)
            )
        ).all()
    assert [tuple(v) for v in versions] == [(1, False), (2, True)], "the former policy is kept as a version"
    assert set(_agent_stage_backends(state).values()) == {"claude-code"}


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
    assert (state["plugins"], state["space"], state["record"]) == ({}, None, None)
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
    assert (state["plugins"], state["space"], state["record"]) == ({}, None, None)


async def test_without_the_starter_in_the_lock_it_logs_once_and_does_nothing(
    app: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """The real lock has no `personal-assistant` entry until PP-01 is published: one line, nothing else, and
    nothing recorded, so the first start of a release whose lock carries it seeds the starter."""
    await _the_owner()
    for directory in (REAL_OFFLINE, None):
        offline(directory)
        with structlog.testing.capture_logs() as logs:
            outcome = await _seed()
        assert outcome.outcome == "starter_unavailable", outcome
        assert _seed_events(logs) == ["personal_seed.starter_unavailable"], logs
        state = await _state()
        assert (state["plugins"], state["space"], state["record"]) == ({}, None, None)

    offline(build_offline(tmp_path / "offline"))
    assert (await _seed()).outcome == "seeded"


async def test_a_starter_whose_requirement_the_lock_cannot_meet_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """PP-01 itself is such a starter against today's lock: it asks `requests >=1.1.4`, the lock holds 1.1.2.
    Nothing is kept, the API starts, and the reason names the plugin the lock must move with the starter."""
    await _the_owner()
    offline(build_offline(tmp_path / "offline", requires=UNMET))
    before = await _counts()
    with structlog.testing.capture_logs() as logs:
        outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "`requests`" in outcome.detail, outcome.detail
    assert _seed_events(logs) == ["personal_seed.failed"], logs
    assert await _counts() == before


async def test_a_starter_whose_agent_stage_leaves_claude_code_is_refused_whole(
    database: Any, offline: Callable[[Path | None], None], tmp_path: Path
) -> None:
    """A subscription run is the vendor's own CLI (ADR 0241 §5): a starter one of whose agent stages names
    another backend is not seeded, nothing of it is kept (the plugins installed first included), and the API
    still starts."""
    await _the_owner()
    offline(build_offline(tmp_path / "offline", backend="codex"))
    before = await _counts()
    with structlog.testing.capture_logs() as logs:
        outcome = await _seed()
    assert outcome.outcome == "failed", outcome
    assert "`writer`" in outcome.detail and "codex" in outcome.detail, outcome.detail
    assert _seed_events(logs) == ["personal_seed.failed"], logs
    assert await _counts() == before


async def test_before_the_owner_exists_nothing_is_seeded(app: Any, starter: Path) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Organization(slug=ORGANISATION, name="Personal"))
    outcome = await _seed()
    assert outcome.outcome == "no_owner", outcome
    assert (await _counts())["org_plugins"] == 0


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
