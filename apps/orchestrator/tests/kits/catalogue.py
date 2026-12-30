# SPDX-License-Identifier: Apache-2.0
"""A model of the organisation's catalogue, open to everyone or to some projects (ADR 0384), and its
data policy."""

from __future__ import annotations

from ..conftest import Fixture

MODEL = "platform/standard"


async def catalogue_model(setup: Fixture, *granted: str, enabled: bool = False) -> None:
    """`platform/standard`, not enabled unless told, granted to the projects named (`here`, `elsewhere`).
    The project names it in a profile of its own, which a grant serves (a tier never does)."""
    from tranibor_api.db.models import ModelCatalogueRow, Project
    from tranibor_api.db.models.gateway import ModelCatalogueGrantRow
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        other = Project(org_id=project.org_id, slug="other-api", name="Other", config={})
        session.add(other)
        row = ModelCatalogueRow(
            org_id=project.org_id,
            model_name=MODEL,
            display_name=MODEL,
            source="gateway",
            enabled=enabled,
            allowed_roles=[],
            usages=["agent"],
            notes="",
            gateway_facts={"input_cost_per_1k": 0.001, "output_cost_per_1k": 0.002},
        )
        session.add(row)
        await session.flush()
        ids = {"here": project.id, "elsewhere": other.id}
        for where in granted:
            session.add(
                ModelCatalogueGrantRow(
                    org_id=project.org_id,
                    entry_id=row.id,
                    project_id=ids[where],
                    granted_by="ada",
                    granted_at=utcnow(),
                )
            )
        profiles = {"profiles": {"standard": {"litellm_model": MODEL}}}
        project.config = {**project.config, "models": profiles}


async def data_policy(setup: Fixture, mode: str) -> None:
    """The default rules of the data policy (ADR 0351), in the given mode."""
    from tranibor_api.db.models import Organization, Project
    from tranibor_api.db.session import session_scope
    from tranibor_core.data_classes import DEFAULT_RULES

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, setup.project_id)
        assert project is not None
        organisation = await session.get(Organization, project.org_id)
        assert organisation is not None
        organisation.settings = {
            **(organisation.settings or {}),
            "data_policy": {
                "mode": mode,
                "default_class": "internal",
                "rules": {k: [dict(a) for a in v] for k, v in DEFAULT_RULES.items()},
            },
        }
