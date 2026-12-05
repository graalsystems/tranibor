"""A project holds several repositories, and a delivery from any of them reaches it (ADR 0124, S58)."""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.routers.webhooks import repository_path

ISSUE = {"number": 7, "title": "Fix it", "labels": [{"name": "agent-ready"}]}

TRANIBOR = {
    "repo": {"name": "tranibor", "url": "https://github.com/graalsystems/tranibor"},
    "repositories": [
        {"name": "agents", "url": "git@github.com:GraalSystems/tranibor-agents.git"},
        {"name": "ee", "url": "https://github.com/graalsystems/tranibor-ee.git"},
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
    project = await _project(client, "tranibor", TRANIBOR)
    # The API accepts `delivery.repositories` at creation and keeps them.
    assert [r["name"] for r in project["config"]["delivery"]["repositories"]] == ["agents", "ee"]

    await _opened(client, "graalsystems/tranibor-agents", "d-agents")
    await _opened(client, "graalsystems/tranibor-ee", "d-ee")
    await _opened(client, "graalsystems/tranibor", "d-primary")

    by_key = {i["tracker_key"]: i for i in await _items(client, project)}
    assert set(by_key) == {
        "graalsystems/tranibor-agents#7",
        "graalsystems/tranibor-ee#7",
        "graalsystems/tranibor#7",
    }
    assert by_key["graalsystems/tranibor-agents#7"]["fields"]["repository"] == "agents"
    assert by_key["graalsystems/tranibor-ee#7"]["fields"]["repository"] == "ee"
    # The primary is the default: nothing is written.
    assert "repository" not in by_key["graalsystems/tranibor#7"]["fields"]


async def test_the_repository_is_matched_whatever_its_case_or_form(client: AsyncClient, admin: str) -> None:
    project = await _project(client, "tranibor", TRANIBOR)

    await _opened(client, "GraalSystems/Tranibor-Agents", "d-case")

    assert [i["fields"].get("repository") for i in await _items(client, project)] == ["agents"]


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
