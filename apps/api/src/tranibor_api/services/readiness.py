# SPDX-License-Identifier: Apache-2.0
"""What a project still lacks to run, computed from stored state (S40-06).

`load_facts` reads everything once; each `item_*` function is pure over the resulting `Facts`, so a
unit test needs no database. Nothing here calls the network except one probe: when an active workflow
declares a file output, the
object store is asked once (a `HEAD` on its bucket, 5 s at most, cached for a minute) because a store
that cannot be written to is otherwise found by the first run that writes a file (S38-13c). A connector's
state is the one its last test left, which keeps the read fast and lets the CLI and the MCP door show the
same list as the console.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import yaml
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.project_repository import with_project_repository
from tranibor_adapters.storage import ObjectStoreError
from tranibor_contracts import (
    ARTIFACT_TYPES,
    ATTACHMENTS_INPUT,
    AgentActor,
    ProjectConfig,
    Workflow,
)
from tranibor_core import ModelResolutionError, backend_enabled, checksum, parse_workflow
from tranibor_core import ValidationError as WorkflowInvalid
from tranibor_core.models import (
    BY_SIZE,
    BY_SIZE_MAP,
    IMAGE_MEDIA_TYPES,
    KNOWN_BACKEND_NAMES,
    PROFILE_PREFIX,
    ModelResolver,
    reads_images,
)
from tranibor_core.production import is_personal

from ..config import get_settings
from ..db.models import (
    BackendRegistryRow,
    Connector,
    ConnectorOperation,
    Membership,
    ModelCatalogueRow,
    ModelProfileRow,
    Organization,
    OrgConnector,
    Project,
    WorkflowDef,
    WorkItem,
)
from ..errors import ApiError
from ..object_store import object_store
from ..schemas.readiness import ProjectReadiness, ReadinessFix, ReadinessItem, ReadinessSummary
from . import github_app
from .agents import AgentUnavailable, resolve_agent
from .catalogue_rights import SELECTED_PROJECTS, enabled_ids, name_in, serves
from .definitions import active_policy, policy_model, workflow_model
from .human_groups import groups_known_in, unknown_group_warnings
from .mcp_gateway import stored as stored_gateway
from .model_catalogue import load_policy
from .spaces import capabilities
from .templates import shipped_workflows, template_manifest
from .workflow_catalogue import parse_origin

#: A test older than this is worth running again.
STALE_TEST = timedelta(days=7)
#: Connector types that stand in for the real thing.
STAND_INS = {"demo", "fake"}
#: Capabilities the deployment provides when a project does not configure one: the executor
#: (`TRANIBOR_EXECUTOR_KIND`), the gateway, the memory service, and the internal tracker.
PROVIDED_BY_THE_DEPLOYMENT = frozenset({"runtime", "gateway", "memory", "tracker"})
#: Secret fields that never block a connector: a webhook secret only matters once GitHub can reach us.
OPTIONAL_SECRETS = {"webhook_secret"}

#: The core's kinds; an extension's slot names its own (`AdapterSlot.title`: the `software-delivery`
#: plugin's source control, CI and CD).
CAPABILITY_TITLES = {
    "tracker": "Tracker",
    "runtime": "Agent runtime",
    "gateway": "Model gateway",
    "memory": "Memory",
    "notify": "Notifications",
}


@dataclass(frozen=True)
class ConnectorFact:
    kind: str
    type: str
    status: str
    last_check_at: datetime | None
    last_error: str | None
    config: dict[str, Any]
    #: secret fields the type declares and the connector needs
    secrets_expected: tuple[str, ...] = ()
    #: those that are set (a sealed value that exists, or a reference)
    secrets_set: frozenset[str] = frozenset()


@dataclass(frozen=True)
class ObjectStoreFact:
    """What the probe of the object store found: `error` is None when the store answered."""

    error: str | None = None


@dataclass(frozen=True)
class WebhookReachFact:
    """What the probe of a personal installation's own relay hostname found (ADR 0244 §10).

    `reached` is true when a webhook path answered by this API (a 404 problem document for an organisation
    that does not exist); `internal_open` when the run's API did not answer 404 there. `error` says why
    nothing answered, None when something did."""

    host: str
    reached: bool = False
    internal_open: bool = False
    error: str | None = None


@dataclass(frozen=True)
class RuntimeFact:
    """The project's policy asks for a sandboxed runtime and the deployment's RuntimeClass is known.

    `refusal` is the message a run would be refused with (`runtime_class_refusal` for the warm pool,
    `policy_runtime_refusal` for every executor), None when the run gets it. `executor` is the project's
    executor; `pod_class` the class its pods name, when the item says it."""

    asked: str
    refusal: str | None = None
    executor: str = "agent_sandbox"
    pod_class: str | None = None


@dataclass(frozen=True)
class IsolationFact:
    """The deployment runs every agent in a container of its own (ADR 0146) and the project's executor is
    known. `refusal` is the executor's own message (`agent_isolation_refusal`), None when it can."""

    executor: str
    refusal: str | None = None
    #: The operator named the opt-out (`TRANIBOR_AGENT_ISOLATION=none-accepted`, ADR 0222): in staging or
    #: prod the agent runs beside the runner's credentials, by decision.
    accepted: bool = False
    #: The second executor a run under `container` goes to because `executor` cannot isolate its agent and
    #: this one can (`runner.customImageExecutor`, S87-02); None when `executor` keeps its runs.
    routed_to: str | None = None


@dataclass(frozen=True)
class TemplateWorkflowFact:
    """An active workflow the project received from its template, against what the template ships now.

    Both checksums are computed now, by the same parser, from the stored YAML and from the template's
    file: a parser that learnt a new default does not make every stored copy look different."""

    name: str
    #: the project's active version of it
    version: int
    stored: str
    shipped: str
    #: where the template takes it from (`workflows/campaign.yaml`, `template:default-simple@1`)
    ref: str


@dataclass(frozen=True)
class ResponsibleFact:
    """Who the project's tech lead is now, who its settings name, and how many open work items have nobody."""

    tech_lead: str | None
    named: str | None = None
    unheld: int = 0


