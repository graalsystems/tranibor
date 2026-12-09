"""A project holds several repositories, and a delivery from any of them reaches it (ADR 0124, S58)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.routers.webhooks import repository_path

from .github_app_kit import add_organisation, claim_for

ISSUE = {"number": 7, "title": "Fix it", "labels": [{"name": "agent-ready"}]}

PLATFORM = {
    "repo": {"name": "platform", "url": "https://github.com/acme/platform"},
    "repositories": [
        {"name": "agents", "url": "git@github.com:Acme/platform-agents.git"},
        {"name": "ee", "url": "https://github.com/acme/platform-ee.git"},
    ],
}


async def _project(client: AsyncClient, slug: str, delivery: dict[str, Any]) -> dict[str, Any]:
    config = {"slug": slug, "org": "northwind", "delivery": delivery}
    created = await client.post(
        "/api/v1/orgs/northwind/projects", json={"slug": slug, "name": slug, "config": config}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _opened(client: AsyncClient, full_name: str, delivery: str) -> None:
    body = {
        "action": "opened",
        "repository": {"full_name": full_name},
        "issue": ISSUE,
        "sender": {"login": "m"},
    }
    sent = await client.post(
        "/api/v1/webhooks/github",
        content=json.dumps(body).encode(),
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery,
            "content-type": "application/json",
        },
    )
    assert sent.status_code == 202, sent.text


async def _items(client: AsyncClient, project: dict[str, Any]) -> list[dict[str, Any]]:
    page = await client.get(f"/api/v1/projects/{project['id']}/work-items")
    assert page.status_code == 200, page.text
    body = page.json()
    return list(body["items"] if isinstance(body, dict) else body)


@pytest.mark.parametrize(
    "address",
    [
        "https://github.com/Acme/Api.git",
        "git@github.com:acme/api.git",
        "ssh://git@github.com/acme/api",
        "https://github.com/acme/api/",
        "acme/api",
    ],
)
def test_every_way_to_write_a_repository_has_one_path(address: str) -> None:
    assert repository_path(address) == "acme/api"


async def test_a_secondary_repository_event_reaches_its_project(client: AsyncClient, admin: str) -> None:
    project = await _project(client, "platform", PLATFORM)
    # The API accepts `delivery.repositories` at creation and keeps them.
    assert [r["name"] for r in project["config"]["delivery"]["repositories"]] == ["agents", "ee"]

    await _opened(client, "acme/platform-agents", "d-agents")
    await _opened(client, "acme/platform-ee", "d-ee")
    await _opened(client, "acme/platform", "d-primary")

    by_key = {i["tracker_key"]: i for i in await _items(client, project)}
    assert set(by_key) == {
        "acme/platform-agents#7",
        "acme/platform-ee#7",
        "acme/platform#7",
    }
    # ADR 0275 §11: an issue of a secondary repository no longer narrows its work item to it — a ticket is
    # a need, its scope the project's default (`all`), whichever repository its issue was filed in.
    for key in by_key:
        assert "repository" not in by_key[key]["fields"], key
        assert by_key[key]["workspaces"] == ["platform", "agents", "ee"], key
        assert by_key[key]["workspace"] == "platform", key


async def test_the_repository_is_matched_whatever_its_case_or_form(client: AsyncClient, admin: str) -> None:
    project = await _project(client, "platform", PLATFORM)

    await _opened(client, "Acme/Platform-Agents", "d-case")

    items = await _items(client, project)
    assert len(items) == 1, "the event reached the project that declares the repository"
    assert "repository" not in items[0]["fields"], "and does not narrow its scope (ADR 0275 §11)"


async def test_a_repository_two_projects_hold_is_not_routed(client: AsyncClient, admin: str) -> None:
    shared = {"name": "shared", "url": "https://github.com/acme/shared"}
    one = await _project(
        client, "one", {"repo": {"url": "https://github.com/acme/one"}, "repositories": [shared]}
    )
    two = await _project(
        client,
        "two",
        {
            "repo": {"url": "https://github.com/acme/two"},
            "repositories": [{**shared, "url": "https://github.com/acme/shared.git"}],
        },
    )

    await _opened(client, "acme/shared", "d-shared")

    assert await _items(client, one) == []
    assert await _items(client, two) == []


async def test_an_existing_slug_match_still_routes(client: AsyncClient, admin: str) -> None:
    project = await _project(
        client, "billing-api", {"repo": {"url": "https://github.com/northwind/billing-api"}}
    )

    await _opened(client, "northwind/billing-api", "d-slug")

    assert [i["tracker_key"] for i in await _items(client, project)] == ["northwind/billing-api#7"]


async def test_another_organisations_installation_keeps_the_repository_from_a_declaring_project(
    client: AsyncClient, admin: str
) -> None:
    """A declared URL is the project's own claim: when another organisation claimed the GitHub App
    installation on the owner, the repository's events do not reach this one (ADR 0073)."""
    project = await _project(
        client,
        "squatter",
        {
            "repo": {"url": "https://github.com/northwind/squatter"},
            "repositories": [{"name": "theirs", "url": "https://github.com/acme/theirs"}],
        },
    )
    await claim_for(41, "Acme", await add_organisation("acme-org"))

    await _opened(client, "acme/theirs", "d-squat")

    assert await _items(client, project) == []


async def test_its_own_organisations_installation_still_routes(client: AsyncClient, admin: str) -> None:
    project = await _project(client, "platform", PLATFORM)
    await claim_for(42, "Acme", await _org_id("northwind"))

    await _opened(client, "acme/platform-agents", "d-own")

    assert [i["tracker_key"] for i in await _items(client, project)] == ["acme/platform-agents#7"]


async def test_another_organisations_installation_keeps_a_namesake_project_from_the_events(
    client: AsyncClient, admin: str
) -> None:
    """#2764: a project whose slug is the repository's name does not receive `<owner>/<name>` when another
    organisation claimed the owner's installation: a slug is unique per organisation, not per instance."""
    project = await _project(
        client, "billing-api", {"repo": {"url": "https://github.com/northwind/billing-api"}}
    )
    await claim_for(43, "Acme", await add_organisation("acme-org"))

    await _opened(client, "acme/billing-api", "d-namesake")

    assert await _items(client, project) == []


async def test_its_own_organisations_installation_still_routes_by_slug(
    client: AsyncClient, admin: str
) -> None:
    project = await _project(client, "billing-api", {"repo": {"url": "https://github.com/acme/billing-api"}})
    await claim_for(44, "Acme", await _org_id("northwind"))

    await _opened(client, "acme/billing-api", "d-own-slug")

    assert [i["tracker_key"] for i in await _items(client, project)] == ["acme/billing-api#7"]


async def _org_id(slug: str) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(select(Organization.id).where(Organization.slug == slug))
        return str(found.scalar_one())
