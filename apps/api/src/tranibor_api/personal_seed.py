# SPDX-License-Identifier: Apache-2.0
"""A fresh personal installation is usable at once: its starter, in its owner's personal space (ADR 0242 §8).

`main.lifespan` calls `seed_personal_starter` after the bootstrap, in the personal posture only
(`tranibor_core.production.is_personal`). Once the installation's one person exists (the bootstrap's address,
a member of the bootstrap organisation), it:

- **installs the starter from the image's lock**: the offline plugin `personal-assistant` (PP-01, in the
  agents repository) at the version `plugins.lock` names, after the plugins it requires (`requests`), through
  the default plugins' own path (`plugin_defaults.reconcile_org`: every check of the supply chain and of the
  lock, the installer, the audit entry), pre-approved by the deployment as a `default` plugin is (ADR 0093
  §5-6);
- **gives the owner's personal space the template `personal-request`** (`services.personal_spaces`, ADR 0134):
  the space is created if the owner has none yet, and a new one receives what the template delivers through
  the path a project's creation takes (`ensure_defaults(refuse_unenforced=True)`, ADR 0031, ADR 0101). A space
  a conversation or a task opened earlier keeps every workflow it has, and the starter's workflow becomes its
  default;
- **writes the runner's values down**: the space's policy is the template's, with `sandbox.personal_runner`
  at `placement: required` and `credential: [subscription]` (ADR 0241 §2), as its first version or as the
  next one, the earlier versions kept. They are the posture's defaults (`placement.effective_runner_policy`),
  written where a person reads and edits them;
- **keeps every agent stage of the starter on `claude-code`**, the vendor's own CLI, the only backend a run on
  a person's subscription can be (ADR 0241 §5). A starter one of whose agent stages would run on another is
  refused whole. Nothing here switches a backend (`local_demo._follow_mode` is the demonstration's, not this);
- **records that it ran**, in the organisation's settings (`personal_starter`) and the audit trail
  (`personal_seed.seeded`), in the same transaction. A second start finds the record and writes nothing
  (ADR 0008), so what the person changed afterwards (a policy, an uninstalled plugin, another default
  workflow) stays changed.

What it never does: seed outside the personal posture, seed before the owner exists, or stop the API. A lock
without a `personal-assistant` entry (the core's own, until PP-01 is published) logs
`personal_seed.starter_unavailable` and records nothing, so the first start of a release whose lock carries it
seeds it. The starter is read from its verified archive and checked before anything is written (an agent
stage off `claude-code`, a policy with a guard nobody enforces); any refusal on the way, those and the ones
the installer makes (a supply-chain check, a requirement the lock cannot meet), rolls everything back and logs
`personal_seed.failed`, and the next start tries again.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Policy
from tranibor_contracts.project import AgentConfig
from tranibor_contracts.recorded import fold_policy_text
from tranibor_core.errors import TraniborError
from tranibor_core.plugins import Plugin
from tranibor_core.plugins.sources import (
    LOCK,
    DefaultPlugin,
    PluginsConfig,
    SourceError,
    load_config,
    read_lock,
)
from tranibor_core.production import is_personal

from .audit import record
from .config import Settings
from .db.models import Membership, Organization, PolicyDef, Project, User, WorkflowDef
from .db.org_aliases import organisation_by_slug_or_alias
from .db.session import session_scope
from .errors import ApiError
from .logging import get_logger
from .rbac import SYSTEM
from .services.definitions import project_config
from .services.plugin_supply import PluginNotFoundError, PluginVersionUnsupportedError
from .services.templates import Delivery, delivery

logger = get_logger("tranibor.personal_seed")

#: The starter (PP-01) and its template.
STARTER_PLUGIN = "personal-assistant"
STARTER_TEMPLATE_NAME = "personal-request"
STARTER_TEMPLATE = f"plugin:{STARTER_PLUGIN}/{STARTER_TEMPLATE_NAME}"
#: The backend a subscription run is (ADR 0241 §5): every agent stage of the starter runs on it.
STARTER_BACKEND = "claude-code"
#: `sandbox.personal_runner` in the personal space: the posture's defaults (ADR 0242 §8), written down.
PLACEMENT = "required"
CREDENTIAL: tuple[str, ...] = ("subscription",)
#: Where the seed records that it ran, in `organizations.settings`.
RECORD_KEY = "personal_starter"

#: What a start did (`SeedOutcome.outcome`).
SEEDED = "seeded"
ALREADY_SEEDED = "already_seeded"
NOT_PERSONAL = "not_personal"
STARTER_UNAVAILABLE = "starter_unavailable"
NO_OWNER = "no_owner"
FAILED = "failed"


@dataclass(frozen=True)
class SeedOutcome:
    """What a start did, and why when it did nothing."""

    outcome: str
    detail: str = ""
    #: The personal space's slug, when it was seeded now or earlier.
    space: str | None = None
    #: The starter's version, when it was seeded now or earlier.
    version: str | None = None


class _Refused(Exception):  # noqa: N818 - internal: always turned into the outcome `failed`
    """The starter cannot be seeded as it is: everything written so far is rolled back."""


#: What a seed refuses on its way, rolled back and logged; anything else is logged with its trace.
_REFUSALS = (
    _Refused,
    ApiError,
    TraniborError,
    PluginNotFoundError,
    PluginVersionUnsupportedError,
    yaml.YAMLError,
    OSError,
)


def locked_starter(settings: Settings) -> tuple[Path, str] | str:
    """The offline directory and the starter's version its lock names; otherwise why the starter is absent."""
    try:
        directory = load_config(settings.plugins_config or None, settings.plugins_offline or None).offline
    except SourceError as error:
        return f"the plugins configuration cannot be read: {error.message}"
    if directory is None:
        return "no offline plugin directory is set (TRANIBOR_PLUGINS_OFFLINE)"
    try:
        lock = read_lock(Path(directory))
    except SourceError as error:
        return error.message
    if lock is None:
        return f"the offline plugin directory {directory} has no {LOCK}"
    version = lock.get(STARTER_PLUGIN, ("", ""))[0]
    if not version:
        return f"{directory}/{LOCK} has no `{STARTER_PLUGIN}` entry"
    return Path(directory), version