@dataclass(frozen=True)
class Facts:
    slug: str
    status: str
    provision_failure: str | None
    config: ProjectConfig
    #: names of the active workflows, and the default one
    workflows: tuple[str, ...]
    default_workflow: str | None
    #: (capability, reasons) as `requirements` derives them
    requirements: tuple[tuple[str, tuple[str, ...]], ...]
    connectors: dict[str, ConnectorFact]
    #: capabilities the deployment provides on its own
    provided: frozenset[str]
    #: does the deployment have a GitHub App; (kind, owner, claimed) of each GitHub connector
    github_app: bool = False
    github_owners: tuple[tuple[str, str, bool], ...] = ()
    #: the backends a project may use here (deployment list and the platform catalogue)
    usable_backends: frozenset[str] = frozenset({"claude-code"})
    #: profiles named by the active workflows that no project or platform profile defines
    profiles_unknown: tuple[str, ...] = ()
    #: profiles that resolve but have no eval for the default backend
    profiles_unvalidated: tuple[str, ...] = ()
    profiles_used: int = 0
    #: (workflow, model) of each step that reads the files of a workflow taking images, on a model the
    #: organisation's catalogue says reads none (S112-36), sorted
    image_blind_models: tuple[tuple[str, str], ...] = ()
    ticket_budget_set: bool = False
    daily_budget_set: bool = False
    has_owner: bool = False
    #: Who answers for the work items nobody is named for (ADR 0403); `None` in a space, whose owner does.
    responsible: ResponsibleFact | None = None
    unknown_groups: tuple[str, ...] = ()
    #: findings or memory reviews announce themselves to the notification channel
    announces: bool = False
    work_items: int = 0
    #: names of the outputs an active workflow declares with a file type (kept in the object store)
    file_outputs: tuple[str, ...] = ()
    #: the probe of the object store; None when no workflow declares a file output (nothing asked)
    object_store: ObjectStoreFact | None = None
    #: the policy's RuntimeClass against the warm pool's; None when nothing is asked, the pool is not
    #: the executor in use, or the deployment did not say which RuntimeClass it runs
    runtime: RuntimeFact | None = None
    #: the deployment's `container` isolation against the project's executor; None under `process`, under
    #: the fakes, or when nothing is asked
    isolation: IsolationFact | None = None
    #: the template the project was made from, and its workflows still marked `source: template`;
    #: empty when there is no template or it cannot be read any more (nothing is judged then)
    template: str | None = None
    template_workflows: tuple[TemplateWorkflowFact, ...] = ()
    #: the active workflows adopted from the catalogue (ADR 0111): (name, origin, version it offers now,
    #: None when the entry is gone)
    adopted: tuple[tuple[str, str, int | None], ...] = ()
    #: the mode of the organisation's MCP gateway (ADR 0105); None when none is configured
    mcp_gateway_mode: str | None = None
    #: the probe of the installation's relay hostname; None outside a personal installation that has one
    webhook_reach: WebhookReachFact | None = None
    #: sorted names of the organisation's direct `mcp` connectors this project can reach (not a
    #: plugin's server, ADR 0096)
    direct_mcp_connectors: tuple[str, ...] = ()
    #: `connector/operation` of each operation this project can reach that a change of its definition closed
    #: and that waits for a person (ADR 0254 §5), sorted
    drifted_operations: tuple[str, ...] = ()
    #: (effect, workflow) of each governed effect an active workflow's transition asks for, sorted
    workflow_effects: tuple[tuple[str, str], ...] = ()
    #: (profile, connector) of each plugin server this project can reach, by what it implements, sorted
    profile_connectors: tuple[tuple[str, str], ...] = ()
    now: datetime = field(default_factory=lambda: datetime.now(UTC))


def _fix(slug: str, anchor: str, by: str = "project_owner", *, page: str = "settings") -> ReadinessFix:
    return ReadinessFix(href=f"/p/{slug}/{page}" + (f"#{anchor}" if anchor else ""), by=by)


def _item(id_: str, section: str, title: str, state: str, detail: str, fix: ReadinessFix) -> ReadinessItem:
    return ReadinessItem(id=id_, section=section, title=title, state=state, detail=detail, fix=fix)


# ───────────────────────────── the items: pure functions over Facts ─────────────────────────────


def item_provisioned(f: Facts) -> list[ReadinessItem]:
    fix = _fix(f.slug, "general")
    if f.status == "active":
        return [_item("provisioned", "general", "Project provisioned", "done", "provisioning ran.", fix)]
    if f.status == "provisioning":
        return [
            _item("provisioned", "general", "Project provisioned", "todo", "provisioning is running.", fix)
        ]
    why = f" Provisioning failed at: {f.provision_failure}." if f.provision_failure else ""
    gesture = "resume it" if f.status == "suspended" else "activate it"
    return [
        _item(
            "provisioned",
            "general",
            "Project provisioned",
            "todo",
            f"the project is {f.status}: nothing runs until it is active.{why} "
            f"Settings › General: {gesture}.",
            fix,
        )
    ]


def item_workflow(f: Facts) -> list[ReadinessItem]:
    title = "A workflow published"
    fix = ReadinessFix(href=f"/p/{f.slug}/workflows", by="project_owner")
    if not f.workflows:
        return [
            _item(
                "workflow",
                "general",
                title,
                "todo",
                "a request has nowhere to go until a workflow exists.",
                fix,
            )
        ]
    if f.default_workflow is None or f.default_workflow not in f.workflows:
        return [
            _item(
                "workflow",
                "general",
                title,
                "check",
                "no active workflow is the default: a request that names none has nowhere to go.",
                fix,
            )
        ]
    return [
        _item(
            "workflow",
            "general",
            title,
            "done",
            f"{len(f.workflows)} active, `{f.default_workflow}` by default.",
            fix,
        )
    ]


def need_a_repository() -> frozenset[str]:
    """Capabilities that only make sense for a project with a repository: the slots extensions declare so
    (`AdapterSlot.needs_workspace`: the `software-delivery` plugin's `scm`, `ci` and `cd`)."""
    from tranibor_adapters.registry import adapter_slots

    return frozenset(kind for kind, slot in adapter_slots().items() if slot.needs_workspace)


def capability_title(capability: str) -> str:
    from tranibor_adapters.registry import adapter_slots

    slot = adapter_slots().get(capability)
    return CAPABILITY_TITLES.get(capability) or (slot.title if slot and slot.title else capability.title())


def _connector_item(f: Facts, capability: str, reasons: tuple[str, ...]) -> ReadinessItem:
    title = f"{capability_title(capability)} connected"
    why = reasons[0] if reasons else "a workflow needs it"
    id_ = f"connector-{capability}"
    connector = f.connectors.get(capability)
    platform = capability in f.provided
    fix = _fix(f.slug, "connections", "platform_operator" if platform else "project_owner")
    if connector is None:
        if platform:
            return _item(id_, "connections", title, "done", "provided by the platform.", fix)
        if capability in need_a_repository() and not _has_repository(f):
            # The project has no repository: connecting one is a choice, not the only way out.
            return _item(
                id_,
                "connections",
                title,
                "todo",
                f"{why}; none is configured. A project without a repository makes default a workflow "
                "that does not deliver code, such as `default-request`.",
                _workflow_without_repository(f),
            )
        return _item(id_, "connections", title, "todo", f"{why}; none is configured.", fix)
    if connector.type in STAND_INS:
        return _item(
            id_, "connections", title, "check", f"`{connector.type}` is a stand-in, not the real thing.", fix
        )
    if connector.status == "ok":
        return _item(id_, "connections", title, "done", f"`{connector.type}`, last test passed.", fix)
    if connector.status == "unknown":
        return _item(id_, "connections", title, "check", f"`{connector.type}` was never tested.", fix)
    error = f": {connector.last_error}" if connector.last_error else ""
    return _item(id_, "connections", title, "todo", f"`{connector.type}` failed its last test{error}.", fix)


def item_connectors(f: Facts) -> list[ReadinessItem]:
    return [_connector_item(f, capability, reasons) for capability, reasons in f.requirements]


def item_connector_secrets(f: Facts) -> list[ReadinessItem]:
    items: list[ReadinessItem] = []
    for kind, connector in sorted(f.connectors.items()):
        missing = [s for s in connector.secrets_expected if s not in connector.secrets_set]
        if not connector.secrets_expected:
            continue
        title = f"{CAPABILITY_TITLES.get(kind, kind.title())} secrets set"
        fix = _fix(f.slug, "connections")
        id_ = f"connector-{kind}-secrets"
        if missing:
            items.append(_item(id_, "connections", title, "todo", f"not set: {', '.join(missing)}.", fix))
        else:
            items.append(_item(id_, "connections", title, "done", "every secret field is set.", fix))
    return items


def item_mcp_gateway(f: Facts) -> list[ReadinessItem]:
    if f.mcp_gateway_mode is None:
        return []
    title = "MCP gateway"
    fix = ReadinessFix(href="/connectors/installed", by="org_admin")
    if f.mcp_gateway_mode == "required" and f.direct_mcp_connectors:
        names = ", ".join(f.direct_mcp_connectors)
        detail = (
            "the organisation's MCP gateway is required; these direct MCP connectors are refused: "
            f"{names} — declare them as `mcp-gateway` connectors."
        )
        return [_item("mcp_gateway", "connections", title, "todo", detail, fix)]
    if f.mcp_gateway_mode == "off":
        detail = "the organisation's MCP gateway is off: its servers are refused."
        return [_item("mcp_gateway", "connections", title, "check", detail, fix)]
    detail = "MCP servers go through the organisation's gateway."
    return [_item("mcp_gateway", "connections", title, "done", detail, fix)]


