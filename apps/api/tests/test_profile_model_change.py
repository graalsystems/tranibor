"""When the model behind a profile changes, the responsible person of each published agent using it is
told, and a live evaluation that ran on the former model says so. Nothing is retested."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core.models import PLATFORM_PROFILES

from .agent_scopes_kit import ADMIN, ORG, add_member, as_user
from .kits.agent_evaluations import evaluate, items_of, live, write_runs

pytestmark = pytest.mark.usefixtures("admin")

ADMIN2 = "admin2@northwind.dev"
STRONG = PLATFORM_PROFILES["strong"].litellm_model
OTHER = "anthropic/claude-other"


async def _agent(client: AsyncClient, slug: str, model: str | None) -> None:
    spec: dict[str, Any] = {"instructions": "Review the change.", "evals": [live("a case", ["ok"])]}
    if model is not None:
        spec["model"] = model
    created = await client.post(f"{ORG}/agents", json={"slug": slug, "display_name": slug, "spec": spec})
    assert created.status_code == 201, created.text


async def _told(client: AsyncClient) -> list[tuple[str, str | None]]:
    await as_user(client, ADMIN)
    listed = await client.get(f"{ORG}/agent-notifications")
    assert listed.status_code == 200, listed.text
    return sorted((i["agent"], i["detail"]) for i in listed.json()["items"] if i["kind"] == "model_changed")


async def _map(client: AsyncClient, project: dict[str, Any], profiles: dict[str, str]) -> None:
    await as_user(client, ADMIN2)
    saved = await client.put(
        f"/api/v1/projects/{project['id']}/models",
        json={
            "profiles": {name: {"litellm_model": model} for name, model in profiles.items()},
            "allow_unvalidated": True,
        },
    )
    assert saved.status_code == 200, saved.text


async def _ran(client: AsyncClient, project: dict[str, Any], slug: str, model: str) -> None:
    """One finished live evaluation of the agent, whose run called `model`."""
    from sqlalchemy import update
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    await as_user(client, ADMIN)
    started = await evaluate(client, project["slug"]) if slug == "reviewer" else None
    assert started is not None and started.status_code == 201, started
    items = items_of(started.json())
    await write_runs(items, [("succeeded", "done", "ok")])
    async with session_scope(orgs="*") as session:
        await session.execute(
            update(Run).where(Run.work_item_id.in_(items)).values(agent_slug=slug, model=model)
        )


async def _latest(client: AsyncClient) -> dict[str, Any]:
    await as_user(client, ADMIN)
    listed = await client.get(f"{ORG}/agents/reviewer/versions/1/evaluations")
    assert listed.status_code == 200, listed.text
    return dict(listed.json()["items"][0])


async def test_a_project_that_maps_a_profile_elsewhere_tells_who_answers_for_its_agents(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN)
    await _agent(client, "reviewer", "profile:strong")
    await _agent(client, "elsewhere", "profile:strong")  # published, but this project never used it
    await _ran(client, project, "reviewer", STRONG)
    assert (await _latest(client))["model_changed"] is False

    await _map(client, project, {"standard": OTHER})  # not the agent's profile
    assert await _told(client) == []
    assert (await _latest(client))["model_changed"] is False

    await _map(client, project, {"standard": OTHER, "strong": OTHER})
    assert await _told(client) == [("reviewer", f"strong in {project['slug']}")]
    latest = await _latest(client)
    assert latest["model_changed"] is True
    assert (latest["status"], latest["score"]) == ("passed", 1.0)

    await _map(client, project, {"standard": OTHER, "strong": OTHER})  # saved again, nothing moved
    assert len(await _told(client)) == 1


async def test_a_new_organisation_tier_tells_who_answers_for_the_agents_on_that_profile(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await add_member(client, ADMIN2, "org_admin")
    await as_user(client, ADMIN)
    await _agent(client, "by-size", None)
    await _agent(client, "named", "anthropic/claude-named")

    await as_user(client, ADMIN2)
    saved = await client.put(f"{ORG}/models/settings", json={"mode": "open", "tiers": {"strong": OTHER}})
    assert saved.status_code == 200, saved.text

    assert await _told(client) == [("by-size", "strong")]
