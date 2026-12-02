# SPDX-License-Identifier: Apache-2.0
"""Import an agent from a repository or an upload (ADR 0260, S91-20).

Two calls and no state. The preview pins a commit, reads what it holds and returns a digest of what
it read; it writes nothing. The apply names the commit and the digest, reads again, and answers 409
when the bytes moved. Only a declarative agent is created here, by one administrator: a plugin, a
hosted source or a skill keeps its own gate and its own route (ADR 0231 option A does not cover git).
"""

from __future__ import annotations

from fastapi import APIRouter, status

from ..audit import record
from ..config import Settings
from ..deps import Config, Db, Me
from ..errors import conflict, forbidden, unprocessable
from ..rbac import Permission
from ..schemas import (
    AgentCreate,
    AgentDto,
    AgentImportApply,
    AgentImportItem,
    AgentImportPreview,
    AgentImportSource,
)
from ..services import agent_import
from ..services.egress import egress_scope, ensure_or_409, skill_import_targets
from ..services.organisations import organisation_by_slug
from ..services.platform_network import check_platform_host, user_agent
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
from .agents.registry import create_agent

router = APIRouter(tags=["agents"])


def _item(item: agent_import.ImportItem) -> AgentImportItem:
    applicable = (
        item.shape == "declarative_agent" and item.problem is None and item.gate == "one_administrator"
    )
    return AgentImportItem(**item.as_dict(), applicable=applicable)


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
    assert body.repo_url is not None
    try:
        source, base = parse_repo_url(body.repo_url), folder(body.path)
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
    except SourceRefused as refusal:
        raise unprocessable(str(refusal)) from refusal
    except SourceUnavailable as outage:
        raise source_unavailable(source, outage) from outage
    preview = AgentImportPreview(
        repo=source.url, ref=body.ref, sha=sha, path=base, digest=digest, items=[_item(i) for i in items]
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
            "message": f"Imported from {preview.repo or 'an upload'}"
            + (f" at {preview.sha[:12]}" if preview.sha else ""),
        }
    )
    created = await create_agent(org, create, session, principal)
    organisation = await organisation_by_slug(session, org)
    await record(
        session, principal, "agent.import", org_id=organisation.id,
        agent=create.slug, repo=preview.repo, sha=preview.sha, path=chosen.path,
        digest=preview.digest, ignored=chosen.ignored,
    )  # fmt: skip
    return created