def item_drifted_operations(f: Facts) -> list[ReadinessItem]:
    """An operation its server changed is closed until an administrator reads the difference and reopens it
    (ADR 0254 §3, §5): the project still runs, without it."""
    if not f.drifted_operations:
        return []
    names = ", ".join(f.drifted_operations)
    detail = (
        "closed because their server changed their definition, until an administrator reviews the change "
        f"and reopens them: {names}."
    )
    fix = ReadinessFix(href="/connectors/installed", by="org_admin")
    return [_item("drifted-operations", "connections", "Changed tools", "check", detail, fix)]


def item_github_app(f: Facts) -> list[ReadinessItem]:
    items: list[ReadinessItem] = []
    for kind, owner, claimed in f.github_owners:
        id_ = f"github-app-{kind}"
        title = "GitHub App installed on the repository's owner"
        fix = _fix(f.slug, "connections")
        if not f.github_app:
            items.append(
                _item(id_, "connections", title, "not_needed", "this deployment has no GitHub App.", fix)
            )
        elif claimed:
            items.append(
                _item(
                    id_,
                    "connections",
                    title,
                    "done",
                    f"installed on `{owner}`, claimed by this organisation.",
                    fix,
                )
            )
        else:
            items.append(
                _item(
                    id_,
                    "connections",
                    title,
                    "todo",
                    f"the Tranibor GitHub App is not installed on `{owner}` for this organisation.",
                    fix,
                )
            )
    return items


def item_stale_tests(f: Facts) -> list[ReadinessItem]:
    items: list[ReadinessItem] = []
    for kind, connector in sorted(f.connectors.items()):
        if connector.status != "ok" or connector.last_check_at is None:
            continue
        checked = connector.last_check_at
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=UTC)
        if f.now - checked > STALE_TEST:
            days = (f.now - checked).days
            items.append(
                _item(
                    f"connector-{kind}-stale",
                    "connections",
                    f"{CAPABILITY_TITLES.get(kind, kind.title())} tested recently",
                    "check",
                    f"the last test passed {days} days ago: test it again.",
                    _fix(f.slug, "connections"),
                )
            )
    return items


#: What an extension's readiness item builds with (`extensions.declare_readiness_item`).
def readiness_item(
    id_: str, section: str, title: str, state: str, detail: str, fix: ReadinessFix
) -> ReadinessItem:
    return _item(id_, section, title, state, detail, fix)


def settings_fix(slug: str, anchor: str, by: str = "project_owner") -> ReadinessFix:
    return _fix(slug, anchor, by)


def has_repository(f: Facts) -> bool:
    return _has_repository(f)


def workflow_without_repository(f: Facts) -> ReadinessFix:
    return _workflow_without_repository(f)


def _has_repository(f: Facts) -> bool:
    repo = f.config.delivery_section.repo
    return bool(repo and repo.url)


def _workflow_without_repository(f: Facts) -> ReadinessFix:
    """The way out for a project with no repository (ADR 0110 §4): publish `default-request` and make it
    the default in one gesture; once it is published, the Workflows page, where it is made the default."""
    if "default-request" in f.workflows:
        return ReadinessFix(href=f"/p/{f.slug}/workflows", by="project_owner")
    return ReadinessFix(
        href=f"/p/{f.slug}/workflows/new?template=default-request&default=1", by="project_owner"
    )


def item_backend(f: Facts) -> list[ReadinessItem]:
    backend = f.config.agent.default_backend
    fix = _fix(f.slug, "agents")
    usable = ", ".join(sorted(f.usable_backends)) or "none"
    if backend in f.usable_backends:
        return [_item("backend", "agents", "Agent backend usable", "done", f"`{backend}`.", fix)]
    return [
        _item(
            "backend",
            "agents",
            "Agent backend usable",
            "todo",
            f"`{backend}` is not enabled on this deployment (usable: {usable}).",
            ReadinessFix(href=fix.href, by="project_owner"),
        )
    ]


def item_models(f: Facts) -> list[ReadinessItem]:
    title = "Model profiles resolve"
    fix = _fix(f.slug, "agents")
    if f.profiles_used == 0:
        return [
            _item("models", "agents", title, "not_needed", "no active workflow names a model profile.", fix)
        ]
    if f.profiles_unknown:
        names = ", ".join(f"`{n}`" for n in f.profiles_unknown)
        return [
            _item("models", "agents", title, "todo", f"no project or platform profile defines {names}.", fix)
        ]
    if f.profiles_unvalidated and not f.config.models.allow_unvalidated:
        names = ", ".join(f"`{n}`" for n in f.profiles_unvalidated)
        return [
            _item(
                "models",
                "agents",
                title,
                "check",
                f"{names} has no eval for `{f.config.agent.default_backend}`: the pairing is unproven.",
                fix,
            )
        ]
    return [_item("models", "agents", title, "done", f"{f.profiles_used} profile(s) resolve.", fix)]


def item_model_images(f: Facts) -> list[ReadinessItem]:
    """A warning, never a `todo`: the step still runs, and its agent is given the photo as a file."""
    if not f.image_blind_models:
        return []
    steps = ", ".join(f"`{model}` in `{workflow}`" for workflow, model in f.image_blind_models)
    return [
        _item(
            "model_images",
            "agents",
            "Models read the images handed in",
            "check",
            f"a work item may hold images, and {steps} reads none: a photo is then only a file to the step.",
            _fix(f.slug, "agents"),
        )
    ]


def item_budgets(f: Facts) -> list[ReadinessItem]:
    fix = _fix(f.slug, "guardrails")
    title = "Spending capped"
    if f.ticket_budget_set and f.daily_budget_set:
        return [_item("budgets", "guardrails", title, "done", "per-ticket and daily budgets are set.", fix)]
    missing = [
        label
        for label, ok in (
            ("`budgets.ticket_usd`", f.ticket_budget_set),
            ("`budgets.daily_project_usd`", f.daily_budget_set),
        )
        if not ok
    ]
    return [
        _item("budgets", "guardrails", title, "check", f"not set in the policy: {', '.join(missing)}.", fix)
    ]


def item_responsible(f: Facts) -> list[ReadinessItem]:
    """The project's tech lead, and the open work items nobody may hold (ADR 0403)."""
    fact = f.responsible
    if fact is None:
        return []
    fix, title = _fix(f.slug, "people"), "A tech lead"
    if fact.tech_lead is None:
        state, detail = "todo", "nobody may answer for the work items: give someone the project_owner role."
    elif fact.named and fact.named.lower() != fact.tech_lead.lower():
        state = "check"
        detail = (
            f"{fact.tech_lead}: the person the settings name ({fact.named}) is no longer an owner of the "
            "project or an administrator of the organisation."
        )
    elif fact.named:
        state, detail = "done", f"{fact.tech_lead}, named in the settings."
    else:
        state, detail = (
            "done",
            f"{fact.tech_lead}, the longest-standing owner, else administrator: the settings name nobody.",
        )
    items = [_item("people-tech-lead", "people", title, state, detail, fix)]
    if fact.unheld:
        items.append(
            _item(
                "people-unheld",
                "people",
                "Every open work item has a responsible person",
                "check",
                f"{fact.unheld} open work item(s) have none yet: they are given within ten minutes, unless "
                "nobody may hold them (a restricted knowledge base none of the owners reads).",
                ReadinessFix(href=f"/p/{f.slug}/items?holder=unheld", by="project_owner"),
            )
        )
    return items


