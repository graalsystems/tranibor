# SPDX-License-Identifier: Apache-2.0
"""Customers moved from one version of an app to the next, a few first (S112-43, ADR 0393, ADR 0396).

**A move is one transaction** (`_move`): the files of the target are pinned, the customer's workflows,
routing, default and policy are compared with what the template of the version they are on wrote, then the
target's are written, the agents' pins moved and the app's version set. All or nothing. Going back is the same
move to an earlier version.

**Edited by somebody** means: what the project holds is neither what the template of its version wrote nor
what the target's writes, both read by the same parser (never text against a model). An edited workflow fails
the customer, and so does an edited schedule or trigger of the template (S112-74), each moved by its name,
schedules in the customer's time zone; one the project added itself is left. An edited routing, default or
policy fails them only when the target writes something else there: otherwise theirs stays.

**The pass is rows.** `app_rollouts` and its steps say everything; the Temporal workflow `AppRollout` asks
`next_wave` what to do and `move_customer` to do it, and may be started or woken at any time.

**Who sees what.** The functions of the console are for the organisation's administrator, and read every
customer (`confidential.unfiltered`)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final

import yaml
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import (
    EventType,
    ProjectConfig,
    ScheduleConfig,
    TraniborEvent,
    TriggerConfig,
    Workflow,
)
from tranibor_contracts.recorded import fold_policy_text
from tranibor_core import parse_policy, parse_workflow, utcnow
from tranibor_core.agent_catalogue import entry_of
from tranibor_core.dsl.parser import checksum
from tranibor_core.paths import inside
from tranibor_core.temporal_connection import organisation_scope

from ... import audit, edition
from ...db.models import (
    Agent,
    AgentVersion,
    AppInstallation,
    AppRollout,
    AppRolloutStep,
    Organization,
    OrgPlugin,
    PolicyDef,
    Project,
    ProjectAgent,
    User,
    WorkflowDef,
    WorkItem,
)
from ...db.session import session_scope
from ...errors import ApiError, conflict, not_found, unprocessable
from ...events import broadcast
from ...extensions import GestureRequest, check_gesture
from ...logging import get_logger
from ...rbac import SYSTEM, Principal
from ...schemas import AgentCreate, AgentSpec, PageMeta, RoutingRule
from .. import confidential
from ..agent_catalogue import named_agents
from ..agents import digest as spec_digest
from ..definitions import (
    active_policy,
    project_config,
    publish_workflow,
    require_active_workflows,
    workflow_model,
)
from ..hosted_images import pin_hosted_runtime
from ..organisations import organisation_by_slug
from ..plugin_files import AppFiles, app_at, root_of
from ..schedule_windows import with_time_zone
from ..templates import Delivery, delivery
from . import installations, versions

log = get_logger("tranibor.apps.rollouts")

#: The feature of an edition that moves several customers in one pass (ADR 0396).
FEATURE: Final = "app_fleet"
#: The most customers one rollout takes (`AppRollout.steps`).
MOST: Final = 500
#: How many go before the pass waits, when nobody names them; how many move at once.
FIRST: Final = 3
WAVE: Final = 5
LIVE: Final = ("planned", "running", "waiting")
_PENDING: Final = ("planned", "running")
#: PostgreSQL: a serialisation failure, a deadlock, a lock not available. The move is tried again.
_AGAIN: Final = frozenset({"40001", "40P01", "55P03"})


def workflow_id(org_slug: str, rollout_id: str) -> str:
    return f"app-rollout-{org_slug}/{rollout_id}"


def _fleet() -> bool:
    return FEATURE in edition.features()


def _several_refused() -> ApiError:
    return conflict(
        f"moving several customers in one pass needs the edition's feature `{FEATURE}`: customers can be "
        "moved one by one, forward or back, and a `dry_run` answers for all of them",
        extra={"code": "edition_feature", "feature": FEATURE},
    )


# ───────────────────────────── what a version writes ─────────────────────────────


@dataclass(frozen=True)
class Release:
    """One version of an app as its kept files say it: the app, and what its template writes in a project."""

    digest: str
    version: str
    files: AppFiles
    delivered: Delivery
    #: name → (fingerprint, source), of the template's workflows
    workflows: Mapping[str, tuple[str, str]]
    routing: list[dict[str, Any]]
    default: str
    policy: str
    #: slug → the agent file of the version
    agents: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)


def _fingerprint(workflow: Workflow) -> str:
    """What tells two workflows apart, whatever their `metadata.version` says."""
    metadata = workflow.metadata.model_copy(update={"version": 1})
    return checksum(workflow.model_copy(update={"metadata": metadata}))


def _read_workflow(source: str) -> Workflow | None:
    """A template's text and a stored one are read alike; `None` when it cannot be read."""
    try:
        found, report = parse_workflow(source, strict=False, stored=True, recorded=True)
    except Exception:  # not a workflow any more: somebody's text
        return None
    return found if report.valid else None


def _policy_of(text: str) -> dict[str, Any] | None:
    try:
        document = parse_policy(text, recorded=True).model_dump(mode="json", exclude_none=True)
    except Exception:
        return None
    document.get("metadata", {}).pop("version", None)
    return document


def _yaml(root: Any, ref: str) -> dict[str, Any]:
    return dict(yaml.safe_load(inside(root, ref).read_text(encoding="utf-8")) or {})


