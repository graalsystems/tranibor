# SPDX-License-Identifier: Apache-2.0
"""A fresh personal installation is usable at once: its starter, in its owner's personal space (ADR 0242 §8).

`main.lifespan` calls `seed_personal_starter` after the bootstrap, in the personal posture only
(`tranibor_core.production.is_personal`). Once the installation's one person exists (the bootstrap's address,
a member of the bootstrap organisation), it:

- **installs the starter from the image's lock**: the offline plugin `personal-assistant` (PP-01, in the
  agents repository) at the version `plugins.lock` names, after the plugins it requires (`requests`), through
  the default plugins' own path (`plugin_defaults.reconcile_org`: every check of the supply chain and of the
  lock, the installer, the audit entry). It approves nothing on anyone's behalf: a plugin the second
  administrator's gate would hold (a server, a high-risk skill, ADR 0093 §4, ADR 0231) is not pre-approved,
  and the seed is refused. What the organisation already has must be what was checked: a `personal-assistant`
  installed at another version or content, or a required plugin installed outside the starter's range, is
  refused too, since the default plugins' path keeps a plugin present at any version;
- **gives the owner's personal space the template `personal-request`** (`services.personal_spaces`, ADR 0134):
  the space is created if the owner has none yet, and a new one receives what the template delivers through
  the path a project's creation takes (`ensure_defaults`, ADR 0031), its policy the template's with the
  runner's values. A space a conversation or a task opened earlier keeps every workflow it has and its own
  policy, and the starter's workflow becomes its default;
- **writes the runner's values down**: `sandbox.personal_runner` at `placement: required` and `credential:
  [subscription]` (ADR 0264 §2), the posture's defaults (`placement.effective_runner_policy`), written where
  a person reads and edits them. A new space's policy holds exactly these two keys there. An earlier space's
  policy is kept as it is, and receives them as its next version, the same text with these two values set
  (its comments and layout kept, `_runner_set_in`) and audited `policy.put` by the platform, only while it
  still holds the schema's defaults (`never`, `[gateway]`): any other value there is a person's choice and
  stays;
- **turns secret masking off where nobody wrote it**: `sandbox.llm_security_analyzer: false` (S89-18b). A
  gateway guardrail cannot apply to a subscription run, whose model calls never cross the gateway (ADR 0264
  §5), and since S91-07 the schema's default is `true`, so the posture's every run would be refused. It is
  decided on what the policy's text says, not on its stored value (a full dump that has lost which keys were
  written): a text that writes the key, or `content.secrets`, keeps it, `true` included, and a subscription
  run is then refused with a message naming the setting. Where the organisation's ceiling requires secret
  masking (`guardrails.secret_masking`, `content.secrets: mask`) `false` is not written either, since the
  policy route would refuse it. A space this seed already seeded keeps its stored policy (the seed writes
  once). The hosted presets keep S91-07's default;
- **keeps every agent stage of the starter on `claude-code`**, the vendor's own CLI, the only backend a run on
  a person's subscription can be (ADR 0264 §5): every agent actor of its workflows names it itself, which wins
  over its agent's spec and the space's default (`stage_backend._agent_plan`). A starter one of whose agent
  actors names another, or none, is refused whole. Nothing here switches a backend (`local_demo._follow_mode`
  is the demonstration's, not this);
- **records that it ran**, in the organisation's settings (`personal_starter`) and the audit trail
  (`personal_seed.seeded`), in the same transaction. A second start finds the record and writes nothing
  (ADR 0008), so what the person changed afterwards (a policy, an uninstalled plugin, another default
  workflow) stays changed.

What it never does: seed outside the personal posture, seed before the owner exists, or stop the API. A lock
without a `personal-assistant` entry (the core's own, until PP-01 is published) logs
`personal_seed.starter_unavailable` and records nothing, so the first start of a release whose lock carries it
seeds it. The starter is read from its verified archive and checked before anything is written (the gate, an
agent stage off `claude-code`, a policy with a guard nobody enforces, ADR 0101, a version installed
otherwise); any refusal on the way, those and the ones the installer makes (a supply-chain check, a
requirement the lock cannot meet, a plugin waiting for its second approval), rolls everything back on
PostgreSQL, the posture's one database, and logs `personal_seed.failed`, and the next start tries again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_contracts import Policy
from tranibor_contracts.policy import PersonalRunnerPolicy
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
from tranibor_core.plugins.versions import VersionError, admits
from tranibor_core.production import is_personal

from .audit import record
from .config import Settings
from .db.models import Membership, Organization, OrgPlugin, PolicyDef, Project, User, WorkflowDef
from .db.org_aliases import organisation_by_slug_or_alias
from .db.session import session_scope
from .errors import ApiError
from .logging import get_logger
from .rbac import SYSTEM
from .services.plugin_supply import PluginNotFoundError, PluginVersionUnsupportedError
from .services.templates import Delivery, delivery

logger = get_logger("tranibor.personal_seed")

#: The starter (PP-01) and its template.
STARTER_PLUGIN = "personal-assistant"
STARTER_TEMPLATE_NAME = "personal-request"
STARTER_TEMPLATE = f"plugin:{STARTER_PLUGIN}/{STARTER_TEMPLATE_NAME}"
#: The backend a subscription run is (ADR 0264 §5): every agent stage of the starter runs on it.
STARTER_BACKEND = "claude-code"
#: `sandbox.personal_runner` in the personal space: the posture's defaults (ADR 0242 §8), written down.
PLACEMENT = "required"
#: `sandbox.llm_security_analyzer` where no policy wrote it: a subscription run cannot be masked (S89-18b).
ANALYZER = False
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
    async with session_scope(orgs="*") as session:
        found = await _the_owner(session, settings)
        if found is None:
            logger.info("personal_seed.no_owner", plugin=STARTER_PLUGIN)
            return SeedOutcome(NO_OWNER, "the bootstrap's person is not a member of its organisation yet")
        owner, organisation = found
        earlier = (organisation.settings or {}).get(RECORD_KEY)
        if earlier is not None:
            return SeedOutcome(ALREADY_SEEDED, space=earlier.get("space"), version=earlier.get("version"))
        starter = await _the_starter(settings, version)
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
    """The installation's one person, the bootstrap's address and a member of the bootstrap organisation, and
    that organisation, whose row is locked for the transaction and read under the lock: two starts at once
    seed once. `FOR NO KEY UPDATE`, as `routers/internal.py` locks a row: it still serialises two seeds, but
    leaves the foreign-key checks on the organisation (`FOR KEY SHARE`, by every write that names it: an audit
    entry, a plugin, a project) free, so the seed holds up none of them and cannot deadlock with one against
    the audit chain's head."""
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
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    return owner, locked


