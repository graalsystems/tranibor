# SPDX-License-Identifier: Apache-2.0
"""Publishing, restoring and reading the immutable versions of an agent."""

from __future__ import annotations

from typing import Annotated, Literal

import yaml
from fastapi import Query, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.storage import ObjectStoreError

from ...audit import record
from ...db.models import (
    Agent,
    AgentVersion,
    Organization,
)
from ...deps import Db, Me
from ...errors import ApiError, conflict, not_found, unprocessable, upstream
from ...object_store import object_store
from ...rbac import Permission
from ...schemas import (
    AgentSourceFile,
    AgentSpec,
    AgentVersionDto,
    AgentVersionPublish,
    AgentVersionRestore,
)
from ...schemas.agents import AgentAccess, check_remote_kind
from ...services.agent_access import (
    enforce_decision,
    load_visible_agent,
    project_in_org,
    require_read,
)
from ...services.agent_evals import gate
from ...services.agent_export import export_of, sheet
from ...services.agent_governance import (
    Action,
    Subject,
    decide,
)
from ...services.agent_reach import access_of, version_of_project
from ...services.agent_releases import (
    after_publish,
)
from ...services.agent_responsible import tell_refused_by_evals
from ...services.agent_views import agent_pins, agent_version_dto, agent_versions
from ...services.agents import (
    digest,
    require_complete,
    version_errors,
)
from ...services.egress import egress_gate_for_remote_agent
from ...services.guardrails import refuse_unjudged
from ...services.hosted_builds import builds_for
from ...services.hosted_images import pin_hosted_runtime
from ...services.hosted_sources import FileNotInSource, SourceRefused, read_source_file
from ...services.memory_access import check_bindings_at_publish
from ...services.network import check_agent_network
from ...services.remote_agents import pin_remote_runtime
from ._common import _grants_bound, _model_allowed, _skills_usable
from ._router import Slug, router


