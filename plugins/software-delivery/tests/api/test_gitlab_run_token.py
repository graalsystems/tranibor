# SPDX-License-Identifier: Apache-2.0
"""A GitLab run's git token, minted by the plugin's GitLab `scm` adapter (finding (GitLab run token), #1289).

It was `apps/api/tests/test_run_git_token.py`'s: the API's `POST /internal/runs/{id}/git-token` asks the
project's GitLab connector to mint the token, and the GitLab `scm` type is the `software-delivery` plugin's
(ADR 0181, round D). Without the plugin's extension the run gets no token, which the core's suite proves.
"""

from __future__ import annotations

import itertools
from typing import Any

from httpx import AsyncClient

_KEYS = itertools.count(1)


async def _run_with_repository(project: dict[str, Any], url: str) -> str:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        item = WorkItem(
            project_id=project["id"], tracker_key=f"ACME-{next(_KEYS)}", title="A fix", state="planned"
        )
        session.add(item)
        await session.flush()
        run = Run(
            work_item_id=item.id,
            project_id=project["id"],
            stage_role="implement",
            attempt=1,
            status="running",
            stage_input={
                "delivery": {"repo": {"url": url, "base_branch": "main", "work_branch": "tranibor/acme-1"}}
            },
        )
        session.add(run)
        await session.flush()
        return str(run.id)


def run_token_for(run_id: str) -> dict[str, str]:
    from tranibor_api.config import get_settings
    from tranibor_api.security import mint_run_token

    token = mint_run_token(
        run_id, project_slug="billing-api", work_item_key="ACME-1", ttl_minutes=5, settings=get_settings()
    )
    return {"Authorization": f"Bearer {token}"}


async def _gitlab_connector(project: dict[str, Any], config: dict[str, Any]) -> None:
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(Connector(project_id=project["id"], kind="scm", type="gitlab", config=config))


async def test_a_gitlab_run_receives_a_token_of_its_project_journaled_without_it(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """finding (GitLab run token): a run on the project of the project's GitLab connector gets a project
    access token minted for it (the fake SCM's under `TRANIBOR_FAKES`), and its journal says which connector
    minted it so that the run's end revokes it, never the token. Another project or another host gets none."""
    from sqlalchemy import select
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope

    await _gitlab_connector(project, {"project": "acme/app", "base_url": "https://gitlab.example.com/tools"})
    run_id = await _run_with_repository(project, "https://gitlab.example.com/tools/acme/app.git")
    response = await client.post(f"/api/v1/internal/runs/{run_id}/git-token", headers=run_token_for(run_id))
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["token"], body["repository"]) == ("fake-token-acme-app-3600", "acme/app")
    async with session_scope(orgs="*") as session:
        lines = (await session.execute(select(RunEvent).where(RunEvent.run_id == run_id))).scalars().all()
    assert [(line.type, line.payload["repository"], line.seq < 0) for line in lines] == [
        ("credential.git_token_minted", "acme/app", True)
    ]
    assert "fake-token" not in str(lines[0].payload)

    for elsewhere in ("https://gitlab.example.com/tools/acme/other.git", "https://gitlab.com/acme/app.git"):
        other = await _run_with_repository(project, elsewhere)
        body = (
            await client.post(f"/api/v1/internal/runs/{other}/git-token", headers=run_token_for(other))
        ).json()
        assert (body["token"], body["repository"]) == (None, None), elsewhere