async def release_of(
    session: AsyncSession, org_id: str, digest: str, app: str, *, has_repository: bool = False
) -> Release:
    """The app `app` of the files kept under `digest`, or a 409 `plugin_version_gone`."""
    gone = conflict(
        "the files of this version of the app are not kept, or cannot be read",
        extra={"code": "plugin_version_gone"},
    )
    root = await root_of(session, org_id, digest)
    files = await app_at(session, org_id, digest, app)
    if root is None or files is None:
        raise gone
    manifest = _yaml(root, "plugin.yaml")
    contents = manifest.get("contents") or {}
    template = None
    for ref in contents.get("templates") or []:
        found = _yaml(root, f"{ref}/manifest.yaml")
        if (found.get("metadata") or {}).get("name") == files.document["template"]:
            template = (found, inside(root, str(ref)))
    if template is None:
        raise gone
    delivered = delivery(*template, has_repository=has_repository)
    workflows: dict[str, tuple[str, str]] = {}
    for source in delivered.workflows:
        parsed = _read_workflow(source)
        if parsed is None:
            raise gone
        workflows[parsed.metadata.name] = (_fingerprint(parsed), source)
    agents: dict[str, Mapping[str, Any]] = {}
    for ref in contents.get("agents") or []:
        document = _yaml(root, str(ref))
        agents[str((document.get("agent") or {}).get("slug"))] = document
    return Release(
        digest=digest,
        version=str(manifest["metadata"]["version"]),
        files=files,
        delivered=delivered,
        workflows=workflows,
        routing=[RoutingRule.model_validate(r).model_dump(mode="json") for r in delivered.routing],
        default=delivered.default or next(iter(workflows)),
        policy=fold_policy_text(delivered.policy),
        agents=agents,
    )


async def _digest_of(session: AsyncSession, org_id: str, plugin: str, app: str, version: str) -> str:
    """The digest of `version`: the installed one first, then the earlier ones kept, then any a customer is
    on. 404 for an app nobody has, 409 for a version whose files are not kept."""
    row = (
        await session.execute(select(OrgPlugin).where(OrgPlugin.org_id == org_id, OrgPlugin.name == plugin))
    ).scalar_one_or_none()
    if row is None or app not in ((row.contents or {}).get("apps") or []):
        raise not_found("App", f"{plugin}/{app}")
    used = (
        await session.execute(
            select(AppInstallation.plugin_digest)
            .where(
                AppInstallation.org_id == org_id,
                AppInstallation.plugin == plugin,
                AppInstallation.app_name == app,
            )
            .distinct()
            .order_by(AppInstallation.plugin_digest)
        )
    ).scalars()
    for digest in dict.fromkeys([row.digest, *((row.details or {}).get(versions.PREVIOUS) or []), *used]):
        root = await root_of(session, org_id, digest)
        if root is not None and str(_yaml(root, "plugin.yaml")["metadata"]["version"]) == version:
            return str(digest)
    raise conflict(
        f"the files of the version `{version[:64]}` of `{plugin}` are not kept",
        extra={"code": "plugin_version_gone"},
    )


# ───────────────────────────── what a move would do ─────────────────────────────


@dataclass
class Plan:
    #: what would change, each an English phrase
    changes: list[str] = field(default_factory=list)
    #: the workflows somebody edited, and as `schedule:<name>` or `trigger:<name>` what else opens work
    blocked: list[str] = field(default_factory=list)
    #: what else somebody edited, that the target would write over
    edited: list[str] = field(default_factory=list)
    invalid: str | None = None
    settings: dict[str, Any] = field(default_factory=dict)
    #: name → (source, the active version read) to publish
    publish: dict[str, tuple[str, int | None]] = field(default_factory=dict)
    retire: list[WorkflowDef] = field(default_factory=list)
    policy: bool = False
    routing: bool = False
    default: bool = False
    #: the sections of the configuration to write, `schedules` or `triggers`
    openings: dict[str, list[ScheduleConfig] | list[TriggerConfig]] = field(default_factory=dict)

    @property
    def refusal(self) -> tuple[str, str] | None:
        """Why the customer is not moved: a code of the contract and a sentence."""
        if self.blocked:
            return "workflow_edited", "edited in this project, never overwritten: " + ", ".join(self.blocked)
        if self.edited:
            said = ", ".join(self.edited)
            return "error", f"the {said} of this project was edited, and the new version changes it"
        if self.invalid:
            return "setting_invalid", self.invalid
        return None


def _move_openings[Entry: ScheduleConfig | TriggerConfig](
    plan: Plan, kind: str, held: Sequence[Entry], was: Sequence[Entry], will: Sequence[Entry]
) -> None:
    """The template's schedules or triggers, moved by name from what `was` to what `will` in what the
    project has (`held`)."""

    def said(entries: Sequence[Entry]) -> list[dict[str, Any]]:
        return [entry.model_dump(mode="json", exclude_none=True) for entry in entries]

    result, changed = list(held), False
    for name in sorted({entry.name for entry in (*was, *will)}):
        have, before, after = ([e for e in entries if e.name == name] for entries in (held, was, will))
        if said(have) == said(after):
            continue
        if said(have) != said(before):
            plan.blocked.append(f"{kind}:{name}")
            continue
        changed = True
        if not after:
            result = [e for e in result if e.name != name]
        elif have:
            result = [after[0] if e.name == name else e for e in result]
        else:
            result.append(after[0])
        plan.changes.append(f"{kind} `{name}` {'removed' if not after else 'updated' if have else 'added'}")
    if changed:
        plan.openings[f"{kind}s"] = result  # type: ignore[assignment]