async def seed_personal_starter(settings: Settings) -> SeedOutcome:
    """Seed the starter into the owner's personal space, once. It never raises: the API starts anyway."""
    if not is_personal(settings.env):
        return SeedOutcome(NOT_PERSONAL)
    locked = locked_starter(settings)
    if isinstance(locked, str):
        logger.warning("personal_seed.starter_unavailable", plugin=STARTER_PLUGIN, reason=locked)
        return SeedOutcome(STARTER_UNAVAILABLE, locked)
    try:
        outcome = await _seed(settings, *locked)
    except _REFUSALS as error:
        detail = _detail(error)
        logger.error("personal_seed.failed", plugin=STARTER_PLUGIN, detail=detail)
        return SeedOutcome(FAILED, detail)
    except Exception:  # the API starts whatever the seed meets, and the next start tries again
        logger.exception("personal_seed.failed", plugin=STARTER_PLUGIN)
        return SeedOutcome(FAILED, "an unexpected error, logged with its trace")
    if outcome.outcome == SEEDED:
        logger.info(
            "personal_seed.seeded",
            plugin=STARTER_PLUGIN,
            version=outcome.version,
            project=outcome.space,
            placement=PLACEMENT,
            credential=list(CREDENTIAL),
        )
    return outcome


async def _seed(settings: Settings, directory: Path, version: str) -> SeedOutcome:
    from .services.personal_spaces import find_personal_space

    async with session_scope(orgs="*") as session:
        found = await _the_owner(session, settings)
        if found is None:
            logger.info("personal_seed.no_owner", plugin=STARTER_PLUGIN)
            return SeedOutcome(NO_OWNER, "the bootstrap's person is not a member of its organisation yet")
        owner, organisation = found
        earlier = (organisation.settings or {}).get(RECORD_KEY)
        if earlier is not None:
            return SeedOutcome(ALREADY_SEEDED, space=earlier.get("space"), version=earlier.get("version"))
        space = await find_personal_space(session, organisation, owner)
        backend = (project_config(space).agent if space is not None else AgentConfig()).default_backend
        starter = await _the_starter(settings, version, backend)
        await _install(session, organisation, settings, directory, starter)
        space = await _give_the_space_its_starter(session, organisation, owner, starter)
        organisation.settings = {
            **(organisation.settings or {}),
            RECORD_KEY: {
                "plugin": STARTER_PLUGIN,
                "version": starter.version,
                "template": STARTER_TEMPLATE,
                "space": space.slug,
                "seeded_at": datetime.now(UTC).isoformat(),
            },
        }
        await record(
            session,
            SYSTEM,
            "personal_seed.seeded",
            org_id=organisation.id,
            target_type="project",
            target_id=space.id,
            plugin=STARTER_PLUGIN,
            version=starter.version,
            template=STARTER_TEMPLATE,
            placement=PLACEMENT,
            credential=list(CREDENTIAL),
            backend=STARTER_BACKEND,
        )
        await session.flush()
        return SeedOutcome(SEEDED, space=space.slug, version=starter.version)


def _detail(error: BaseException) -> str:
    if isinstance(error, ApiError):
        reasons = [str(e.get("msg")) for e in error.errors if e.get("msg")]
        return "; ".join([str(error.detail or error.title), *reasons])
    if isinstance(error, SourceError):
        return f"{error.check}: {error.message}"
    return str(error)