def item_people(f: Facts) -> list[ReadinessItem]:
    members = f"/p/{f.slug}/members"
    items = [
        _item(
            "people-owner",
            "people",
            "A project owner",
            "done" if f.has_owner else "todo",
            "someone owns the project." if f.has_owner else "nobody holds the project_owner role.",
            ReadinessFix(href=members, by="org_admin"),
        )
    ]
    for group in f.unknown_groups:
        items.append(
            _item(
                f"people-group-{group}",
                "people",
                f"Group `{group}` exists",
                "check",
                f"nobody in the organisation has carried the identity-provider group `{group}` at sign-in: "
                "a step addressed to it waits for an administrator.",
                ReadinessFix(href=members, by="external"),
            )
        )
    return [*items, *item_responsible(f)]


def item_notifications(f: Facts) -> list[ReadinessItem]:
    title = "Notifications reach someone"
    fix = _fix(f.slug, "notifications")
    if not f.announces:
        return [
            _item("notifications", "notifications", title, "not_needed", "nothing announces itself.", fix)
        ]
    if f.config.notify.destinations:
        told = ", ".join(d.name for d in f.config.notify.destinations)
        if not f.config.notify.rules:
            silent = f"destinations {told}, but no rule sends them anything."
            return [_item("notifications", "notifications", title, "todo", silent, fix)]
        return [_item("notifications", "notifications", title, "done", f"Announcements go to {told}.", fix)]
    notify = f.connectors.get("notify")
    channel = f.config.notify.slack_channel
    what = "findings and memory reviews announce"
    if notify is None:
        return [
            _item(
                "notifications",
                "notifications",
                title,
                "check",
                f"{what}, but the project has no notify connector: the default channel is unconfigured.",
                fix,
            )
        ]
    if notify.type in STAND_INS:
        return [
            _item("notifications", "notifications", title, "check", f"`{notify.type}` is a stand-in.", fix)
        ]
    if notify.status not in {"ok", "unknown"}:
        return [
            _item(
                "notifications",
                "notifications",
                title,
                "check",
                "the notify connector failed its last test.",
                fix,
            )
        ]
    if not channel and not f.config.notify.emails:
        return [
            _item(
                "notifications",
                "notifications",
                title,
                "check",
                f"{what}, but no Slack channel or e-mail is set.",
                fix,
            )
        ]
    if notify.status == "unknown":
        return [
            _item(
                "notifications",
                "notifications",
                title,
                "check",
                "the notify connector was never tested.",
                fix,
            )
        ]
    return [
        _item("notifications", "notifications", title, "done", "a connector and a destination are set.", fix)
    ]


def item_tools(f: Facts) -> list[ReadinessItem]:
    tools = f.config.tools
    fix = _fix(f.slug, "tools")
    detail = (
        "no catalogue tool is opened to this project."
        if not tools
        else "the whole catalogue is opened to this project."
        if "*" in tools
        else f"{len(tools)} catalogue tool(s) opened."
    )
    return [_item("tools", "tools", "Catalogue tools", "done", detail, fix)]


def item_first_work_item(f: Facts) -> list[ReadinessItem]:
    done = f.work_items > 0
    return [
        _item(
            "first-item",
            "general",
            "A first request",
            "done" if done else "check",
            f"{f.work_items} request(s) filed." if done else "nothing has been filed yet.",
            ReadinessFix(href=f"/p/{f.slug}/items", by="project_owner"),
        )
    ]


def item_object_store(f: Facts) -> list[ReadinessItem]:
    if not f.file_outputs:
        return []
    title = "Object store reachable"
    fix = ReadinessFix(href=None, by="platform_operator")
    shown = ", ".join(f"`{n}`" for n in f.file_outputs[:3]) + (", ..." if len(f.file_outputs) > 3 else "")
    if f.object_store is None or f.object_store.error is None:
        return [_item("object-store", "connections", title, "done", f"it answers for {shown}.", fix)]
    return [
        _item(
            "object-store",
            "connections",
            title,
            "todo",
            f"a workflow writes files ({shown}) and the object store fails its probe: "
            f"{f.object_store.error}. Set `global.objectStore` (endpoint, secretRef).",
            fix,
        )
    ]


def item_webhook_reach(f: Facts) -> list[ReadinessItem]:
    """A chat vendor's delivery reaches a personal installation through its relay hostname (ADR 0244 §10)."""
    if f.webhook_reach is None:
        return []
    fact = f.webhook_reach
    title = "Webhooks reachable from the internet"
    fix = ReadinessFix(href=None, by="platform_operator")
    if fact.internal_open:
        return [
            _item(
                "webhooks-reachable",
                "connections",
                title,
                "todo",
                f"`https://{fact.host}` answers something else than 404 on the run's API, the owner's "
                "sign-in or the outposts' door: they are reachable from the internet. "
                "Check the relay door of the edge (`deploy/personal/Caddyfile.relay`).",
                fix,
            )
        ]
    if fact.reached:
        return [
            _item(
                "webhooks-reachable",
                "connections",
                title,
                "done",
                f"a delivery posted to `https://{fact.host}/api/v1/webhooks/...` reaches this installation; "
                "the run's API answers 404 there.",
                fix,
            )
        ]
    return [
        _item(
            "webhooks-reachable",
            "connections",
            title,
            "todo",
            f"`https://{fact.host}` does not carry a webhook to this installation "
            f"({fact.error or 'unknown'}). "
            "A vendor's delivery would fail: run `tranibor local relay status`, and wake the relay agent.",
            fix,
        )
    ]


def item_runtime_class(f: Facts) -> list[ReadinessItem]:
    if f.runtime is None:
        return []
    pool = f.runtime.executor == "agent_sandbox"
    title = "Warm pool runs the policy's runtime" if pool else "Agent pods run the policy's runtime"
    fix = ReadinessFix(href=None, by="platform_operator")
    if f.runtime.refusal is None:
        done = (
            f"the pool runs `{f.runtime.asked}`."
            if pool
            else f"the `{f.runtime.executor}` executor names RuntimeClass `{f.runtime.pod_class}`, a "
            f"`{f.runtime.asked}` class, on every agent pod."
        )
        return [_item("runtime-class", "connections", title, "done", done, fix)]
    detail = (
        f"the policy asks for `sandbox.runtime: {f.runtime.asked}` and every run would be refused: "
        f"{f.runtime.refusal}."
        if pool
        else f"every run on the `{f.runtime.executor}` executor would be refused at its start: "
        f"{f.runtime.refusal}."
    )
    return [_item("runtime-class", "connections", title, "todo", detail, fix)]


def item_agent_isolation(f: Facts) -> list[ReadinessItem]:
    """ADR 0146 §9: under `container`, a run on an executor that cannot start the agent's container is
    refused at its start; this says so before the first one."""
    if f.isolation is None:
        return []
    title = "Agent runs in its own container"
    fix = ReadinessFix(href=None, by="platform_operator")
    if f.isolation.accepted:
        return [
            _item(
                "agent-isolation",
                "connections",
                title,
                "check",
                f"the `{f.isolation.executor}` executor runs the agent in the runner's container, which "
                "holds the run token, the git token and the egress report key: the operator accepted it by "
                "name (`TRANIBOR_AGENT_ISOLATION=none-accepted`, ADR 0222), and every run logs it.",
                fix,
            )
        ]
    if f.isolation.refusal is None and f.isolation.routed_to is not None:
        return [
            _item(
                "agent-isolation",
                "connections",
                title,
                "done",
                f"the `{f.isolation.executor}` executor cannot start the agent's container, so an agent "
                f"step goes to `{f.isolation.routed_to}` (`runner.customImageExecutor`), which starts the "
                "agent in a container of its own.",
                fix,
            )
        ]
    if f.isolation.refusal is None:
        return [
            _item(
                "agent-isolation",
                "connections",
                title,
                "done",
                f"the `{f.isolation.executor}` executor starts the agent in a container of its own.",
                fix,
            )
        ]
    return [
        _item(
            "agent-isolation",
            "connections",
            title,
            "todo",
            f"every run would be refused: {f.isolation.refusal}.",
            fix,
        )
    ]


