"""The plan of `gitops.sync` offers no provider reserved to another project, and takes `serves_as` (ADR 0393).
The core's half of a reserved connector is `apps/api/tests/test_exclusive_connectors.py`."""

from __future__ import annotations

from typing import Any

import pytest


async def test_a_gitops_provider_is_named_as_the_project_names_it(project: dict[str, Any]) -> None:
    from tranibor_api.db.models import OrgConnector, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, EffectRefused
    from tranibor_software_delivery.gitops_sync import PROFILE, _provider_connector

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        for name, reserved_to in (("argo-dupont", row.id), ("argo-globex", "another-project")):
            session.add(
                OrgConnector(
                    org_id=row.org_id, name=name, kind="mcp", type="mcp", config={},
                    plugin_server={"implements": [PROFILE]}, availability="selected_projects",
                    exclusive_project_id=reserved_to, serves_as="argocd",
                )
            )  # fmt: skip
        await session.flush()
        ctx = EffectContext(session, None, row)  # type: ignore[arg-type]
        assert await _provider_connector(ctx, "argocd") == "argocd"
        with pytest.raises(EffectRefused) as refused:
            await _provider_connector(ctx, "nothing")
    assert "globex" not in str(refused.value), refused.value