async def _append_version(  # noqa: PLR0913 - the actors and the three ways a version is made
    session: AsyncSession,
    principal: Me,
    org: str,
    organisation: Organization,
    agent: Agent,
    subject: Subject,
    spec: AgentSpec,
    *,
    message: str | None,
    restored_from: AgentVersion | None = None,
    base_version: int | None = None,
    allow_egress: bool = False,
    hold: bool = False,
) -> AgentVersion:
    """The one way a version is appended (S40-12, ADR 0076): who may publish, the spec's own checks,
    the eval gate — and, when `base_version` is given, the two refusals that make a publication
    deliberate: the latest moved since the author read it (`stale_base`), or nothing changed
    (`no_change`). A restore carries the source's exact spec and checksum. Nothing is ever rewritten.
    A remote agent's card host is opened first (S39-22, ADR 0066), with `allow_egress`."""
    enforce_decision(decide(principal, org, subject, Action.PUBLISH))
    version_errors(spec)
    if restored_from is None:
        refuse_unjudged(spec.content, "spec")
        await require_complete(session, organisation.id, agent.kind, spec)
    await check_agent_network(session, organisation.id, spec)
    await _skills_usable(session, organisation, spec)
    await _model_allowed(session, organisation, spec, project=subject.project_slug)
    if restored_from is None:
        # A restore carries a version already published: its constraints were judged then.
        await _grants_bound(session, organisation, spec)
    try:
        check_remote_kind(agent.kind, spec)
    except ValueError as erreur:
        raise unprocessable(str(erreur)) from erreur
    await check_bindings_at_publish(session, principal, organisation, spec, project_slug=subject.project_slug)
    await egress_gate_for_remote_agent(session, principal, organisation, spec, allow_egress)
    spec = await pin_remote_runtime(session, organisation.id, spec)
    if restored_from is None:
        # A restore keeps the digest its version was published with: the stored bytes, not the tag now.
        spec = await pin_hosted_runtime(session, organisation.id, spec)
    if agent.status == "revoked":
        raise conflict(f"agent `{agent.slug}` is revoked: it can no longer publish")
    if agent.lifecycle == "retired":
        raise conflict(f"agent `{agent.slug}` is retired: it can no longer publish")
    versions = await agent_versions(session, agent)
    latest_row = versions[0] if versions else None
    version_number = latest_row.version if latest_row else 0
    checksum = restored_from.checksum if restored_from is not None else digest(spec)
    if base_version is not None:
        if base_version != version_number:
            author = latest_row.created_by if latest_row and latest_row.created_by else "someone"
            raise conflict(
                f"v{version_number} of `{agent.slug}` was published by {author} "
                f"since you started from v{base_version}",
                extra={
                    "code": "stale_base",
                    "latest_version": version_number,
                    "latest_author": latest_row.created_by if latest_row else None,
                },
            )
        if latest_row is not None and checksum == latest_row.checksum:
            raise conflict(
                f"nothing changed since v{version_number}",
                extra={"code": "no_change", "latest_version": version_number},
            )
    # The published version's eval suite, and the new one's, gate the publication (S32-03).
    try:
        gate(spec, AgentSpec.model_validate(latest_row.spec) if latest_row else None)
    except ApiError as refused:
        failing = [str(e["loc"][-1]) for e in refused.errors or []]
        await tell_refused_by_evals(
            organisation, agent, principal, version=version_number + 1, gesture="publication", failing=failing
        )
        raise
    db_row = AgentVersion(
        agent_id=agent.id,
        org_id=organisation.id,
        version=version_number + 1,
        spec=restored_from.spec if restored_from is not None else spec.model_dump(mode="json"),
        checksum=checksum,
        created_by=principal.email,
        message=message,
        restored_from=restored_from.version if restored_from is not None else None,
    )
    session.add(db_row)
    await session.flush()
    await record(
        session,
        principal,
        "agent.publish",
        org_id=organisation.id,
        target_type="agent",
        target_id=agent.id,
        version=db_row.version,
        **({"restored_from": db_row.restored_from} if db_row.restored_from else {}),
        **({"message_chars": len(message)} if message else {}),
    )
    # What saving a revision does to the channels is the agent's policy (ADR 0071).
    await after_publish(session, principal, agent, db_row.version, principal.email, hold=hold)
    return db_row


@router.post(
    "/orgs/{org}/agents/{slug}/versions",
    response_model=AgentVersionDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="publishAgentVersion",
)
async def publish_version(
    org: str, slug: Slug, body: AgentSpec, session: Db, principal: Me, allow_egress: bool = False
) -> AgentVersionDto:
    """The next version; none is ever rewritten. Superseded by `publishAgentVersionWithMessage`
    (a message, a base): kept as is for the clients written before, which publish with no message."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    db_row = await _append_version(
        session, principal, org, organisation, agent, subject, body, message=None, allow_egress=allow_egress
    )
    return agent_version_dto(db_row, agent, builds=await builds_for(session, agent.org_id, [db_row.spec]))


@router.post(
    "/orgs/{org}/agents/{slug}/versions/publish",
    response_model=AgentVersionDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="publishAgentVersionWithMessage",
)
async def publish_version_with_message(
    org: str, slug: Slug, body: AgentVersionPublish, session: Db, principal: Me, allow_egress: bool = False
) -> AgentVersionDto:
    """The next version, with the author's message, from the version they read: 409 `stale_base` when
    the latest moved meanwhile, 409 `no_change` when the spec equals the latest's (S40-12)."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    db_row = await _append_version(
        session,
        principal,
        org,
        organisation,
        agent,
        subject,
        body.spec,
        message=body.message,
        base_version=body.base_version,
        allow_egress=allow_egress,
    )
    return agent_version_dto(db_row, agent, builds=await builds_for(session, agent.org_id, [db_row.spec]))