def item_workflow_template(f: Facts) -> list[ReadinessItem]:
    """A project keeps the copy of its template's workflows made the day it was created (#817)."""
    if f.template is None or not f.template_workflows:
        return []
    title = "Workflows as the template ships them"
    fix = ReadinessFix(href=f"/p/{f.slug}/workflows", by="project_owner")
    behind = [w for w in f.template_workflows if w.stored != w.shipped]
    if not behind:
        shown = ", ".join(f"`{w.name}`" for w in f.template_workflows)
        return [
            _item(
                "workflow-template",
                "general",
                title,
                "done",
                f"{shown} as `{f.template}` ships them on this platform.",
                fix,
            )
        ]
    differs = "; ".join(
        f"`{w.name}` v{w.version} ({w.stored[7:19]}) is not `{w.ref}` ({w.shipped[7:19]})" for w in behind
    )
    return [
        _item(
            "workflow-template",
            "general",
            title,
            "check",
            f"`{f.template}` ships a different version of what this project received: {differs}. "
            "A fix to the template does not reach a project on its own: publish the template's file "
            "as the next version (`tranibor workflow push`, or `PUT /projects/{id}/workflows/{name}` "
            "with `source: template`); a work item in progress stays on its version.",
            fix,
        )
    ]


def item_workflow_catalogue(f: Facts) -> list[ReadinessItem]:
    """An adopted workflow whose catalogue entry has a newer version (ADR 0111 §5): offered, never applied."""
    if not f.adopted:
        return []
    title = "Adopted workflows up to date"
    fix = ReadinessFix(href=f"/p/{f.slug}/workflows/library", by="project_owner")
    behind: list[str] = []
    for name, origin, offered in f.adopted:
        parts = parse_origin(origin)
        if parts is None:
            continue
        if offered is None:
            behind.append(f"`{name}` came from `{origin}`, which the catalogue no longer offers")
        elif offered > parts[2]:
            behind.append(f"`{name}` is `{origin}`; version {offered} is offered")
    if not behind:
        shown = ", ".join(f"`{name}`" for name, _, _ in f.adopted)
        return [
            _item(
                "workflow-catalogue", "general", title, "done", f"{shown} as the catalogue offers them.", fix
            )
        ]
    return [
        _item(
            "workflow-catalogue",
            "general",
            title,
            "check",
            "; ".join(behind) + ". Adopt it again to publish the next version; a work item in progress "
            "stays on its version.",
            fix,
        )
    ]


async def adopted_facts(
    session: AsyncSession, org_id: str, rows: list[Any]
) -> tuple[tuple[str, str, int | None], ...]:
    adopted = [row for row in rows if row.source == "catalogue" and row.origin]
    if not adopted:
        return ()
    from .workflow_catalogue import offered

    current = {(o.source, o.name): o.version for o in await offered(session, org_id)}
    out: list[tuple[str, str, int | None]] = []
    for row in adopted:
        parts = parse_origin(row.origin)
        out.append((row.name, row.origin, current.get((parts[0], parts[1])) if parts else None))
    return tuple(sorted(out))


ITEMS: tuple[Callable[[Facts], list[ReadinessItem]], ...] = (
    item_provisioned,
    item_workflow,
    item_connectors,
    item_connector_secrets,
    item_mcp_gateway,
    item_drifted_operations,
    item_github_app,
    item_stale_tests,
    # The items extensions declare go here (`extensions.declare_readiness_item`): the
    # `software-delivery` plugin's repository.
    item_backend,
    item_models,
    item_model_images,
    item_budgets,
    item_people,
    item_notifications,
    item_object_store,
    item_webhook_reach,
    item_runtime_class,
    item_agent_isolation,
    item_workflow_template,
    item_workflow_catalogue,
    item_tools,
    item_first_work_item,
)


def evaluate(facts: Facts) -> ProjectReadiness:
    from ..extensions import readiness_items

    at = ITEMS.index(item_stale_tests) + 1
    functions = (*ITEMS[:at], *readiness_items(), *ITEMS[at:])
    items = [item for function in functions for item in function(facts)]
    summary = ReadinessSummary(
        done=sum(i.state == "done" for i in items),
        check=sum(i.state == "check" for i in items),
        todo=sum(i.state == "todo" for i in items),
    )
    return ProjectReadiness(ready=summary.todo == 0, summary=summary, items=items)


# ───────────────────────────── loading ─────────────────────────────


def _deployment_provides(capability: str) -> bool:
    """`deployment_default_type` when the registry has it (S40-05), else the fixed list."""
    from tranibor_adapters import registry

    custom = getattr(registry, "deployment_default_type", None)
    if callable(custom):
        return custom(capability) is not None
    return capability in PROVIDED_BY_THE_DEPLOYMENT


async def _connector_facts(session: AsyncSession, project: Project) -> dict[str, ConnectorFact]:
    from tranibor_adapters import spec_of
    from tranibor_adapters.registry import secret_references

    from ..secret_store import secret_states

    rows = (
        (await session.execute(select(Connector).where(Connector.project_id == project.id))).scalars().all()
    )
    facts: dict[str, ConnectorFact] = {}
    for row in rows:
        spec = spec_of(row.kind, row.type)
        expected = tuple(s for s in (spec.secret_fields if spec else ()) if s not in OPTIONAL_SECRETS)
        references = secret_references(row.kind, row.type, dict(row.secret_refs or {}), row.secret_ref)
        states = await secret_states(session, project.org_id, references)
        is_set = frozenset(
            s.field
            for s in states
            if s.source == "reference" or (s.source == "store" and s.version is not None)
        )
        facts[row.kind] = ConnectorFact(
            kind=row.kind,
            type=row.type,
            status=row.status or "unknown",
            last_check_at=row.last_check_at,
            last_error=row.last_error,
            config=dict(row.config or {}),
            secrets_expected=expected,
            secrets_set=is_set,
        )
    return facts


async def _github_owners(
    session: AsyncSession, project: Project, connectors: dict[str, ConnectorFact]
) -> tuple[tuple[str, str, bool], ...]:
    """(kind, owner, claimed) of each connector the GitHub App serves: every type whose spec names its
    repository key (`ConnectorTypeSpec.github_repository`), the core's and an extension's alike."""
    owners: list[tuple[str, str, bool]] = []
    for kind, connector in connectors.items():
        if not github_app.served_by_the_app(kind, connector.type) or connector.config.get("api_url"):
            continue
        used = with_project_repository(kind, connector.type, connector.config, project.config)
        owner = github_app.owner_of(github_app.repo_of(kind, connector.type, used))
        if owner is None:
            continue
        claimed = await github_app.claimed_installation_for(session, project.org_id, owner) is not None
        owners.append((kind, owner, claimed))
    return tuple(owners)


async def _usable_backends(session: AsyncSession) -> frozenset[str]:
    rows = {row.name: row for row in (await session.execute(select(BackendRegistryRow))).scalars().all()}
    allowed = set(get_settings().allowed_agent_backends)
    usable = {
        name
        for name in KNOWN_BACKEND_NAMES
        if backend_enabled(name, rows[name].enabled if name in rows else None)
        and (not allowed or name in allowed)
    }
    return frozenset(usable)