async def _plan(
    session: AsyncSession,
    project: Project,
    installation: AppInstallation,
    old: Release,
    new: Release,
    *,
    hold: bool,
) -> Plan:
    """Compare. `hold` locks what is compared, so that nobody publishes between this and the writes."""
    plan = Plan()
    query = select(WorkflowDef).where(WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True))
    if hold:
        query = query.with_for_update()
    active = {
        row.name: row
        for row in (await session.execute(query.execution_options(populate_existing=True))).scalars()
    }
    for name in sorted(set(old.workflows) | set(new.workflows)):
        was = old.workflows[name][0] if name in old.workflows else None
        will = new.workflows[name][0] if name in new.workflows else None
        row = active.get(name)
        held = None
        if row is not None:
            parsed = _read_workflow(row.yaml)
            held = _fingerprint(parsed) if parsed is not None else "unreadable"
        if held == will:
            continue
        if held != was:
            plan.blocked.append(name)
        elif will is None:
            assert row is not None
            plan.retire.append(row)
            plan.changes.append(f"workflow `{name}` turned off")
        else:
            plan.publish[name] = (new.workflows[name][1], row.version if row is not None else None)
            plan.changes.append(f"workflow `{name}` {'updated' if row is not None else 'added'}")

    config = project_config(project)
    zone = installation.time_zone
    _move_openings(
        plan,
        "schedule",
        config.schedules,
        with_time_zone(old.delivered.schedules, zone),
        with_time_zone(new.delivered.schedules, zone),
    )
    _move_openings(plan, "trigger", config.triggers, old.delivered.triggers, new.delivered.triggers)

    def compare(what: str, held: Any, was: Any, will: Any) -> bool:
        """Whether to write. What the version does not change is left as the project has it."""
        if will in (held, was):
            return False
        if held != was:
            plan.edited.append(what)
            return False
        plan.changes.append(f"{what} updated")
        return True

    policy = await active_policy(session, project.id)
    plan.policy = compare(
        "policy",
        _policy_of(policy.yaml) if policy is not None else None,
        _policy_of(old.policy),
        _policy_of(new.policy),
    )
    routing = [RoutingRule.model_validate(r).model_dump(mode="json") for r in project.workflow_routing or []]
    plan.routing = compare("routing", routing, old.routing, new.routing)
    plan.default = compare("default workflow", project.default_workflow, old.default, new.default)

    plan.settings = dict(installation.settings)
    before = (old.files.document.get("settings") or {}).get("properties") or {}
    after = (new.files.document.get("settings") or {}).get("properties") or {}
    # A setting an earlier move added with its default leaves with the version that declares it.
    for name in [n for n in plan.settings if n in before and n not in after]:
        if "default" in before[name] and plan.settings[name] == before[name]["default"]:
            del plan.settings[name]
    try:
        checked = installations.checked_settings(new.files.document, plan.settings, missing_ok=True)
    except ApiError as refused:
        plan.invalid = str(refused.detail)
    else:
        added = sorted(set(checked) - set(plan.settings))
        plan.changes += [f"setting `{n}` added with its default" for n in added]
        plan.settings = checked
    plan.changes.append(f"app {installation.plugin_version} → {new.version}")
    return plan


async def _revision(
    session: AsyncSession, org_id: str, plugin: str, agent: Agent, document: Mapping[str, Any]
) -> tuple[int | None, bool]:
    """The revision of `agent` that holds what `document` (the version's agent file) says, the
    organisation's added knowledge aside; and whether the only such revision is kept out of production.

    A plugin upgrade publishes a revision only when the text changed: an unchanged agent is found in an
    earlier one, which is what makes going back give the pin it was."""

    def bare(spec: AgentSpec) -> str:
        return spec_digest(spec.model_copy(update={"knowledge": []}))

    entry = entry_of(dict(document), plugin, "")
    spec = AgentCreate.model_validate(entry.document).spec
    wanted = bare(await pin_hosted_runtime(session, org_id, spec))
    rows = (
        await session.execute(
            select(AgentVersion.version, AgentVersion.created_by, AgentVersion.spec)
            .where(AgentVersion.agent_id == agent.id)
            .order_by(AgentVersion.version.desc())
        )
    ).tuples()
    ours = [r for r in rows.all() if (r[1] or "").startswith(f"plugin:{plugin}/")]
    found = [v for v, _, held in ours if bare(AgentSpec.model_validate(held)) == wanted]
    if not found:  # written by an earlier release of the platform, which composed the text otherwise
        found = [v for v, by, _ in ours if by == f"plugin:{plugin}/{agent.slug}@{entry.version}"]
    served = [v for v in found if agent.stable_version is None or v <= agent.stable_version]
    return (served[0] if served else None), bool(found) and not served


