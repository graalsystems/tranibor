# SPDX-License-Identifier: Apache-2.0
"""Import an agent from a repository or an upload (ADR 0260, S91-20).

Two calls and no state. The preview pins a commit, reads what it holds and returns a digest of what
it read; it writes nothing. The apply names the commit and the digest, reads again, and answers 409
when the bytes moved. Only a declarative agent is created here, by one administrator: a plugin, a
hosted source or a skill keeps its own gate and its own route (ADR 0231 option A does not cover git).
"""

from __future__ import annotations

import posixpath
import re

from fastapi import APIRouter, status
from sqlalchemy import select
from tranibor_adapters.storage import ObjectStoreError
from tranibor_core.plugins import PluginError

from ..audit import record
from ..config import Settings
from ..db.models import Skill
from ..deps import Config, Db, Me
from ..errors import ApiError, conflict, forbidden, unprocessable, upstream
from ..object_store import object_store
from ..rbac import Permission
from ..schemas import (
    AgentCreate,
    AgentDto,
    AgentImportApply,
    AgentImportItem,
    AgentImportItems,
    AgentImportOutcome,
    AgentImportPreview,
    AgentImportResult,
    AgentImportSource,
)
from ..services import agent_import, plugin_git
from ..services import plugin_approvals as approvals
from ..services import plugin_installer as installer
from ..services.catalogue_rights import CatalogueAction, decide
from ..services.egress import egress_scope, ensure_or_409, skill_import_targets
from ..services.hosted_sources import SourceRefused as HostedSourceRefused
from ..services.hosted_sources import store_source
from ..services.organisations import organisation_by_slug
from ..services.platform_network import check_platform_host, user_agent
from ..services.plugin_sources import GIT_SOURCE, GateReason
from ..services.plugin_supply import (
    PluginNotFoundError,
    PluginVersionUnsupportedError,
    obtain_gated,
    plugin_supply,
)
from ..services.skill_sources import (
    SHA,
    SourceRefused,
    SourceUnavailable,
    allowed,
    folder,
    get_fetcher,
    parse_repo_url,
)
from ..services.skill_views import skill_sources, source_unavailable
from ..services.skills import publish_version
from .agents.registry import create_agent

router = APIRouter(tags=["agents"])


def _item(item: agent_import.ImportItem) -> AgentImportItem:
    applicable = (
        item.shape == "declarative_agent" and item.problem is None and item.gate == "one_administrator"
    )
    return AgentImportItem(**item.as_dict(), applicable=applicable, outcome=_outcome(item))


def _outcome(item: agent_import.ImportItem) -> str:
    """What `apply-items` does with an item (ADR 0260 point 5)."""
    if item.problem:
        return "listed"
    if item.shape == "declarative_agent":
        return "creates"
    if item.shape == "a2a_card":
        return "creates" if item.card_url else "listed"
    if item.shape == "skill":
        return "waits" if item.gate == "second_person" else "creates"
    if item.shape == "plugin":
        return "waits" if item.name else "listed"
    if item.shape == "hosted_sources":
        return "creates" if item.declared else "listed"
    return "listed"