# ───────────────────────── the owner, the plugins ─────────────────────────


async def _the_owner(session: AsyncSession, settings: Settings) -> tuple[User, Organization] | None:
    """The installation's one person, the bootstrap's address, and its organisation, whose row is locked for
    the transaction and read under the lock: two starts at once seed once."""
    addresses = settings.bootstrap_admin_emails
    if not settings.bootstrap_org or not addresses:
        return None
    organisation = await organisation_by_slug_or_alias(session, settings.bootstrap_org)
    owner = (await session.execute(select(User).where(User.email == addresses[0]))).scalar_one_or_none()
    if organisation is None or owner is None:
        return None
    member = (
        await session.execute(
            select(Membership.id).where(Membership.user_id == owner.id, Membership.org_id == organisation.id)
        )
    ).first()
    if member is None:
        return None
    locked = (
        await session.execute(
            select(Organization)
            .where(Organization.id == organisation.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return owner, locked


@dataclass(frozen=True)
class _Starter:
    """The starter as its archive ships it, checked before anything is written."""

    version: str
    #: `requires.plugins`, as (name, version range).
    required: list[tuple[str, str]]
    #: What its template delivers.
    template: Delivery
    #: Its template's policy with the runner's values: the YAML stored, and the policy it parses to.
    policy: tuple[str, Policy]


async def _the_starter(settings: Settings, version: str, default_backend: str) -> _Starter:
    """The starter at the lock's version, read from its verified archive, and refused before anything is
    written when it cannot be seeded as it is: an agent stage off `claude-code`, a policy with a guard nobody
    enforces. (A refusal after a write is rolled back on PostgreSQL, the posture's one database.)"""
    from .services.plugin_supply import OFFLINE, plugin_supply

    async with plugin_supply(settings).obtain(OFFLINE, STARTER_PLUGIN, version) as plugin:
        template = _the_template(plugin)
        starter = _Starter(
            plugin.version, _required_plugins(plugin), template, _with_the_runner(template.policy)
        )
    _refuse_another_backend(template.workflows, default_backend)
    _refuse_unenforced_guards(starter.policy[1])
    return starter


async def _install(
    session: AsyncSession, organisation: Organization, settings: Settings, directory: Path, starter: _Starter
) -> None:
    """The plugins the starter requires, then the starter, through the default plugins' path."""
    from .services import plugin_defaults as defaults
    from .services.plugin_supply import OFFLINE

    wanted = (
        *(
            DefaultPlugin(OFFLINE, name, wanted_range, preapproved=True)
            for name, wanted_range in starter.required
        ),
        DefaultPlugin(OFFLINE, STARTER_PLUGIN, starter.version, preapproved=True),
    )
    outcomes = await defaults.reconcile_org(
        session, organisation.id, settings, PluginsConfig(default_plugins=wanted, offline=directory)
    )
    refused = [o for o in outcomes if o.outcome not in {defaults.INSTALLED, defaults.PRESENT}]
    if refused:
        raise _Refused(
            "the starter or a plugin it requires was not installed: "
            + "; ".join(f"`{o.plugin}` {o.outcome}: {o.detail}" for o in refused)
        )


def _required_plugins(plugin: Plugin) -> list[tuple[str, str]]:
    """`requires.plugins` of the starter, as (name, version range)."""
    found: list[tuple[str, str]] = []
    for required in (plugin.manifest.get("requires") or {}).get("plugins") or []:
        if isinstance(required, dict):
            found.append((str(required["name"]), str(required.get("version") or "*")))
        else:
            found.append((str(required), "*"))
    return found


# ───────────────────────── the personal space ─────────────────────────


def _the_template(plugin: Plugin) -> Delivery:
    """What the starter's template `personal-request` delivers, read from the plugin's own files."""
    for ref in (plugin.manifest.get("contents") or {}).get("templates") or []:
        folder = plugin.root / str(ref)
        manifest = yaml.safe_load((folder / "manifest.yaml").read_text(encoding="utf-8")) or {}
        if (manifest.get("metadata") or {}).get("name") == STARTER_TEMPLATE_NAME:
            return delivery(manifest, folder, has_repository=False)
    raise _Refused(f"`{STARTER_PLUGIN}` {plugin.version} ships no template `{STARTER_TEMPLATE_NAME}`")


async def _give_the_space_its_starter(
    session: AsyncSession, organisation: Organization, owner: User, starter: _Starter
) -> Project:
    """The owner's space with the starter's template, its workflow as the default and its policy with the
    runner's values."""
    from .services.definitions import ensure_defaults
    from .services.personal_spaces import personal_space

    space = await personal_space(session, organisation, owner)
    space.template_ref = STARTER_TEMPLATE
    await _write_the_policy(session, space, *starter.policy)
    has_workflows = (
        await session.execute(
            select(WorkflowDef.id)
            .where(WorkflowDef.project_id == space.id, WorkflowDef.is_active.is_(True))
            .limit(1)
        )
    ).first() is not None
    if has_workflows:
        await _publish_beside_its_workflows(
            session, space, starter.template.workflows, starter.template.default
        )
    else:
        # A new space: what the template delivers, through the path a project's creation takes (ADR 0031).
        # Its policy is written above, so this publishes the workflows, the default and the routing.
        await ensure_defaults(session, space, refuse_unenforced=True)
    await session.flush()
    return space


def _refuse_another_backend(workflows: list[str], default_backend: str) -> None:
    """Every agent stage of the starter runs on `claude-code`: its actor names it, or names none on a space
    whose default it is (`activities/stage.py`: the actor's backend, else the project's)."""
    from tranibor_core import parse_workflow

    for source in workflows:
        workflow, _ = parse_workflow(source, strict=False)
        for name, actor in workflow.actors.items():
            backend = getattr(actor, "backend", None) or default_backend
            if actor.type == "agent" and backend != STARTER_BACKEND:
                raise _Refused(
                    f"the stage `{name}` of `{workflow.metadata.name}` runs on `{backend}`: a run on the "
                    f"owner's subscription is the vendor's own CLI, `{STARTER_BACKEND}` (ADR 0241 §5)"
                )


def _with_the_runner(text: str) -> tuple[str, Policy]:
    """`text`, the template's policy, with `sandbox.personal_runner` at the starter's values: the YAML stored
    and the policy it parses to, read as a person's policy is (`PUT /projects/{id}/policy`)."""
    from tranibor_core import parse_policy

    document = yaml.safe_load(fold_policy_text(text))
    if not isinstance(document, dict):
        raise _Refused(f"`{STARTER_TEMPLATE}` ships a policy that is not a mapping")
    sandbox: dict[str, Any] = dict(document.get("sandbox") or {})
    sandbox["personal_runner"] = {
        **dict(sandbox.get("personal_runner") or {}),
        "placement": PLACEMENT,
        "credential": list(CREDENTIAL),
    }
    document["sandbox"] = sandbox
    written = yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=110)
    return written, parse_policy(written)


def _refuse_unenforced_guards(policy: Policy) -> None:
    """The check a project's creation applies to its template's policy (ADR 0101)."""
    from tranibor_core.policy import unenforced_governance

    refused = unenforced_governance(policy)
    if refused:
        raise _Refused(
            f"`{STARTER_TEMPLATE}` ships a policy with guards Tranibor does not enforce (ADR 0101): "
            + "; ".join(issue.message for issue in refused)
        )


async def _write_the_policy(session: AsyncSession, space: Project, text: str, policy: Policy) -> None:
    """The template's policy with the runner's values: the space's first policy, or its next version, the
    earlier ones kept."""
    from .services.definitions import active_policy, report_unenforced_policy

    report_unenforced_policy(policy, space.slug)
    current = await active_policy(session, space.id)
    version = policy.metadata.version
    if current is not None:
        version = max(current.version + 1, version)
        current.is_active = False
        await session.flush()
    session.add(
        PolicyDef(
            project_id=space.id,
            name=policy.metadata.name,
            version=version,
            yaml=text,
            json_doc=policy.model_dump(mode="json", exclude_none=True),
            is_active=True,
        )
    )
    await session.flush()


async def _publish_beside_its_workflows(
    session: AsyncSession, space: Project, workflows: list[str], default: str | None
) -> None:
    """A space opened before the starter was there (a conversation, a task): the starter's workflows are
    published beside its own, which stay active, and the starter's default becomes the space's."""
    from tranibor_core import parse_workflow

    from .services.definitions import active_workflow_named, publish_workflow

    names: list[str] = []
    for source in workflows:
        name = parse_workflow(source, strict=False)[0].metadata.name
        names.append(name)
        current = await active_workflow_named(session, space.id, name)
        if current is None or current.yaml != source:
            await publish_workflow(session, SYSTEM, space, source, source="template", origin=STARTER_TEMPLATE)
    space.default_workflow = default or names[0]


__all__ = [
    "ALREADY_SEEDED",
    "CREDENTIAL",
    "FAILED",
    "NOT_PERSONAL",
    "NO_OWNER",
    "PLACEMENT",
    "RECORD_KEY",
    "SEEDED",
    "STARTER_BACKEND",
    "STARTER_PLUGIN",
    "STARTER_TEMPLATE",
    "STARTER_UNAVAILABLE",
    "SeedOutcome",
    "locked_starter",
    "seed_personal_starter",
]