async def _move_pins(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    installation: AppInstallation,
    new: Release,
    plan: Plan,
) -> None:
    """The customer's agents at the revisions the version ships. A pin somebody set by hand stays."""
    rows = (
        await session.execute(
            select(WorkflowDef).where(WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True))
        )
    ).scalars()
    named = sorted(set().union(*(named_agents(workflow_model(row)) for row in list(rows)), set()))
    # The workflows of work that is still open: their agents keep a pin even when the version drops them.
    opened = (
        await session.execute(
            select(WorkflowDef)
            .join(WorkItem, WorkItem.workflow_def_id == WorkflowDef.id)
            .where(WorkItem.project_id == project.id, WorkItem.closed_at.is_(None))
        )
    ).scalars()
    still = set().union(*(named_agents(workflow_model(row)) for row in list(opened)), set())
    former = dict(installation.pins)
    pins: dict[str, int] = {}
    for slug in sorted(set(named) | set(former)):
        agent = (
            await session.execute(select(Agent).where(Agent.org_id == organisation.id, Agent.slug == slug))
        ).scalar_one_or_none()
        if agent is None:
            continue
        pin = (
            await session.execute(
                select(ProjectAgent).where(
                    ProjectAgent.project_id == project.id, ProjectAgent.agent_id == agent.id
                )
            )
        ).scalar_one_or_none()
        if pin is not None and pin.version != former.get(slug):
            if slug in former:
                pins[slug] = former[slug]
            continue  # moved by hand, or the project's own
        if slug not in named and slug not in still:
            if pin is not None:
                await session.delete(pin)
                plan.changes.append(f"agent `{slug}` no longer pinned")
            continue
        version = former.get(slug)
        if slug in new.agents:
            shipped, held_out = await _revision(
                session, organisation.id, installation.plugin, agent, new.agents[slug]
            )
            if held_out:
                raise conflict(
                    f"the revision of the agent `{slug}` that this version ships is kept out of production: "
                    "promote it, then move the customer again"
                )
            if shipped is None and pin is None:
                continue  # `pin_agents` below pins what a new customer would get
            version = shipped or version
        if version is None:
            continue
        if pin is None:
            session.add(
                ProjectAgent(
                    project_id=project.id,
                    org_id=organisation.id,
                    agent_id=agent.id,
                    version=version,
                    overrides={},
                )
            )
        elif pin.version != version:
            plan.changes.append(f"agent `{slug}`: revision {pin.version} → {version}")
            pin.version = version
        else:
            pins[slug] = version
            continue
        pins[slug] = version
        await audit.record(
            session,
            principal,
            "agent.pin",
            org_id=organisation.id,
            target_type="agent",
            target_id=agent.id,
            project=project.slug,
            version=version,
            channel=None,
        )
    await session.flush()
    others = await installations.pin_agents(session, principal, organisation, project, installation.plugin)
    for slug, version in others.items():
        pins.setdefault(slug, version)
    installation.pins = pins


async def _write(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    installation: AppInstallation,
    new: Release,
    plan: Plan,
) -> None:
    """Write what `plan` says, in the caller's transaction, which holds the files of `new`."""
    if plan.policy:
        current = await active_policy(session, project.id)
        parsed = parse_policy(new.policy, recorded=True)
        latest = (
            await session.execute(
                select(func.max(PolicyDef.version)).where(PolicyDef.project_id == project.id)
            )
        ).scalar()
        if current is not None:
            current.is_active = False
            await session.flush()
        session.add(
            PolicyDef(
                project_id=project.id,
                name=parsed.metadata.name,
                version=max(parsed.metadata.version, (latest or 0) + 1),
                yaml=new.policy,
                json_doc=parsed.model_dump(mode="json", exclude_none=True),
                is_active=True,
            )
        )
        await session.flush()
    for row in plan.retire:
        row.is_active = False
    delivered = new.delivered
    if delivered.agents or delivered.skills or delivered.extensions or delivered.knowledge:
        from ..installation import install_what_template_delivers

        await install_what_template_delivers(session, project, delivered, str(project.template_ref))
    for name, (source, read) in plan.publish.items():
        await publish_workflow(
            session,
            SYSTEM,
            project,
            source,
            source="template",
            expected_name=name,
            base_version=read,
        )
    # A schedule and a trigger name a workflow of the project, one published just above included.
    shipped: list[ScheduleConfig | TriggerConfig] = [*delivered.schedules, *delivered.triggers]
    await require_active_workflows(session, project.id, [e.workflow for e in shipped if e.workflow])
    if plan.openings:
        await _write_openings(session, principal, project, plan)
    if plan.routing:
        project.workflow_routing = new.routing
    if plan.default:
        project.default_workflow = new.default
    await _move_pins(session, principal, organisation, project, installation, new, plan)
    installation.plugin_digest, installation.plugin_version = new.digest, new.version
    installation.settings = plan.settings
    project.provision_state = {**(project.provision_state or {}), "inputs": plan.settings}
    await session.flush()


async def _write_openings(session: AsyncSession, principal: Principal, project: Project, plan: Plan) -> None:
    """The sections that move, checked with the whole configuration as a person's `PATCH` is, and audited
    as one."""
    before = dict(project.config or {})
    sections = {
        name: [entry.model_dump(mode="json", exclude_none=True) for entry in entries]
        for name, entries in plan.openings.items()
    }
    ProjectConfig.model_validate({**before, **sections})
    project.config = {**before, **sections}
    await audit.record(
        session,
        principal,
        "project.update",
        org_id=project.org_id,
        target_type="project",
        target_id=project.id,
        changes={name: {"before": before.get(name), "after": after} for name, after in sections.items()},
    )


async def _project_of(session: AsyncSession, project_id: str, *, hold: bool = False) -> Project:
    query = select(Project).where(Project.id == project_id).execution_options(populate_existing=True)
    if hold:
        query = query.with_for_update(key_share=True)
    return (await session.execute(query)).scalar_one()


async def _releases(
    session: AsyncSession, installation: AppInstallation, project: Project, target: str
) -> tuple[Release, Release]:
    repository = bool((((project.config or {}).get("delivery") or {}).get("repo") or {}).get("url"))
    old, new = [
        await release_of(
            session, installation.org_id, digest, installation.app_name, has_repository=repository
        )
        for digest in (installation.plugin_digest, target)
    ]
    return old, new


async def follow_live(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    installation: AppInstallation,
) -> None:
    """A customer made while a rollout of the app is under way is given its target version, in the
    installation's transaction. The lock is `start`'s: one sees the other."""
    app = f"{installation.plugin}/{installation.app_name}"
    await installations.lock(session, f"app-rollout:{organisation.id}:{app}")
    target = (
        await session.execute(
            select(AppRollout.to_digest).where(
                AppRollout.org_id == organisation.id, AppRollout.app == app, AppRollout.status.in_(LIVE)
            )
        )
    ).scalar_one_or_none()
    if target is None or target == installation.plugin_digest:
        return
    refused = (
        "customers are moving to a version this project cannot take: wait for the end of the version "
        "change, or stop it",
        "rollout_running",
    )
    await take_version(session, principal, organisation, project, installation, target, refused=refused)