@dataclass(frozen=True)
class _Starter:
    """The starter as its archive ships it, checked before anything is written."""

    version: str
    #: Its content digest, the lock's.
    digest: str
    #: `requires.plugins`, as (name, version range).
    required: list[tuple[str, str]]
    #: What its template delivers.
    template: Delivery
    #: Its template's policy with the runner's values: the YAML stored, and the policy it parses to.
    policy: tuple[str, Policy]


async def _the_starter(settings: Settings, version: str) -> _Starter:
    """The starter at the lock's version, read from its verified archive, and refused before anything is
    written when it cannot be seeded as it is: a plugin the second administrator's gate holds, an agent stage
    off `claude-code`, a policy with a guard nobody enforces (ADR 0101, the check a project's creation applies
    to its template's policy). A refusal after a write is rolled back on PostgreSQL, the posture's one
    database."""
    from .services.plugin_sources import assess_plugin
    from .services.plugin_supply import OFFLINE, plugin_supply

    async with plugin_supply(settings).obtain(OFFLINE, STARTER_PLUGIN, version) as plugin:
        _refuse_what_waits_for_a_second_person(plugin.name, plugin.version, assess_plugin(plugin).reasons)
        template = _the_template(plugin)
        starter = _Starter(
            plugin.version,
            plugin.digest,
            _required_plugins(plugin),
            template,
            _with_the_runner(template.policy),
        )
    _refuse_another_backend(template.workflows)
    _refuse_unenforced_guards(starter.policy[1])
    return starter