@router.post(
    "/orgs/{org}/agents/{slug}/versions/{version}/restore",
    response_model=AgentVersionDto,
    status_code=status.HTTP_201_CREATED,
    operation_id="restoreAgentVersion",
)
async def restore_version(
    org: str, slug: Slug, version: int, body: AgentVersionRestore, session: Db, principal: Me
) -> AgentVersionDto:
    """Copy version N, byte for byte (same spec, same checksum), as the next version. It is a new
    version that remembers where it came from; nothing is rewritten or deleted (S40-12)."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    source = (
        await session.execute(
            select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == version)
        )
    ).scalar_one_or_none()
    if source is None:
        raise not_found("Agent version", f"{slug}@{version}")
    db_row = await _append_version(
        session,
        principal,
        org,
        organisation,
        agent,
        subject,
        AgentSpec.model_validate(source.spec),
        message=body.message or f"Restore v{version}",
        restored_from=source,
        base_version=body.base_version,
    )
    return agent_version_dto(db_row, agent, builds=await builds_for(session, agent.org_id, [db_row.spec]))


@router.get(
    "/orgs/{org}/agents/{slug}/versions/{version}",
    response_model=AgentVersionDto,
    operation_id="getAgentVersion",
)
async def get_version(org: str, slug: Slug, version: int, session: Db, principal: Me) -> AgentVersionDto:
    _, agent, subject = await load_visible_agent(session, principal, org, slug)
    await require_read(session, principal, org, agent, subject, read="version", version=version)
    db_row = (
        await session.execute(
            select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == version)
        )
    ).scalar_one_or_none()
    if db_row is None:
        raise not_found("Agent version", f"{slug}@{version}")
    return agent_version_dto(
        db_row,
        agent,
        await agent_pins(session, principal, org, agent),
        await builds_for(session, agent.org_id, [db_row.spec]),
    )


@router.get(
    "/orgs/{org}/agents/{slug}/versions/{version}/source",
    response_model=AgentSourceFile,
    operation_id="getAgentSourceFile",
)
async def get_source_file(
    org: str,
    slug: Slug,
    version: int,
    session: Db,
    principal: Me,
    path: str = Query(
        min_length=1, max_length=1024, description="The file's path in the zip, `/`-separated."
    ),
) -> AgentSourceFile:
    """One file of the source zip a hosted version names, as text (S90-24): the Contents tab's explorer.

    For whoever may read the agent, as `getAgentVersion`: the digest is the version's own, never the
    caller's, so a member reads the code of an agent they can see and of no other. A version whose source is
    an image, or that is not hosted, has no file to read (404); so has a path that is not one of the zip's
    files. A binary file, or one over 1 MiB, comes back with `unreadable` and no text. Audited (`agent.read`,
    with the version and the path) when it is someone else's personal agent (ADR 0348 §13). The path is a
    query parameter, never a `{path:path}` segment: a route that catches every
    sub-path is what ADR 0105's gateway guard refuses."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    await require_read(
        session, principal, org, agent, subject, read="source_file", version=version, path=path
    )
    of_version = AgentVersion.agent_id == agent.id, AgentVersion.version == version
    stored = (await session.execute(select(AgentVersion.spec).where(*of_version))).scalar_one_or_none()
    if stored is None:
        raise not_found("Agent version", f"{slug}@{version}")
    runtime = stored.get("runtime") or {}
    source = (runtime.get("source") or {}) if runtime.get("kind") == "hosted" else {}
    if source.get("type") != "zip" or not isinstance(source.get("sha256"), str):
        raise not_found("Source of agent version", f"{slug}@{version}")
    try:
        file = await read_source_file(object_store(), organisation.id, source["sha256"], path)
    except FileNotInSource as exc:
        raise not_found("Source file", f"{slug}@{version}:{path}") from exc
    except SourceRefused as exc:
        raise not_found("Hosted source", source["sha256"]) from exc
    except ObjectStoreError as exc:
        raise upstream("object-store", str(exc)) from exc
    return AgentSourceFile(
        path=file.path, size_bytes=file.size_bytes, text=file.text, unreadable=file.unreadable
    )