async def _read(
    org: str, body: AgentImportSource, session: Db, principal: Me, settings: Settings, *, pinned: bool
) -> tuple[AgentImportPreview, list[agent_import.ImportItem]]:
    """Resolve, fetch and read. `pinned`: the source names a commit, no reference is resolved."""
    organisation = await organisation_by_slug(session, org)
    if body.document is not None:
        if not principal.can(Permission.AGENT_MANAGE, org):
            raise forbidden("importing an agent definition needs the org_admin role")
        try:
            items, digest = agent_import.snapshot_upload(body.document)
        except SourceRefused as refusal:
            raise unprocessable(str(refusal)) from refusal
        return AgentImportPreview(digest=digest, items=[_item(i) for i in items]), items
    assert body.url is not None
    try:
        source, base = parse_repo_url(body.url), folder(body.path)
    except SourceRefused as refusal:
        raise unprocessable(str(refusal)) from refusal
    sources, _ = await skill_sources(session, organisation)
    if not principal.can(Permission.AGENT_MANAGE, org) and not (
        principal.can(Permission.SKILL_IMPORT, org) and allowed(source, sources)
    ):
        raise forbidden(f"importing from `{source.key}` needs the org_admin role")
    await check_platform_host(session, organisation.id, source.url, "agent source")
    agent = await user_agent(session, organisation.id)
    await ensure_or_409(
        session, principal, organisation, skill_import_targets(source.url),
        allow_egress=body.allow_egress, origin=f"agent-import:{source.key}",
        reason=f"importing an agent from {source.key}", settings=settings,
    )  # fmt: skip
    fetcher = get_fetcher(settings.fakes)
    try:
        async with egress_scope(session, organisation, "api", f"agent-import:{source.key}", settings):
            if pinned:
                sha = body.sha or ""
                if not SHA.match(sha):
                    raise unprocessable(
                        "apply names a full commit SHA (40 hex characters): a branch can move"
                    )
            else:
                sha = await fetcher.resolve(source, body.ref or "HEAD", user_agent=agent)
            content = await fetcher.tarball(source, sha, user_agent=agent)
        items, digest = agent_import.snapshot(content, base)
        if pinned:
            agent_import.attach_sources(content, base, items)
    except SourceRefused as refusal:
        raise unprocessable(str(refusal)) from refusal
    except SourceUnavailable as outage:
        raise source_unavailable(source, outage) from outage
    preview = AgentImportPreview(
        url=source.url, ref=body.ref, sha=sha, path=base, digest=digest, items=[_item(i) for i in items]
    )
    return preview, items


@router.post(
    "/orgs/{org}/agent-imports/preview",
    response_model=AgentImportPreview,
    operation_id="previewAgentImport",
)
async def preview_agent_import(
    org: str, body: AgentImportSource, session: Db, principal: Me, settings: Config
) -> AgentImportPreview:
    """What a repository at a reference, or an uploaded definition, holds and what each item needs.
    Nothing is written: the apply names the commit and the digest this returns."""
    if body.document is None and not body.ref:
        raise unprocessable("`ref` is required to preview a repository")
    preview, _ = await _read(org, body, session, principal, settings, pinned=False)
    return preview


@router.post(
    "/orgs/{org}/agent-imports/apply",
    response_model=AgentDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="applyAgentImport",
)
async def apply_agent_import(
    org: str, body: AgentImportApply, session: Db, principal: Me, settings: Config
) -> AgentDto:
    """Creates the declarative agent a preview listed, if the source still reads the same (409
    otherwise). Every tool it names stays closed until the organisation offers and grants it."""
    if body.document is None and not body.sha:
        raise unprocessable("`sha` is required to apply a repository import")
    preview, items = await _read(org, body, session, principal, settings, pinned=True)
    if preview.digest != body.digest:
        raise conflict("the source changed since the preview: preview it again")
    chosen = next((i for i in items if i.path == body.item), None)
    if chosen is None:
        raise unprocessable(f"`{body.item}` is not among the items the preview listed")
    if chosen.problem:
        raise unprocessable(f"`{chosen.path}` is refused: {chosen.problem}")
    if chosen.shape != "declarative_agent" or chosen.declared is None:
        raise unprocessable(f"a {chosen.shape.replace('_', ' ')} is not created by this route: {chosen.why}")
    declared = chosen.declared
    create = AgentCreate.model_validate(
        {
            "slug": body.slug or declared["slug"],
            "display_name": declared["display_name"],
            "description": declared["description"],
            "spec": declared["spec"],
            "scope": body.scope,
            "project": body.project,
            "message": f"Imported from {preview.url or 'an upload'}"
            + (f" at {preview.sha[:12]}" if preview.sha else ""),
        }
    )
    created = await create_agent(org, create, session, principal)
    organisation = await organisation_by_slug(session, org)
    await record(
        session, principal, "agent.import", org_id=organisation.id,
        agent=create.slug, repo=preview.url, sha=preview.sha, path=chosen.path,
        digest=preview.digest, ignored=chosen.ignored,
    )  # fmt: skip
    return created