def _refuse_what_waits_for_a_second_person(name: str, version: str, reasons: tuple[str, ...]) -> None:
    """The seed approves nothing on anyone's behalf: a plugin the gate sends to a second administrator (ADR
    0093 §4) is not pre-approved here, since ADR 0231 names the only two ways around that person (a sole
    administrator's own approval, the deployment's `defaultPlugins` values) and the seed is neither."""
    if reasons:
        raise _Refused(
            f"`{name}` {version} waits for a second administrator's approval ({'; '.join(reasons)}): the "
            "seed approves nothing on anyone's behalf (ADR 0093 §4, ADR 0231)"
        )


async def _install(
    session: AsyncSession, organisation: Organization, settings: Settings, directory: Path, starter: _Starter
) -> None:
    """The plugins the starter requires, then the starter, through the default plugins' path, never
    pre-approved: one the gate sends to a second administrator comes back `pending_approval`, a refusal like
    any other. What the organisation has is checked before and after: the path keeps a plugin present at any
    version, so the starter's archive checked must be the one installed, and a required plugin's version
    inside the starter's range."""
    from .services import plugin_defaults as defaults
    from .services.plugin_supply import OFFLINE

    await _refuse_another_version(session, organisation.id, starter)
    wanted = (
        *(DefaultPlugin(OFFLINE, name, wanted_range) for name, wanted_range in starter.required),
        DefaultPlugin(OFFLINE, STARTER_PLUGIN, starter.version),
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
    # Again once installed: a person's install between the first check and the path's own lock is kept by it.
    await _refuse_another_version(session, organisation.id, starter)


async def _refuse_another_version(session: AsyncSession, org_id: str, starter: _Starter) -> None:
    """What the organisation has installed is what the seed checked: `personal-assistant` at the lock's
    version and digest, each plugin it requires at a version inside its range."""
    names = [STARTER_PLUGIN, *(name for name, _ in starter.required)]
    installed = {
        row.name: row
        for row in (
            await session.execute(
                select(OrgPlugin).where(OrgPlugin.org_id == org_id, OrgPlugin.name.in_(names))
            )
        ).scalars()
    }
    found = installed.get(STARTER_PLUGIN)
    if found is not None and (found.version, found.digest) != (starter.version, starter.digest):
        raise _Refused(
            f"the organisation has `{STARTER_PLUGIN}` {found.version} ({found.digest}) installed, not "
            f"the {starter.version} ({starter.digest}) the lock names and the seed checked: uninstall or "
            "upgrade it"
        )
    for name, wanted_range in starter.required:
        row = installed.get(name)
        if row is not None and not _within(wanted_range, row.version):
            raise _Refused(
                f"`{STARTER_PLUGIN}` {starter.version} requires `{name}` {wanted_range}; the organisation "
                f"has {row.version} installed"
            )


def _within(wanted_range: str, version: str) -> bool:
    try:
        return wanted_range == "*" or admits(wanted_range, version)
    except VersionError:
        return False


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
    """The owner's space with the starter's template, its workflow as the default and the runner's values
    written down: in the template's policy for a space without one, in the space's own policy otherwise."""
    from .services.definitions import active_policy, ensure_defaults
    from .services.personal_spaces import personal_space

    space = await personal_space(session, organisation, owner)
    space.template_ref = STARTER_TEMPLATE
    current = await active_policy(session, space.id)
    masking = _masking_required(organisation)
    if current is None:
        # `starter.policy` was checked from the archive, without the organisation; what is written is decided
        # with its ceiling (`_masking_required`).
        await _write_the_template_policy(
            session, space, *_with_the_runner(starter.template.policy, masking_required=masking)
        )
    else:
        await _write_the_runner_down(session, space, current, masking_required=masking)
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
        # Its policy is written above, so this publishes the workflows, the default and the routing; the
        # policy's guards were checked from the archive (`_the_starter`, ADR 0101), so `refuse_unenforced`
        # would have nothing left to check here.
        await ensure_defaults(session, space)
    await session.flush()
    return space


def _refuse_another_backend(workflows: list[str]) -> None:
    """Every agent stage of the starter runs on `claude-code`, because its actor names it itself. The
    orchestrator takes the actor's backend first, then its agent's spec or runtime, then the space's default
    (`stage_backend._agent_plan`, `activities/stage.py`): only the first is read from the starter alone, so an
    agent actor that names none is refused as one that names another."""
    from tranibor_core import parse_workflow

    for source in workflows:
        workflow, _ = parse_workflow(source, strict=False)
        for name, actor in workflow.actors.items():
            if actor.type != "agent":
                continue
            backend = getattr(actor, "backend", None)
            if backend is None:
                raise _Refused(
                    f"the stage `{name}` of `{workflow.metadata.name}` names no backend: its agent's spec or "
                    f"the space's default would choose it, and a run on the owner's subscription is the "
                    f"vendor's own CLI, `{STARTER_BACKEND}`, named by the actor itself (ADR 0264 §5)"
                )
            if backend != STARTER_BACKEND:
                raise _Refused(
                    f"the stage `{name}` of `{workflow.metadata.name}` runs on `{backend}`: a run on the "
                    f"owner's subscription is the vendor's own CLI, `{STARTER_BACKEND}` (ADR 0264 §5)"
                )


def _with_the_runner(text: str, *, masking_required: bool = False) -> tuple[str, Policy]:
    """`text`, the template's policy, with `sandbox.personal_runner` exactly at the starter's two values: the
    YAML stored and the policy it parses to, read as a person's policy is (`PUT /projects/{id}/policy`). The
    template's other keys there are not written by the platform: `native: accepted`, ADR 0222's opt-out, is
    the organisation's to write, never the deployment's (ADR 0262 §10). `masking_required`: the organisation's
    ceiling refuses `llm_security_analyzer: false` (`_masking_required`), which is then not written."""
    from tranibor_core import parse_policy

    document = yaml.safe_load(fold_policy_text(text))
    if not isinstance(document, dict):
        raise _Refused(f"`{STARTER_TEMPLATE}` ships a policy that is not a mapping")
    sandbox: dict[str, Any] = dict(document.get("sandbox") or {})
    sandbox["personal_runner"] = {"placement": PLACEMENT, "credential": list(CREDENTIAL)}
    if _analyzer_unwritten(document) and not masking_required:
        sandbox["llm_security_analyzer"] = ANALYZER
    document["sandbox"] = sandbox
    written = yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=110)
    return written, parse_policy(written)