def _model_facts(
    workflows: list[Any], config: ProjectConfig, validated: dict[str, list[str]]
) -> tuple[tuple[str, ...], tuple[str, ...], int]:
    """(unknown profiles, unvalidated profiles, how many profiles the workflows name)."""
    requested: set[str] = set()
    for workflow in workflows:
        for actor in workflow.actors.values():
            model = str(getattr(actor, "model", "") or "")
            if model.startswith("profile:") and model != "profile:by_size":
                requested.add(model)
    resolver = ModelResolver(gateway_url="", gateway_models=[], validated_backends=validated)
    backend = config.agent.default_backend
    unknown: list[str] = []
    unvalidated: list[str] = []
    for model in sorted(requested):
        try:
            resolver.resolve(model, project=config, backend=backend, allow_unvalidated=True)
        except ModelResolutionError:
            unknown.append(model.removeprefix("profile:"))
            continue
        try:
            resolver.resolve(model, project=config, backend=backend, allow_unvalidated=False)
        except ModelResolutionError:
            unvalidated.append(model.removeprefix("profile:"))
    return tuple(unknown), tuple(unvalidated), len(requested)


async def _image_blind_models(
    session: AsyncSession, project: Project, workflows: list[Workflow], config: ProjectConfig
) -> tuple[tuple[str, str], ...]:
    """Judged only on what the catalogue knows: a model it has no row for is not said to read nothing."""
    steps: dict[tuple[str, str], AgentActor] = {}
    for workflow in workflows:
        attachments = workflow.metadata.attachments
        if attachments is None or not any(
            ARTIFACT_TYPES[kind].media_type in IMAGE_MEDIA_TYPES for kind in attachments.accept
        ):
            continue
        for transition in workflow.transitions:
            actor = workflow.actor_of(transition)
            if ATTACHMENTS_INPUT in transition.inputs and isinstance(actor, AgentActor):
                steps[workflow.metadata.name, str(transition.by)] = actor
    if not steps:
        return ()
    resolver = ModelResolver(
        gateway_url="", catalogue=await load_policy(session, project.org_id, project=project.slug)
    )
    named: set[tuple[str, str]] = set()
    for (workflow_name, _), actor in steps.items():
        asked = await _asked_model(session, project, actor)
        profiles = (
            {profile for profile, _ in BY_SIZE_MAP.values()}
            if asked == BY_SIZE
            else {asked.removeprefix(PROFILE_PREFIX)}
        )
        named |= {(workflow_name, resolver.model_behind(name, config) or name) for name in profiles}
    rows = await session.execute(
        select(ModelCatalogueRow.model_name, ModelCatalogueRow.gateway_facts).where(
            ModelCatalogueRow.org_id == project.org_id,
            ModelCatalogueRow.model_name.in_({model for _, model in named}),
        )
    )
    blind = {model for model, facts in rows.all() if not reads_images(facts or {})}
    return tuple(sorted(pair for pair in named if pair[1] in blind))


async def _asked_model(session: AsyncSession, project: Project, actor: AgentActor) -> str:
    """The model a step asks for, as the orchestrator does it: its registry agent's version wins over the
    actor's, unless that version leaves it to the size (ADR 0127 §4)."""
    if actor.agent:
        try:
            spec = (await resolve_agent(session, project.org_id, project.id, actor.agent)).spec
        except AgentUnavailable:
            return actor.model
        if spec.model and spec.model != BY_SIZE:
            return spec.model
    return actor.model


#: How long a probe's answer is reused: a readiness page is read often, a bucket HEAD need not be.
PROBE_TTL = 60.0
_probe: tuple[float, ObjectStoreFact] | None = None


def forget_object_store_probe() -> None:
    global _probe  # noqa: PLW0603 - one cached answer per process, like the store itself
    _probe = None


async def probe_object_store() -> ObjectStoreFact:
    """Asks the store whether it answers; the answer is cached for `PROBE_TTL` seconds."""
    global _probe  # noqa: PLW0603 - one cached answer per process, like the store itself
    if _probe is not None and time.monotonic() - _probe[0] < PROBE_TTL:
        return _probe[1]
    try:
        await object_store().check()
        fact = ObjectStoreFact()
    except (ObjectStoreError, ValueError) as exc:
        fact = ObjectStoreFact(error=str(exc))
    _probe = (time.monotonic(), fact)
    return fact


#: A webhook path no organisation owns: this API answers it 404 with a problem document, which the edge
#: and the console do not.
WEBHOOK_PROBE_PATH = "/api/v1/webhooks/chat/readiness-probe/readiness-probe"
#: Real routes of what only the loopback door reaches (`doors.LOOPBACK_ONLY`): the run's API, the owner's
#: sign-in and the outposts' door. Each answers something else than 404 on the loopback door.
INTERNAL_PROBES = (
    ("GET", "/api/v1/internal/runs/readiness-probe/input"),
    ("POST", "/api/v1/auth/owner"),
    ("POST", "/outposts/v1/poll"),
)
INTERNAL_PROBE_PATH = INTERNAL_PROBES[0][1]
PROBE_TIMEOUT = 5.0
#: Where a test sends the probe instead of the network.
PROBE_TRANSPORT: httpx.AsyncBaseTransport | None = None
_reach: tuple[float, str, WebhookReachFact] | None = None
_reach_lock = asyncio.Lock()


def forget_webhook_probe() -> None:
    global _reach, _reach_lock  # noqa: PLW0603 - one cached answer per process, like the store's
    _reach = None
    _reach_lock = asyncio.Lock()


def relay_host(public_url: str, environment: str | None) -> str | None:
    """The relay hostname a personal installation is reached by: the host of an https `public_url`, in the
    personal posture; None otherwise (no relay is enabled, or this is not a personal installation)."""
    if not is_personal(environment):
        return None
    parts = httpx.URL(public_url.strip()) if public_url.strip() else None
    if parts is None or parts.scheme != "https" or not parts.host or parts.host in {"localhost", "127.0.0.1"}:
        return None
    return parts.host if parts.port in {None, 443} else f"{parts.host}:{parts.port}"


async def probe_webhook_reach(host: str) -> WebhookReachFact:
    """Asks the installation, through its relay hostname, whether a webhook path reaches this API and the
    run's API does not; the answer is cached for `PROBE_TTL` seconds.

    The four requests run together under one deadline (`PROBE_TIMEOUT`), and concurrent callers on a cold
    or expired cache share one probe: a relay that hangs costs a readiness load five seconds, once."""
    global _reach  # noqa: PLW0603 - one cached answer per process

    def fresh() -> WebhookReachFact | None:
        if _reach is not None and _reach[1] == host and time.monotonic() - _reach[0] < PROBE_TTL:
            return _reach[2]
        return None

    if (known := fresh()) is not None:
        return known
    async with _reach_lock:
        if (known := fresh()) is not None:
            return known
        fact = await _ask_relay(host)
        _reach = (time.monotonic(), host, fact)
        return fact