_NOT_SLUG = re.compile(r"[^a-z0-9]+")


def _card_slug(name: str | None) -> str | None:
    slug = _NOT_SLUG.sub("-", (name or "").lower()).strip("-")[:63].strip("-")
    return slug or None


async def _apply_agent(
    item: agent_import.ImportItem, body: AgentImportItems, preview: AgentImportPreview, org: str,
    session: Db, principal: Me,
) -> AgentImportOutcome:  # fmt: skip
    """A declarative agent or an A2A card: one administrator creates the agent (ADR 0260 point 5). A
    card is read live and pinned by the registry, behind its egress gate and its credential checks."""
    if not principal.can(Permission.AGENT_MANAGE, org):
        raise forbidden("importing an agent needs the org_admin role")
    if item.shape == "hosted_sources":
        return await _apply_hosted(item, body, preview, org, session, principal)
    if item.shape == "declarative_agent":
        assert item.declared is not None
        declared = item.declared
        slug, name, description, spec = (
            declared["slug"], declared["display_name"], declared["description"], declared["spec"],
        )  # fmt: skip
    else:
        slug = _card_slug(item.name)
        if slug is None or item.card_url is None:
            raise unprocessable("the card names no usable `name` and `url`")
        name, description = item.name or slug, f"A remote agent, registered from {item.path}"
        spec = {"runtime": {"kind": "a2a", "card_url": item.card_url}}
    message = f"Imported from {preview.url or 'an upload'}" + (
        f" at {preview.sha[:12]}" if preview.sha else ""
    )
    create = AgentCreate.model_validate(
        {"slug": slug, "display_name": name, "description": description, "spec": spec,
         "scope": body.scope, "project": body.project, "message": message,
         "kind": "remote" if item.shape == "a2a_card" else "internal"}
    )  # fmt: skip
    created = await create_agent(org, create, session, principal)
    organisation = await organisation_by_slug(session, org)
    await record(
        session, principal, "agent.import", org_id=organisation.id,
        agent=create.slug, repo=preview.url, sha=preview.sha, path=item.path,
        digest=preview.digest, ignored=item.ignored,
    )  # fmt: skip
    return AgentImportOutcome(
        path=item.path,
        shape=item.shape,
        ref=created.slug,
        detail="created a remote agent; its card was read and pinned"
        if item.shape == "a2a_card"
        else "created; every tool it names stays closed until granted",
    )


async def _apply_hosted(
    item: agent_import.ImportItem, body: AgentImportItems, preview: AgentImportPreview, org: str,
    session: Db, principal: Me,
) -> AgentImportOutcome:  # fmt: skip
    """A hosted agent's folder: stored as a source zip under its digest, then the agent is created like
    any hosted agent (ADR 0080 §9). Nothing is built here: the platform builds at publication, and the
    agent reaches production through its release gate."""
    assert item.declared is not None and item.archive is not None
    if not principal.can(Permission.AGENT_MANAGE, org):
        raise forbidden("importing hosted code needs the org_admin role")
    organisation = await organisation_by_slug(session, org)
    try:
        stored = await store_source(object_store(), organisation.id, item.archive)
    except HostedSourceRefused as refusal:
        raise unprocessable(str(refusal)) from refusal
    except ObjectStoreError as error:
        raise upstream("object-store", str(error)) from error
    declared = item.declared
    spec = {
        "instructions": declared["spec"]["instructions"],
        "runtime": {
            "kind": "hosted",
            "source": {
                "type": "zip", "sha256": stored.sha256, "runtime": declared["spec"]["runtime_name"],
                "entry_point": declared["spec"]["entry_point"],
            },
        },
    }  # fmt: skip
    create = AgentCreate.model_validate(
        {"slug": declared["slug"], "display_name": declared["display_name"],
         "description": declared["description"], "spec": spec, "scope": body.scope,
         "project": body.project,
         "message": f"Imported from {preview.url or 'an upload'} at {(preview.sha or '')[:12]}"}
    )  # fmt: skip
    created = await create_agent(org, create, session, principal)
    await record(
        session, principal, "agent.import", org_id=organisation.id, agent=create.slug,
        repo=preview.url, sha=preview.sha, path=item.path, digest=preview.digest,
        source=stored.sha256, files=len(stored.files),
    )  # fmt: skip
    return AgentImportOutcome(
        path=item.path, shape="hosted_sources", ref=created.slug,
        detail=f"created from {len(stored.files)} files ({stored.sha256[:19]}); the platform builds it at "
        "publication and it reaches production through the agent's release gate",
    )  # fmt: skip