def _masking_required(organisation: Organization) -> bool:
    """The organisation's ceiling requires secret masking (`guardrails.secret_masking`, or `content.secrets:
    mask`, which the load applies as the same setting): `llm_security_analyzer: false` is an excess the policy
    route refuses (`policy_ceiling.widenings`) and the load forces back to `true`, so the seed does not write
    it and the run keeps its refusal."""
    from .services.definitions import ceiling_of

    ceiling = ceiling_of(organisation)
    if ceiling is None:
        return False
    return ceiling.guardrails.secret_masking is not None or (
        ceiling.content is not None and ceiling.content.secrets == "mask"
    )


def _analyzer_unwritten(document: dict[str, Any]) -> bool:
    """No text wrote the masking: neither `sandbox.llm_security_analyzer` nor its readable name
    `content.secrets` (one setting, ADR 0257 §7, whose two names may not differ)."""
    sandbox = document.get("sandbox") or {}
    content = document.get("content") or {}
    return "llm_security_analyzer" not in sandbox and (
        not isinstance(content, dict) or content.get("secrets") is None
    )


def _refuse_unenforced_guards(policy: Policy) -> None:
    """The check a project's creation applies to its template's policy (ADR 0101)."""
    from tranibor_core.policy import unenforced_governance

    refused = unenforced_governance(policy)
    if refused:
        raise _Refused(
            f"`{STARTER_TEMPLATE}` ships a policy with guards Tranibor does not enforce (ADR 0101): "
            + "; ".join(issue.message for issue in refused)
        )


async def _write_the_template_policy(
    session: AsyncSession, space: Project, text: str, policy: Policy
) -> None:
    """The template's policy with the runner's values: the first policy of a space that has none."""
    from .services.definitions import report_unenforced_policy

    report_unenforced_policy(policy, space.slug)
    session.add(
        PolicyDef(
            project_id=space.id,
            name=policy.metadata.name,
            version=policy.metadata.version,
            yaml=text,
            json_doc=policy.model_dump(mode="json", exclude_none=True),
            is_active=True,
        )
    )
    await session.flush()