async def take_version(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    project: Project,
    installation: AppInstallation,
    target: str,
    *,
    refused: tuple[str, str],
) -> None:
    """Move one installation to the version `target`, in the caller's transaction. `refused`: the words and
    the code of the 409 when the project cannot take it."""
    await versions.pin(session, organisation.id, target)
    old, new = await _releases(session, installation, project, target)
    plan = await _plan(session, project, installation, old, new, hold=True)
    if refusal := plan.refusal:
        raise conflict(f"{refused[0]} ({refusal[1]})", extra={"code": refused[1]})
    await _write(session, principal, organisation, project, installation, new, plan)


# ───────────────────────────── starting, continuing, stopping ─────────────────────────────


@dataclass
class _Customer:
    installation_id: str
    project_id: str
    slug: str
    project: str
    customer: str
    version: str
    digest: str
    open_work: int = 0


async def _customers(session: AsyncSession, org_id: str, plugin: str, app: str) -> list[_Customer]:
    rows = (
        await session.execute(
            select(AppInstallation, Project.slug)
            .join(Project, Project.id == AppInstallation.project_id)
            .where(
                AppInstallation.org_id == org_id,
                AppInstallation.plugin == plugin,
                AppInstallation.app_name == app,
                # A person's own app (ADR 0401): they alone move it.
                Project.app_person_id.is_(None),
            )
            .order_by(AppInstallation.slug)
        )
    ).tuples()
    found = [
        _Customer(
            row.id,
            row.project_id,
            row.slug,
            project,
            row.customer,
            row.plugin_version,
            row.plugin_digest,
        )
        for row, project in rows.all()
    ]
    counted = await session.execute(
        select(WorkItem.project_id, func.count(WorkItem.id))
        .where(WorkItem.project_id.in_([c.project_id for c in found]), WorkItem.closed_at.is_(None))
        .group_by(WorkItem.project_id)
    )
    work = dict(counted.tuples().all())
    for customer in found:
        customer.open_work = work.get(customer.project_id, 0)
    return found


def _ordered(
    selected: Sequence[_Customer], target: str, first: Sequence[str] | None
) -> tuple[list[_Customer], list[str]]:
    """The order of the pass, and who goes before it waits."""
    by_work = sorted(selected, key=lambda c: (c.open_work, c.slug))
    moving = [c for c in by_work if c.digest != target]
    by_slug = {c.slug: c for c in moving}
    unknown = sorted(set(first or ()) - {c.slug for c in selected})
    if unknown:
        raise unprocessable(f"`first` names customers the rollout does not move: {', '.join(unknown)}")
    wanted = [s for s in dict.fromkeys(first or ()) if s in by_slug]
    wanted = wanted or [c.slug for c in moving[:FIRST]]
    head = [by_slug[s] for s in wanted]
    return head + [c for c in by_work if c.slug not in wanted], wanted


async def start(
    session: AsyncSession,
    principal: Principal,
    org: str,
    *,
    app: str,
    version: str,
    only: Sequence[str] | None,
    first: Sequence[str] | None,
    dry_run: bool,
) -> dict[str, Any]:
    """`AppRollout`, in the caller's transaction; a `dry_run` rolls it back. The caller commits, then starts
    the workflow."""
    organisation = await organisation_by_slug(session, org)
    plugin, _, name = app.partition("/")
    async with confidential.unfiltered(session):
        if not dry_run:
            await installations.lock(session, f"app-rollout:{organisation.id}:{app}")
            running = await session.execute(
                select(AppRollout.id).where(
                    AppRollout.org_id == organisation.id, AppRollout.app == app, AppRollout.status.in_(LIVE)
                )
            )
            if running.first() is not None:
                raise conflict(
                    f"a version change of `{app}` is already under way: wait for its end, or stop it",
                    extra={"code": "rollout_running"},
                )
        target = await _digest_of(session, organisation.id, plugin, name, version)
        found = await _customers(session, organisation.id, plugin, name)
        if only is not None:
            # An empty selection is nobody, never "every customer".
            if not only:
                raise unprocessable("`installations` names no customer: leave it out to move every one")
            unknown = sorted(set(only) - {c.slug for c in found})
            if unknown:
                raise not_found("App", ", ".join(unknown)[:200])
            selected = [c for c in found if c.slug in set(only)]
        else:
            selected = [c for c in found if c.digest != target]
        if not dry_run and len(selected) > 1 and not _fleet():
            raise _several_refused()
        if len(selected) > MOST:
            raise unprocessable(f"a rollout takes {MOST} customers at most: name them in `installations`")
        ordered, head = _ordered(selected, target, first)
        if dry_run:
            steps = [await _try(session, principal, organisation, c, target) for c in ordered]
            answer = _answer(None, app, version, "planned", principal.email, None, None, steps)
            await session.rollback()
            return {**answer, "dry_run": True}

        await _checked(session, principal, org, app, version, sum(c.digest != target for c in ordered))
        await versions.pin(session, organisation.id, target)
        moving = any(c.digest != target for c in ordered)
        rollout = AppRollout(
            org_id=organisation.id,
            app=app,
            to_version=version,
            to_digest=target,
            status="planned" if moving else "done",
            first=head,
            started_by=principal.user_id,
            started_at=utcnow(),
            ended_at=None if moving else utcnow(),
        )
        session.add(rollout)
        await session.flush()
        for position, customer in enumerate(ordered):
            session.add(
                AppRolloutStep(
                    org_id=organisation.id,
                    rollout_id=rollout.id,
                    installation_id=customer.installation_id,
                    position=position,
                    first=customer.slug in head,
                    from_version=customer.version,
                    status="unchanged" if customer.digest == target else "planned",
                )
            )
        await _record(session, principal, "app.rollout.start", rollout, customers=len(ordered), first=head)
        await publish(session, rollout)
        await session.flush()
        (described,) = await describe(session, [rollout])
    return described