async def _ask_relay(host: str) -> WebhookReachFact:
    base = f"https://{host}"
    try:
        async with (
            asyncio.timeout(PROBE_TIMEOUT),
            httpx.AsyncClient(
                timeout=PROBE_TIMEOUT, follow_redirects=False, transport=PROBE_TRANSPORT
            ) as http,
        ):
            hook, *internal = await asyncio.gather(
                http.post(base + WEBHOOK_PROBE_PATH, content=b"{}"),
                *(http.request(m, base + path, content=b"{}") for m, path in INTERNAL_PROBES),
            )
        reached = hook.status_code == 404 and hook.headers.get("content-type", "").startswith(
            "application/problem+json"
        )
        return WebhookReachFact(
            host,
            reached=reached,
            internal_open=any(r.status_code != 404 for r in internal),
            error=None if reached else f"it answered {hook.status_code}, not this API",
        )
    except TimeoutError:
        return WebhookReachFact(host, error=f"no answer within {PROBE_TIMEOUT:g} s")
    except httpx.HTTPError as failure:
        return WebhookReachFact(host, error=f"{type(failure).__name__}: {str(failure)[:120]}")


def runtime_fact(connectors: dict[str, ConnectorFact], policy: Any) -> RuntimeFact | None:
    """Does a run get the sandboxed runtime the policy asks for? Judged only when it can be.

    One comparison with the run's start (`tranibor_core.runtime_class`, finding #2349): a `gvisor` or
    `kata` policy on a deployment whose RuntimeClass (`TRANIBOR_RUNNER_RUNTIME_CLASS`) is not of that
    family is refused, whatever the executor; under `agent_sandbox` the warm pool must also run the
    class the run names (`runtime_class_refusal`). `k8s_job` and `tekton` set `runtimeClassName` per
    run: with the deployment's class named, the item says which; with none named (empty), the pod names
    the family itself and only the cluster knows whether it has it, so nothing is judged.

    No judgment (None) when the policy asks for no sandboxed runtime, under fakes, for another
    executor, or when the deployment never told the API its class (`TRANIBOR_RUNNER_RUNTIME_CLASS`
    unset; an empty value means "the cluster default")."""
    import os

    from tranibor_adapters import fakes_enabled
    from tranibor_adapters.errors import ConfigurationError
    from tranibor_adapters.executor.agent_sandbox import runtime_class_refusal, warm_pool_of
    from tranibor_adapters.registry import default_executor_kind
    from tranibor_core.runtime_class import (
        RUNTIME_CLASS_ENV,
        executor_runtime_refusal,
        pod_runtime_class,
        policy_runtime_refusal,
    )

    asked = str(policy.sandbox.runtime)
    if fakes_enabled():
        return None
    runtime = connectors.get("runtime")
    kind = runtime.type if runtime else default_executor_kind()
    deployment = os.environ.get(RUNTIME_CLASS_ENV)
    if kind == "tekton" and policy_runtime_refusal(asked, deployment) is None:
        # The class Tekton's pods would name, whatever the policy asks (#2361): the deployment's, or the
        # policy's family when the deployment names none. One the executor cannot run under is refused.
        pod = pod_runtime_class(asked, deployment)
        if (refusal := executor_runtime_refusal(kind, pod)) is not None:
            return RuntimeFact(asked, refusal, executor=kind, pod_class=pod)
    if asked not in ("gvisor", "kata"):
        return None
    if kind in ("k8s_job", "tekton"):
        if deployment is None:
            return None
        refusal = policy_runtime_refusal(asked, deployment)
        if refusal is None and not deployment:
            return None
        return RuntimeFact(asked, refusal, executor=kind, pod_class=deployment or None)
    if kind != "agent_sandbox":
        return None
    config = runtime.config if runtime else {}
    pool = config.get("runtime_class", deployment)
    if pool is None:
        return None
    refusal = policy_runtime_refusal(asked, deployment)
    if refusal is not None:
        return RuntimeFact(asked, refusal)
    try:
        warm_pool = warm_pool_of(config.get("warm_pool"), os.environ.get("TRANIBOR_SANDBOX_WARM_POOL"))
    except ConfigurationError as exc:  # a pool removed in 0.34.0 (ADR 0226): the sentence `start` raises
        return RuntimeFact(asked, str(exc))
    return RuntimeFact(
        asked, runtime_class_refusal(pod_runtime_class(asked, deployment), str(pool), str(warm_pool))
    )


def isolation_fact(connectors: dict[str, ConnectorFact]) -> IsolationFact | None:
    """Can the project's executor start the agent's own container, when the deployment asks for it?

    Under `process` nothing is judged outside staging and prod (nor under the fakes); there (ADR 0222) it is
    refused with the sentence `start` raises, or `accepted` when the operator named the opt-out. The executor
    is the project's `runtime` connector, else the deployment's; what it declares is read from its class
    (`declared_capabilities`), and the sentence is the one its `start` raises. An executor that cannot isolate
    the agent but has a second executor behind it that can (`second_executor_kind`, S87-02) is done: its
    runs under `container` go there."""
    import os

    from tranibor_adapters import fakes_enabled
    from tranibor_adapters.executor.isolation import declared_capabilities
    from tranibor_adapters.registry import default_executor_kind, second_executor_kind
    from tranibor_core.agent_isolation import (
        AGENT_ISOLATION_ACCEPT_ENV,
        agent_isolation_none_accepted,
        agent_isolation_refusal,
        deployment_agent_isolation,
        unisolated_agent_refusal,
    )
    from tranibor_core.production import ENVIRONMENT_VARIABLE, is_production

    asked = deployment_agent_isolation(os.environ)
    if fakes_enabled():
        return None
    runtime = connectors.get("runtime")
    kind = runtime.type if runtime else default_executor_kind()
    if asked == "process":
        environment = os.environ.get(ENVIRONMENT_VARIABLE)
        if not is_production(environment):
            return None
        try:
            accepted = agent_isolation_none_accepted(os.environ.get(AGENT_ISOLATION_ACCEPT_ENV))
        except ValueError:
            accepted = False
        return IsolationFact(
            kind,
            unisolated_agent_refusal(environment, asked, kind, accepted=accepted),
            accepted=accepted,
        )
    refusal = agent_isolation_refusal(asked, kind, declared_capabilities(kind, agent_isolation=asked))
    second = second_executor_kind(kind) if refusal is not None else None
    if second is not None and (
        agent_isolation_refusal(asked, second, declared_capabilities(second, agent_isolation=asked)) is None
    ):
        # The routing's own choice (`RoutingExecutor._route`): the run goes where its agent is isolated.
        return IsolationFact(kind, None, routed_to=second)
    return IsolationFact(kind, refusal)


async def template_workflow_facts(
    session: AsyncSession, template_ref: str | None, rows: list[Any], org_id: str | None = None
) -> tuple[TemplateWorkflowFact, ...]:
    """The project's active `source: template` workflows that its template still ships, both sides
    checksummed now. Nothing (an empty tuple) when there is no template, when it cannot be read any
    more, or when a document no longer parses: the item then says nothing rather than guess."""
    if not template_ref:
        return ()
    try:
        shipped: dict[str, tuple[str, str]] = {}
        for ref, source in shipped_workflows(*await template_manifest(session, template_ref, org_id)):
            parsed, _ = parse_workflow(source, strict=False, recorded=True)
            shipped[parsed.metadata.name] = (ref, checksum(parsed))
    except (ApiError, WorkflowInvalid, OSError, yaml.YAMLError):
        return ()
    facts: list[TemplateWorkflowFact] = []
    for row in rows:
        if row.source != "template" or row.name not in shipped or not row.yaml:
            continue
        try:
            stored = checksum(parse_workflow(row.yaml, strict=False, stored=True)[0])
        except (WorkflowInvalid, yaml.YAMLError):
            continue
        ref, shipped_checksum = shipped[row.name]
        facts.append(TemplateWorkflowFact(row.name, row.version, stored, shipped_checksum, ref))
    return tuple(sorted(facts, key=lambda f: f.name))