async def _write_the_runner_down(
    session: AsyncSession, space: Project, current: PolicyDef, *, masking_required: bool = False
) -> None:
    """The space's own policy, kept: whoever wrote it, a person through `PUT /projects/{id}/policy` or the
    defaults a space receives, its document stands. Only while its `sandbox.personal_runner` still holds the
    schema's defaults (`never`, `[gateway]`, which the posture reads as the starter's values) is its next
    version written: the same text with `placement` and `credential` set (`_runner_set_in`), the earlier
    version kept and the change audited `policy.put` by the platform. Any other value is a person's choice and
    stays."""
    from tranibor_core import parse_policy

    from .services.definitions import policy_model

    runner, schema = policy_model(current).sandbox.personal_runner, PersonalRunnerPolicy()
    if (runner.placement, list(runner.credential)) != (schema.placement, list(schema.credential)):
        return
    text = fold_policy_text(current.yaml)
    document = yaml.safe_load(text)
    if not isinstance(document, dict):
        raise _Refused(f"the policy of the personal space `{space.slug}` is not a mapping")
    sandbox: dict[str, Any] = dict(document.get("sandbox") or {})
    sandbox["personal_runner"] = {
        **dict(sandbox.get("personal_runner") or {}),
        "placement": PLACEMENT,
        "credential": list(CREDENTIAL),
    }
    document["sandbox"] = sandbox
    written = _runner_set_in(text, document) or yaml.safe_dump(
        document, sort_keys=False, allow_unicode=True, width=110
    )
    if (
        _analyzer_unwritten(document) and not masking_required
    ):  # `document` is the owner's text, read before the runner's values
        sandbox["llm_security_analyzer"] = ANALYZER
        written = _analyzer_set_in(written, document) or yaml.safe_dump(
            document, sort_keys=False, allow_unicode=True, width=110
        )
    policy = parse_policy(written)
    current.is_active = False
    await session.flush()
    row = PolicyDef(
        project_id=space.id,
        name=policy.metadata.name,
        version=max(current.version + 1, policy.metadata.version),
        yaml=written,
        json_doc=policy.model_dump(mode="json", exclude_none=True),
        is_active=True,
    )
    session.add(row)
    await session.flush()
    await record(
        session,
        SYSTEM,
        "policy.put",
        org_id=space.org_id,
        target_type="policy",
        target_id=row.id,
        name=row.name,
        reason="personal_seed",
    )


#: A key at the start of a line, the rest of the line after its colon.
_KEY = re.compile(r"^(?P<indent> *)(?P<key>[^\s#:][^:#]*):(?P<rest>.*)$")
#: `placement:` or `credential:`, its value and a trailing comment.
_RUNNER_KEY = re.compile(
    r"^(?P<indent> *)(?P<key>placement|credential):(?P<value>[^#]*?)(?P<comment>\s+#.*)?$"
)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _content(line: str) -> bool:
    """A line that holds YAML, not a blank one or a comment."""
    return bool(line.strip()) and not line.lstrip().startswith("#")


def _keys_at(lines: list[str], first: int, end: int, indent: int, key: str) -> list[int]:
    """The lines of `lines[first:end]` that open `key` at `indent`."""
    return [
        index
        for index in range(first, end)
        if _content(lines[index])
        and (found := _KEY.match(lines[index])) is not None
        and len(found["indent"]) == indent
        and found["key"] == key
    ]


def _end_of_block(lines: list[str], start: int, indent: int) -> int:
    """The index after the mapping block that `lines[start]` opens at `indent`: up to the next content line
    at `indent` or less, the comments and blank lines before it left outside."""
    end = start + 1
    for index in range(start + 1, len(lines)):
        if _content(lines[index]):
            if _indent(lines[index]) <= indent:
                break
            end = index + 1
    return end