async def _try(
    session: AsyncSession,
    principal: Principal,
    organisation: Organization,
    customer: _Customer,
    target: str,
) -> dict[str, Any]:
    """One customer of a `dry_run`: the move, made inside a savepoint that is undone."""
    step: dict[str, Any] = {
        "installation": customer.slug,
        "project": customer.project,
        "customer": customer.customer,
        "from_version": customer.version,
        "status": "unchanged",
        "changes": [],
        "blocked_by": [],
        "missing": [],
    }
    if customer.digest == target:
        return step
    savepoint = await session.begin_nested()
    try:
        installation = (
            await session.execute(
                select(AppInstallation)
                .where(AppInstallation.id == customer.installation_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        project = await _project_of(session, customer.project_id)
        old, new = await _releases(session, installation, project, target)
        plan = await _plan(session, project, installation, old, new, hold=False)
        step |= {"status": "planned", "changes": plan.changes, "blocked_by": plan.blocked}
        if refusal := plan.refusal:
            step |= {"status": "failed", "code": refusal[0], "detail": refusal[1]}
        else:
            await _write(session, principal, organisation, project, installation, new, plan)
            await installations.refresh(session, installation)
            step |= {"changes": list(plan.changes), "missing": list(installation.missing)}
    except ApiError as refused:
        step |= {"status": "failed", "code": "error", "detail": str(refused.detail)}
    finally:
        await savepoint.rollback()
    return step


async def control(
    session: AsyncSession, principal: Principal, org: str, rollout_id: str, action: str
) -> dict[str, Any]:
    """`continue` after the first customers, or `stop`: what is done stays done, what is not begun is not."""
    organisation = await organisation_by_slug(session, org)
    async with confidential.unfiltered(session):
        rollout = await _one(session, organisation.id, rollout_id, hold=True)
        if action == "continue":
            if rollout.status != "waiting":
                raise conflict(
                    f"this version change is `{rollout.status}`: only one that waits is continued",
                    extra={"code": "rollout_not_waiting"},
                )
            if await _count(session, rollout.id) > 1 and not _fleet():
                raise _several_refused()
            left = await _count(session, rollout.id, status="planned")
            await _checked(session, principal, org, rollout.app, rollout.to_version, left)
            rollout.status, rollout.first = "running", []
        else:
            if rollout.status not in LIVE:
                raise conflict(
                    f"this version change is `{rollout.status}`: it is over", extra={"code": "rollout_over"}
                )
            await _stop(session, rollout)
        await _record(session, principal, f"app.rollout.{action}", rollout)
        await publish(session, rollout)
        await session.flush()
        (described,) = await describe(session, [rollout])
    return described


async def _stop(session: AsyncSession, rollout: AppRollout, why: str | None = None) -> None:
    """Who is not begun is not moved; a step that runs ends."""
    rollout.status, rollout.ended_at = "stopped", utcnow()
    planned = await session.execute(
        select(AppRolloutStep)
        .where(AppRolloutStep.rollout_id == rollout.id, AppRolloutStep.status == "planned")
        .with_for_update()
    )
    for step in planned.scalars():
        step.status = "skipped"
        if why is not None:
            step.code, step.detail = "error", why
    await session.flush()


async def _checked(
    session: AsyncSession, principal: Principal, org: str, app: str, version: str, customers: int
) -> None:
    """The gesture `app.rollout`, before anything moves (S112-67)."""
    target = {"app": app, "version": version, "customers": customers}
    await check_gesture(session, GestureRequest("app.rollout", org, principal, target))


async def _count(session: AsyncSession, rollout_id: str, *, status: str | None = None) -> int:
    query = select(func.count(AppRolloutStep.id)).where(AppRolloutStep.rollout_id == rollout_id)
    if status is not None:
        query = query.where(AppRolloutStep.status == status)
    return int((await session.execute(query)).scalar_one())


async def _one(session: AsyncSession, org_id: str, rollout_id: str, *, hold: bool = False) -> AppRollout:
    query = (
        select(AppRollout)
        .where(AppRollout.org_id == org_id, AppRollout.id == rollout_id)
        .execution_options(populate_existing=True)
    )
    if hold:
        query = query.with_for_update()
    found = (await session.execute(query)).scalar_one_or_none()
    if found is None:
        raise not_found("Rollout", rollout_id[:64])
    return found


async def _record(
    session: AsyncSession, principal: Principal, action: str, rollout: AppRollout, **payload: Any
) -> None:
    await audit.record(
        session,
        principal,
        action,
        org_id=rollout.org_id,
        target_type="app_rollout",
        target_id=rollout.id,
        app=rollout.app,
        version=rollout.to_version,
        **payload,
    )


async def publish(session: AsyncSession, rollout: AppRollout) -> None:
    """`tranibor.app.rollout_updated`, for the organisation's stream: it leaves at the commit."""
    await broadcast(
        session,
        TraniborEvent.emit(
            EventType.APP_ROLLOUT_UPDATED,
            source="/tranibor/api",
            subject=rollout.id,
            org_id=rollout.org_id,
            rollout_id=rollout.id,
            status=rollout.status,
        ),
    )


# ───────────────────────────── reading ─────────────────────────────


def _aware(moment: datetime | None) -> datetime | None:
    if moment is None or moment.tzinfo is not None:
        return moment
    return moment.replace(tzinfo=UTC)


def _answer(
    rollout_id: str | None,
    app: str,
    version: str,
    status: str,
    started_by: str | None,
    started_at: datetime | None,
    ended_at: datetime | None,
    steps: list[dict[str, Any]],
) -> dict[str, Any]:
    counts = dict.fromkeys(("planned", "running", "done", "unchanged", "failed", "skipped"), 0)
    for step in steps:
        counts[step["status"]] += 1
    return {
        "id": rollout_id,
        "app": app,
        "to_version": version,
        "status": status,
        "started_by": started_by,
        "started_at": _aware(started_at),
        "ended_at": _aware(ended_at),
        "counts": counts,
        "steps": steps,
    }


async def describe(session: AsyncSession, rollouts: Sequence[AppRollout]) -> list[dict[str, Any]]:
    """`AppRollout` for each row, every customer of it: call inside `confidential.unfiltered`."""
    steps: dict[str, list[dict[str, Any]]] = {r.id: [] for r in rollouts}
    rows = await session.execute(
        select(AppRolloutStep, AppInstallation.slug, AppInstallation.customer, Project.slug)
        .join(AppInstallation, AppInstallation.id == AppRolloutStep.installation_id)
        .join(Project, Project.id == AppInstallation.project_id)
        .where(AppRolloutStep.rollout_id.in_(list(steps)))
        .order_by(AppRolloutStep.position)
        .execution_options(populate_existing=True)
    )
    for step, slug, customer, project in rows.tuples():
        steps[step.rollout_id].append(
            {
                "installation": slug,
                "project": project,
                "customer": customer,
                "from_version": step.from_version,
                "status": step.status,
                "changes": step.changes or [],
                "blocked_by": step.blocked_by or [],
                "missing": step.missing or [],
                "code": step.code,
                "detail": step.detail,
            }
        )
    who = dict(
        (
            await session.execute(
                select(User.id, User.email).where(User.id.in_([r.started_by for r in rollouts]))
            )
        )
        .tuples()
        .all()
    )
    return [
        _answer(
            r.id,
            r.app,
            r.to_version,
            r.status,
            who.get(r.started_by or ""),
            r.started_at,
            r.ended_at,
            steps[r.id],
        )
        for r in rollouts
    ]


async def one(session: AsyncSession, org: str, rollout_id: str) -> dict[str, Any]:
    organisation = await organisation_by_slug(session, org)
    async with confidential.unfiltered(session):
        (described,) = await describe(session, [await _one(session, organisation.id, rollout_id)])
    return described


async def listed(session: AsyncSession, org: str, page: Any) -> tuple[list[dict[str, Any]], PageMeta]:
    """Newest first."""
    from ...keyset import keyset_page

    organisation = await organisation_by_slug(session, org)
    async with confidential.unfiltered(session):
        rows, meta = await keyset_page(
            session,
            select(AppRollout).where(AppRollout.org_id == organisation.id),
            sort=AppRollout.started_at,
            tiebreak=AppRollout.id,
            page=page,
        )
        described = await describe(session, rows)
    return described, meta


# ───────────────────────────── the workflow ─────────────────────────────


async def wake(org_id: str, org_slug: str, rollout_id: str, *, signal: bool = True) -> None:
    """Start the pass of a rollout, or tell the one that runs to read its rows again. After the commit.
    Never raises: the rows are there, and reading the rollout asks again."""
    from ...temporal import get_temporal

    payload = {"rollout_id": rollout_id, "org": org_slug, "org_id": org_id}
    try:
        with organisation_scope(org_id):
            gateway = get_temporal()
            send = gateway.signal_app_rollout if signal else gateway.start_app_rollout
            await send(workflow_id(org_slug, rollout_id), payload)
    except Exception as error:
        log.warning("apps.rollout_not_woken", rollout=rollout_id, error=type(error).__name__)


async def unfinished() -> list[tuple[str, str, str]]:
    """(organisation id, slug, rollout) of every pass that should be running: for a worker that starts."""
    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(AppRollout.org_id, Organization.slug, AppRollout.id)
            .join(Organization, Organization.id == AppRollout.org_id)
            .where(AppRollout.status.in_(LIVE))
        )
        return list(rows.tuples().all())


async def next_wave(org_slug: str, rollout_id: str) -> dict[str, Any]:
    """What the pass does now: `running` with the steps to move, `waiting`, `stopped` or `done`."""
    async with session_scope(orgs=[org_slug]) as session, confidential.unfiltered(session):
        organisation = await organisation_by_slug(session, org_slug)
        try:
            rollout = await _one(session, organisation.id, rollout_id, hold=True)
        except ApiError:
            return {"status": "done", "steps": []}
        if rollout.status not in LIVE:
            return {"status": rollout.status, "steps": []}
        steps = list(
            (
                await session.execute(
                    select(AppRolloutStep)
                    .where(AppRolloutStep.rollout_id == rollout.id)
                    .order_by(AppRolloutStep.position)
                )
            ).scalars()
        )
        pending = [s for s in steps if s.status in _PENDING]
        failed = sum(1 for s in steps if s.status == "failed")
        head = [s for s in pending if s.first]
        was = rollout.status
        wave: list[AppRolloutStep] = []
        if not pending:
            rollout.status, rollout.ended_at = "done", utcnow()
        elif len(steps) > 1 and not _fleet():
            await _stop(session, rollout, f"the edition's feature `{FEATURE}` is gone: the pass ended")
        elif failed * 5 > len(steps):
            await _stop(session, rollout, f"{failed} of {len(steps)} customers failed: the pass stopped")
        elif rollout.first and not head:
            rollout.status = "waiting"
        else:
            rollout.status = "running"
            wave = (head if rollout.first else pending)[:WAVE]
        if rollout.status != was:
            await publish(session, rollout)
        return {"status": rollout.status, "steps": [s.id for s in wave]}


def _passing(error: BaseException) -> bool:
    """A failure of the database, not of this customer: the move is tried again."""
    if isinstance(error, OperationalError | InterfaceError):
        return True
    return isinstance(error, DBAPIError) and (
        error.connection_invalidated or getattr(error.orig, "sqlstate", None) in _AGAIN
    )


async def move_customer(org_slug: str, rollout_id: str, step_id: str) -> str:
    """One customer. Doing it again after it was done does nothing. Returns the step's status."""
    async with session_scope(orgs=[org_slug]) as session:
        step = await _step(session, rollout_id, step_id)
        if step is None or step.status not in _PENDING:
            return step.status if step is not None else "skipped"
        rollout = (await session.execute(select(AppRollout).where(AppRollout.id == rollout_id))).scalar_one()
        # A stop has already skipped who was not begun. A feature lost since the wave was chosen begins
        # nobody either: `next_wave` ends the pass.
        if step.status == "planned":
            if await _count(session, rollout_id) > 1 and not _fleet():
                return step.status
            step.status = "running"
            await publish(session, rollout)
    try:
        return await _move(org_slug, rollout_id, step_id)
    except Exception as error:
        if _passing(error):
            raise
        if isinstance(error, ApiError):
            said = str(error.detail)
        else:
            log.exception("apps.rollout_step", rollout=rollout_id, step=step_id)
            said = f"the move failed ({type(error).__name__}): nothing was changed"
        async with session_scope(orgs=[org_slug]) as session:
            step = await _step(session, rollout_id, step_id)
            if step is None or step.status != "running":
                return step.status if step is not None else "skipped"
            await _settle(session, step, "failed", code="error", detail=said)
        return "failed"


async def _step(session: AsyncSession, rollout_id: str, step_id: str) -> AppRolloutStep | None:
    query = (
        select(AppRolloutStep)
        .where(AppRolloutStep.id == step_id, AppRolloutStep.rollout_id == rollout_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return (await session.execute(query)).scalar_one_or_none()


async def _starter(session: AsyncSession, rollout: AppRollout) -> Principal:
    """Who the audit names: the person who started the pass."""
    user = await session.get(User, rollout.started_by) if rollout.started_by else None
    return Principal(user_id=user.id, email=user.email) if user is not None else SYSTEM


async def _settle(
    session: AsyncSession,
    step: AppRolloutStep,
    status: str,
    *,
    code: str | None = None,
    detail: str | None = None,
) -> None:
    """The step's outcome, its line of audit and the event, in the transaction of what it did."""
    step.status, step.code, step.detail = status, code, detail
    rollout = (await session.execute(select(AppRollout).where(AppRollout.id == step.rollout_id))).scalar_one()
    await audit.record(
        session,
        await _starter(session, rollout),
        "app.rollout.customer",
        org_id=step.org_id,
        target_type="app_installation",
        target_id=step.installation_id,
        rollout=rollout.id,
        app=rollout.app,
        version=rollout.to_version,
        from_version=step.from_version,
        status=status,
        code=code,
    )
    await publish(session, rollout)


async def _move(org_slug: str, rollout_id: str, step_id: str) -> str:
    async with session_scope(orgs=[org_slug]) as session, confidential.unfiltered(session):
        organisation = await organisation_by_slug(session, org_slug)
        rollout = await _one(session, organisation.id, rollout_id)
        # First: the files stay until this commits.
        await versions.pin(session, organisation.id, rollout.to_digest)
        installation_id = (
            await session.execute(select(AppRolloutStep.installation_id).where(AppRolloutStep.id == step_id))
        ).scalar_one()
        installation = (
            await session.execute(
                select(AppInstallation)
                .where(AppInstallation.id == installation_id)
                .with_for_update(key_share=True)
            )
        ).scalar_one()
        step = await _step(session, rollout_id, step_id)
        if step is None or step.status != "running":
            return step.status if step is not None else "skipped"
        if installation.plugin_digest == rollout.to_digest:
            await _settle(session, step, "unchanged")
            return step.status
        if installation.plugin_version != step.from_version:
            said = f"the customer is on {installation.plugin_version} now, not {step.from_version}"
            await _settle(session, step, "skipped", code="version_changed", detail=said)
            return step.status
        project = await _project_of(session, installation.project_id, hold=True)
        old, new = await _releases(session, installation, project, rollout.to_digest)
        plan = await _plan(session, project, installation, old, new, hold=True)
        step.blocked_by = plan.blocked
        if refusal := plan.refusal:
            step.changes = []
            await _settle(session, step, "failed", code=refusal[0], detail=refusal[1])
            return step.status
        principal = await _starter(session, rollout)
        await _write(session, principal, organisation, project, installation, new, plan)
        await installations.refresh(session, installation)
        step.changes, step.missing = list(plan.changes), list(installation.missing)
        await _settle(session, step, "done")
        return step.status


__all__ = [
    "control",
    "follow_live",
    "listed",
    "move_customer",
    "next_wave",
    "one",
    "start",
    "unfinished",
    "wake",
]