def _file_outputs(workflows: list[Any]) -> tuple[str, ...]:
    names: set[str] = set()
    for workflow in workflows:
        for transition in workflow.transitions:
            for name, type_ in transition.output_types.items():
                declared = ARTIFACT_TYPES.get(type_)
                if declared is not None and not declared.inline:
                    names.add(name)
    return tuple(sorted(names))


async def _direct_mcp_connectors(session: AsyncSession, project: Project) -> tuple[str, ...]:
    """The direct `mcp` connectors the broker would let this project call: availability as the broker
    reads it (`all_projects`, or turned on for the project), a plugin's server left out (ADR 0096).
    The plugin filter is in Python: the JSON column stores a JSON null, which `IS NULL` does not match."""
    rows = (
        (
            await session.execute(
                select(OrgConnector).where(
                    OrgConnector.org_id == project.org_id,
                    OrgConnector.type == "mcp",
                )
            )
        )
        .scalars()
        .all()
    )
    enabled = await enabled_ids(session, project)
    return tuple(
        sorted(
            name_in(r, project)
            for r in rows
            if serves(r, project)
            and not r.plugin_server
            and (r.availability != SELECTED_PROJECTS or r.id in enabled)
        )
    )


def _workflow_effects(workflows: list[Any]) -> tuple[tuple[str, str], ...]:
    """What the active workflows' actions do, by effect: an extension's readiness item asks for what one
    of its effects needs (a deployment needs a GitOps provider)."""
    found = {
        (effect.effect, workflow.metadata.name)
        for workflow in workflows
        for transition in workflow.transitions
        if transition.action
        for effect in transition.action.effects
    }
    return tuple(sorted(found))


async def _profile_connectors(session: AsyncSession, project: Project) -> tuple[tuple[str, str], ...]:
    """The connectors this project can reach that implement a profile, availability as the broker reads it."""
    rows = (
        (await session.execute(select(OrgConnector).where(OrgConnector.org_id == project.org_id)))
        .scalars()
        .all()
    )
    enabled = await enabled_ids(session, project)
    return tuple(
        sorted(
            (str(profile), name_in(row, project))
            for row in rows
            if serves(row, project) and (row.availability != SELECTED_PROJECTS or row.id in enabled)
            for profile in row.implemented_profiles
        )
    )


async def _drifted_operations(session: AsyncSession, project: Project) -> tuple[str, ...]:
    """The operations a drift closed (a held definition) on the organisation's connectors this project can
    reach, availability as the broker reads it. The held definition is filtered in Python: the JSON column
    stores a JSON null, which `IS NULL` does not match."""
    rows = await session.execute(
        select(OrgConnector, ConnectorOperation)
        .join(ConnectorOperation, ConnectorOperation.connector_id == OrgConnector.id)
        .where(OrgConnector.org_id == project.org_id)
    )
    pairs = [(c, o) for c, o in rows.all() if o.pending_definition]
    if not pairs:
        return ()
    enabled = await enabled_ids(session, project)
    return tuple(
        sorted(
            f"{name_in(c, project)}/{o.name}"
            for c, o in pairs
            if serves(c, project) and (c.availability != SELECTED_PROJECTS or c.id in enabled)
        )
    )


async def _webhook_reach() -> WebhookReachFact | None:
    settings = get_settings()
    host = relay_host(settings.public_url, settings.env)
    return await probe_webhook_reach(host) if host else None


async def _responsible_fact(session: AsyncSession, project: Project) -> ResponsibleFact | None:
    from .default_responsible import leads, rule_of, unheld

    if not capabilities(project).members:
        return None
    first = next(iter(await leads(session, project)), None)
    return ResponsibleFact(
        tech_lead=first[1] if first else None,
        named=rule_of(project).tech_lead,
        unheld=await unheld(session, project),
    )


async def load_facts(session: AsyncSession, project: Project, org_slug: str) -> Facts:
    from tranibor_core.dsl.requirements import requirements as workflow_requirements

    config = ProjectConfig.model_validate(project.config)
    workflow_rows = (
        (
            await session.execute(
                select(WorkflowDef).where(
                    WorkflowDef.project_id == project.id, WorkflowDef.is_active.is_(True)
                )
            )
        )
        .scalars()
        .all()
    )
    workflows = [workflow_model(row) for row in workflow_rows]
    requirements = tuple((e.capability, tuple(e.reasons)) for e in workflow_requirements(workflows))
    connectors = await _connector_facts(session, project)
    policy = policy_model(await active_policy(session, project.id))
    known_groups = await groups_known_in(session, project.org_id)
    from .apps.readiness import answered_groups  # an app's role counts as a member (S112-24)

    known_groups |= await answered_groups(session, project)
    unknown_groups = sorted(
        {
            str(issue["message"]).split("`")[1]
            for workflow in workflows
            for issue in unknown_group_warnings(workflow, known_groups, project.slug)
        }
    )
    memberships = (
        (
            await session.execute(
                select(Membership.role).where(
                    Membership.org_id == project.org_id,
                    (Membership.project_id == project.id) | Membership.project_id.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    validated = {
        row.litellm_model: list(row.validated_backends or [])
        for row in (
            await session.execute(select(ModelProfileRow).where(ModelProfileRow.scope == "platform"))
        ).scalars()
    }
    unknown_profiles, unvalidated_profiles, used = _model_facts(workflows, config, validated)
    state = project.provision_state or {}
    failed = next((s for s in state.get("steps", []) if s.get("status") == "failed"), None)
    file_outputs = _file_outputs(workflows)
    capabilities = {c for c, _ in requirements} | set(connectors)
    gateway = stored_gateway(await session.get(Organization, project.org_id))
    return Facts(
        mcp_gateway_mode=gateway.mode if gateway else None,
        webhook_reach=await _webhook_reach(),
        direct_mcp_connectors=await _direct_mcp_connectors(session, project),
        drifted_operations=await _drifted_operations(session, project),
        workflow_effects=_workflow_effects(workflows),
        profile_connectors=await _profile_connectors(session, project),
        file_outputs=file_outputs,
        object_store=await probe_object_store() if file_outputs else None,
        runtime=runtime_fact(connectors, policy),
        isolation=isolation_fact(connectors),
        template=project.template_ref or None,
        template_workflows=await template_workflow_facts(
            session, project.template_ref, list(workflow_rows), project.org_id
        ),
        adopted=await adopted_facts(session, project.org_id, list(workflow_rows)),
        slug=project.slug,
        status=project.status,
        provision_failure=(f"{failed.get('name')}: {failed.get('message')}" if failed else None),
        config=config,
        workflows=tuple(row.name for row in workflow_rows),
        default_workflow=project.default_workflow,
        requirements=requirements,
        connectors=connectors,
        provided=frozenset(c for c in capabilities if _deployment_provides(c)),
        github_app=await github_app.github_app(session) is not None,
        github_owners=await _github_owners(session, project, connectors),
        usable_backends=await _usable_backends(session),
        profiles_unknown=unknown_profiles,
        profiles_unvalidated=unvalidated_profiles,
        profiles_used=used,
        image_blind_models=await _image_blind_models(session, project, workflows, config),
        ticket_budget_set=bool(policy.budgets.ticket_usd),
        daily_budget_set=policy.budgets.daily_project_usd is not None,
        has_owner="project_owner" in memberships,
        responsible=await _responsible_fact(session, project),
        unknown_groups=tuple(unknown_groups),
        announces=bool(policy.findings.notify_severities) or policy.memory.enabled,
        work_items=(
            await session.execute(
                select(func.count()).select_from(WorkItem).where(WorkItem.project_id == project.id)
            )
        ).scalar_one(),
    )


async def project_readiness(session: AsyncSession, project: Project, org_slug: str) -> ProjectReadiness:
    return evaluate(await load_facts(session, project, org_slug))
