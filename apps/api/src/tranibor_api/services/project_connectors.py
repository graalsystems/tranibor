# SPDX-License-Identifier: Apache-2.0
"""The connectors a new project gets without being asked (ADR 0298 §7).

A type says in its spec that a project is born with it (`ConnectorTypeSpec.from_the_start`): it needs no
secret, and nothing has to be typed but the repository, which the project declares. It is created when the
deployment has a GitHub App and the organisation claimed its installation on the repository's owner; otherwise
the project is created without it, and its settings say how to connect it."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters.project_repository import needs_a_repository, with_project_repository
from tranibor_adapters.registry import offered_connector_types

from ..audit import record
from ..config import get_settings
from ..db.models import Connector, Project
from ..deps import ProjectContext
from ..rbac import Principal
from .connector_health import check_connector
from .github_app import github_app, installation_for_owner, owner_of, repo_of


async def connect_repositories(
    session: AsyncSession, project: Project, org: str, principal: Principal
) -> list[Connector]:
    """Creates, and tests, each connector the project can have from the start. Never refuses the project:
    a connector that fails its test is kept and says why, as after a save."""
    app = await github_app(session)
    if app is None:
        return []
    present = set(
        (await session.execute(select(Connector.kind).where(Connector.project_id == project.id))).scalars()
    )
    created: list[Connector] = []
    for kind, type_name, spec in offered_connector_types(get_settings().env):
        if not spec.from_the_start or kind in present:
            continue
        used = with_project_repository(kind, type_name, {}, project.config)
        owner = owner_of(repo_of(kind, type_name, used))
        if needs_a_repository(kind, type_name, used) or owner is None:
            continue
        if await installation_for_owner(session, project.org_id, owner, app) is None:
            continue
        row = Connector(project_id=project.id, kind=kind, type=type_name, config={}, status="unknown")
        session.add(row)
        await session.flush()
        present.add(kind)
        await check_connector(
            session, ProjectContext(project=project, org_slug=org, principal=principal), row
        )
        await record(
            session,
            principal,
            "connector.upsert",
            org_id=project.org_id,
            target_type="connector",
            target_id=row.id,
            kind=kind,
            type=type_name,
        )
        created.append(row)
    return created