@router.get(
    "/orgs/{org}/agents/{slug}/access",
    response_model=AgentAccess,
    operation_id="getAgentAccess",
)
async def get_access(
    org: str,
    slug: Slug,
    session: Db,
    principal: Me,
    project: Annotated[str, Query(min_length=1, max_length=200)],
    version: Annotated[int | None, Query(ge=1)] = None,
) -> AgentAccess:
    """What one version of the agent reaches in one project, each thing with its origin (ADR 0127).

    The version is the one given, else the one a run of the project takes (pin, channel, production).
    For whoever may read the agent AND the project; anyone else gets the 404 of the sibling routes."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    await require_read(session, principal, org, agent, subject, read="access", version=version)
    row = await project_in_org(session, organisation, project)
    if not principal.can(Permission.PROJECT_READ, org, row.slug):
        raise not_found("Project", f"{org}/{project}")
    number = version if version is not None else await version_of_project(session, agent, row)
    stored = (
        await session.execute(
            select(AgentVersion.spec).where(AgentVersion.agent_id == agent.id, AgentVersion.version == number)
        )
    ).scalar_one_or_none()
    if stored is None:
        raise not_found("Agent version", f"{slug}@{number}")
    return await access_of(session, agent, number, AgentSpec.model_validate(stored), row)


@router.get("/orgs/{org}/agents/{slug}/export", operation_id="exportAgent", response_model=None)
async def export_agent(
    org: str,
    slug: Slug,
    session: Db,
    principal: Me,
    project: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    version: Annotated[int | None, Query(ge=1)] = None,
    format: Annotated[Literal["json", "yaml", "markdown"], Query()] = "json",
) -> Response:
    """The agent's definition as the platform enforces it (ADR 0249): `json` and `yaml` are the document,
    `markdown` the sheet rendered from it. With `project`, computed by the function `/access` and a run's
    tool listing share; without, the version alone, every component that depends on a project unresolved.

    Rights as `/access`: whoever may read the agent, and the project when one is given; audited
    `agent.export` with the version, the project and the format."""
    organisation, agent, subject = await load_visible_agent(session, principal, org, slug)
    await require_read(session, principal, org, agent, subject, read="export", version=version)
    row = None
    if project is not None:
        row = await project_in_org(session, organisation, project)
        if not principal.can(Permission.PROJECT_READ, org, row.slug):
            raise not_found("Project", f"{org}/{project}")
    if version is not None:
        number = version
    elif row is not None:
        number = await version_of_project(session, agent, row)
    else:
        number = (
            await session.execute(
                select(func.max(AgentVersion.version)).where(AgentVersion.agent_id == agent.id)
            )
        ).scalar_one_or_none() or 0
    stored = (
        await session.execute(
            select(AgentVersion).where(AgentVersion.agent_id == agent.id, AgentVersion.version == number)
        )
    ).scalar_one_or_none()
    if stored is None:
        raise not_found("Agent version", f"{slug}@{number}")
    document = await export_of(session, agent, stored, row)
    await record(
        session,
        principal,
        "agent.export",
        org_id=organisation.id,
        target_type="agent",
        target_id=agent.id,
        version=stored.version,
        project=row.slug if row is not None else None,
        format=format,
    )
    filename = f"{agent.slug}-v{stored.version}"
    if format == "markdown":
        return Response(sheet(document), media_type="text/markdown; charset=utf-8",
                        headers={"Content-Disposition": f'inline; filename="{filename}.md"'})  # fmt: skip
    if format == "yaml":
        text = yaml.safe_dump(document, sort_keys=False, allow_unicode=True)
        return Response(text, media_type="application/yaml",
                        headers={"Content-Disposition": f'inline; filename="{filename}.yaml"'})  # fmt: skip
    return JSONResponse(document)