async def _apply_skill(
    item: agent_import.ImportItem, preview: AgentImportPreview, org: str, session: Db, principal: Me,
    sources_allow: bool,
) -> tuple[AgentImportOutcome, bool]:  # fmt: skip
    """A skill goes through `publish_version`, the gate of ADR 0050: rated `low` or `medium` it is
    approved, `high` it is a version waiting for a second reviewer. `(outcome, waits)`."""
    organisation = await organisation_by_slug(session, org)
    if not principal.can(Permission.AGENT_MANAGE, org):
        if not principal.can(Permission.SKILL_IMPORT, org) or not sources_allow:
            raise forbidden("importing a skill needs the org_admin role, or an allowlisted source")
        known = (
            await session.execute(
                select(Skill.id).where(Skill.org_id == organisation.id, Skill.slug == item.name)
            )
        ).first()
        if known:
            raise forbidden(f"`{item.name}` is in the library: its next version needs the org_admin role")
    provenance: dict[str, object] = {
        "repo": preview.url, "sha": preview.sha, "path": item.path, "licence": item.licence,
    }  # fmt: skip
    skill, version = await publish_version(
        session, principal, organisation, item.files, None, provenance, executables=item.executables
    )
    if version.review_status == "approved":
        return (
            AgentImportOutcome(
                path=item.path, shape="skill", ref=skill.slug,
                detail=f"published as version {version.version}, rated {version.risk}",
            ),
            False,
        )  # fmt: skip
    return (
        AgentImportOutcome(
            path=item.path, shape="skill", ref=skill.slug,
            detail=f"version {version.version} is rated {version.risk} and not usable yet",
            waits_for="a second administrator's review of the skill", request=str(version.id),
        ),
        True,
    )  # fmt: skip


async def _apply_plugin(
    item: agent_import.ImportItem, preview: AgentImportPreview, org: str, session: Db, principal: Me,
    settings: Settings,
) -> AgentImportOutcome:  # fmt: skip
    """A plugin found in a repository is never installed by the import: it is obtained at the pinned
    commit, checked against the organisation, and recorded as a request for a second administrator
    (ADR 0260 point 5; a git release is not the operator's source, so nothing is waived)."""
    if not decide(principal, org, CatalogueAction.INSTALL).allowed:
        raise forbidden(f"plugins are installed by the administrator of {org}")
    assert item.name is not None and preview.url is not None and preview.sha is not None
    folder_path = "/".join(p for p in (folder(preview.path or ""), posixpath.dirname(item.path)) if p)
    source = plugin_git.source_of(preview.url, preview.sha, folder_path)
    org_id = await installer.org_id_of(session, org)
    try:
        async with obtain_gated(plugin_supply(settings), source, item.name, None) as (plugin, gate):
            if await installer.installed_row(session, org_id, plugin.name) is not None:
                raise conflict(f"`{plugin.name}` is already installed in {org}")
            await installer.check(session, org_id, plugin, settings, replacing=None)
            reasons = (
                *gate.reasons,
                GateReason(
                    "it comes from a git repository, which no source policy waives",
                    kind=GIT_SOURCE, name=plugin.name, detail=preview.url,
                ),
            )  # fmt: skip
            row, _ = await approvals.request(
                session, org_id, approvals.INSTALL, source, plugin, reasons, principal
            )
    except (SourceRefused, PluginNotFoundError, PluginVersionUnsupportedError) as refusal:
        raise unprocessable(str(refusal)) from refusal
    except SourceUnavailable as outage:
        raise unprocessable(f"the repository did not answer: {outage}") from outage
    except PluginError as invalid:
        raise unprocessable(
            "the plugin is not valid", [{"loc": ["plugin"], "msg": p} for p in invalid.problems]
        ) from invalid
    return AgentImportOutcome(
        path=item.path, shape="plugin", ref=plugin.name,
        detail=f"`{plugin.name}` {plugin.version} checked; install requested: {'; '.join(reasons)}",
        waits_for="a second administrator's approval of the plugin install", request=str(row.id),
    )  # fmt: skip