def _end_of_sequence(lines: list[str], start: int, indent: int) -> int:
    """The index after the block sequence under the key `lines[start]` opens at `indent`: its items may stand
    at the key's own indentation."""
    end = start + 1
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if not _content(line):
            continue
        if _indent(line) > indent or (_indent(line) == indent and line.lstrip().startswith("-")):
            end = index + 1
            continue
        break
    return end


def _runner_set_in(text: str, wanted: dict[str, Any]) -> str | None:
    """The owner's text with only `sandbox.personal_runner`'s `placement` and `credential` set: their
    comments, their order and their layout kept, as `PUT /projects/{id}/policy` stored them. The two lines
    are replaced where the owner wrote them (a trailing comment kept, a block sequence folded into
    `[subscription]`) and inserted where they wrote none. None when the text is not in block style there, or
    when the edit would not read back as `wanted`: the caller then renders the document again from its data,
    as `fold_policy_text` does."""
    lines = text.splitlines()
    values = {"placement": PLACEMENT, "credential": f"[{', '.join(CREDENTIAL)}]"}

    def written(indent: int, keys: dict[str, str]) -> list[str]:
        return [f"{' ' * indent}{key}: {value}" for key, value in keys.items()]

    sandboxes = _keys_at(lines, 0, len(lines), 0, "sandbox")
    if not sandboxes:
        lines += ["sandbox:", "  personal_runner:", *written(4, values)]
    elif len(sandboxes) > 1 or _content(lines[sandboxes[0]].split(":", 1)[1]):
        return None  # a key written twice, or `sandbox: {...}`
    else:
        start = sandboxes[0]
        end = _end_of_block(lines, start, 0)
        children = [index for index in range(start + 1, end) if _content(lines[index])]
        step = _indent(lines[children[0]]) if children else 2
        runners = _keys_at(lines, start + 1, end, step, "personal_runner")
        if not runners:
            lines[start + 1 : start + 1] = [" " * step + "personal_runner:", *written(2 * step, values)]
        elif len(runners) > 1 or _content(lines[runners[0]].split(":", 1)[1]):
            return None  # a key written twice, or `personal_runner: {...}`
        else:
            header = runners[0]
            inner = [i for i in range(header + 1, _end_of_block(lines, header, step)) if _content(lines[i])]
            deeper = _indent(lines[inner[0]]) if inner else 2 * step
            missing = dict(values)
            # From the last line, so that what is removed moves no line still to be read.
            for index in reversed(inner):
                found = _RUNNER_KEY.match(lines[index])
                if found is None or len(found["indent"]) != deeper:
                    continue
                if not found["value"].strip():
                    # A block sequence under the key: its items go, its comments stay.
                    items = slice(index + 1, _end_of_sequence(lines, index, deeper))
                    lines[items] = [line for line in lines[items] if not _content(line)]
                key = found["key"]
                missing.pop(key, None)
                lines[index] = f"{found['indent']}{key}: {values[key]}{found['comment'] or ''}"
            lines[header + 1 : header + 1] = written(deeper, missing)
    edited = "\n".join(lines) + "\n"
    try:
        return edited if yaml.safe_load(edited) == wanted else None
    except yaml.YAMLError:
        return None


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


def _analyzer_set_in(text: str, wanted: dict[str, Any]) -> str | None:
    """`text` (the owner's, the runner's values already set) with `sandbox.llm_security_analyzer: false` added
    as the last key of its block `sandbox`: their comments, order and layout kept. None when `sandbox` is not
    a block there, or when the edit would not read back as `wanted`: the caller then renders it from data."""
    lines = text.splitlines()
    sandboxes = _keys_at(lines, 0, len(lines), 0, "sandbox")
    if len(sandboxes) != 1 or _content(lines[sandboxes[0]].split(":", 1)[1]):
        return None
    start = sandboxes[0]
    end = _end_of_block(lines, start, 0)
    children = [i for i in range(start + 1, end) if _content(lines[i])]
    step = _indent(lines[children[0]]) if children else 2
    lines.insert(end, f"{' ' * step}llm_security_analyzer: {str(ANALYZER).lower()}")
    edited = "\n".join(lines) + "\n"
    try:
        return edited if yaml.safe_load(edited) == wanted else None
    except yaml.YAMLError:
        return None