@router.post(
    "/orgs/{org}/agent-imports/apply-items",
    response_model=AgentImportResult,
    status_code=status.HTTP_201_CREATED,
    operation_id="applyAgentImportItems",
)
async def apply_agent_import_items(
    org: str, body: AgentImportItems, session: Db, principal: Me, settings: Config
) -> AgentImportResult:
    """Applies the items a person picked from one preview, each through its own gate: a declarative
    agent and an A2A card are created by one administrator, a skill is published (and waits for a
    second reviewer when it is `high`), a plugin becomes a request for a second administrator's
    approval, hosted sources are refused here. The answer lists what was created, what waits for
    whom, and what was not applied. One item failing does not undo the others."""
    if body.document is None and not body.sha:
        raise unprocessable("`sha` is required to apply a repository import")
    preview, items = await _read(org, body, session, principal, settings, pinned=True)
    if preview.digest != body.digest:
        raise conflict("the source changed since the preview: preview it again")
    by_path = {i.path: i for i in items}
    unknown = [p for p in body.items if p not in by_path]
    if unknown:
        raise unprocessable(f"not among the items the preview listed: {', '.join(unknown)}")
    organisation = await organisation_by_slug(session, org)
    sources_allow = False
    if body.url is not None:
        sources, _ = await skill_sources(session, organisation)
        sources_allow = allowed(parse_repo_url(body.url), sources)
    result = AgentImportResult()
    for path in dict.fromkeys(body.items):
        item = by_path[path]
        refusal = AgentImportOutcome(path=path, shape=item.shape, detail="")
        if item.problem:
            refusal.detail = f"refused: {item.problem}"
            result.refused.append(refusal)
            continue
        if _outcome(item) == "listed":
            refusal.detail = f"not applied here: {item.why}"
            result.refused.append(refusal)
            continue
        try:
            async with session.begin_nested():
                if item.shape == "skill":
                    outcome, waits = await _apply_skill(item, preview, org, session, principal, sources_allow)
                elif item.shape == "plugin":
                    outcome, waits = (
                        await _apply_plugin(item, preview, org, session, principal, settings),
                        True,
                    )
                else:
                    outcome, waits = await _apply_agent(item, body, preview, org, session, principal), False
        except ApiError as error:
            why = "; ".join([error.detail or error.title, *(str(e.get("msg", "")) for e in error.errors)])
            refusal.detail = f"refused: {why}"
            result.refused.append(refusal)
            continue
        (result.waiting if waits else result.created).append(outcome)
    await record(
        session, principal, "agent.import.apply", org_id=organisation.id,
        repo=preview.url, sha=preview.sha, digest=preview.digest,
        created=[o.path for o in result.created], waiting=[o.path for o in result.waiting],
        refused=[o.path for o in result.refused],
    )  # fmt: skip
    return result
