"""A work item marked as not to be explained in public (TRANIBOR-21, ADR 0402).

Settable at birth and by whoever may edit the work item, a strict boolean, audited with who; only a person's
own session takes the mark off, and a run never does."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.mcp_admin_kit import audit_rows

VIEWER = "lea@northwind.dev"


async def _item(client: AsyncClient, project: dict[str, Any], **body: Any) -> dict[str, Any]:
    tracker = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    created = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Fix", "start": False, **body}
    )
    assert created.status_code == 201, created.text
    return dict(created.json())


async def _rows(item: dict[str, Any]) -> list[Any]:
    return [row for row in await audit_rows("workitem.withhold_in_public") if row.target_id == item["id"]]


async def test_a_work_item_is_not_marked_by_default(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _item(client, project)
    assert item["withhold_in_public"] is False
    assert await _rows(item) == []


async def test_the_mark_is_set_at_birth_and_audited_with_who(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project, withhold_in_public=True)
    assert item["withhold_in_public"] is True
    assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["withhold_in_public"] is True
    rows = await _rows(item)
    assert [(r.payload["before"], r.payload["after"]) for r in rows] == [(False, True)]
    assert rows[0].actor_id and rows[0].actor_kind == "user"


async def test_a_patch_sets_it_and_audits_who(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _item(client, project)
    changed = await client.patch(f"/api/v1/work-items/{item['id']}", json={"withhold_in_public": True})
    assert changed.status_code == 200, changed.text
    assert changed.json()["withhold_in_public"] is True
    again = await client.patch(f"/api/v1/work-items/{item['id']}", json={"withhold_in_public": True})
    assert again.status_code == 200, again.text
    assert len(await _rows(item)) == 1, "the same value writes nothing"


@pytest.mark.parametrize("value", ["true", 1, "yes", None])
async def test_a_value_that_is_not_a_boolean_is_refused(
    client: AsyncClient, project: dict[str, Any], value: Any
) -> None:
    item = await _item(client, project)
    refused = await client.patch(f"/api/v1/work-items/{item['id']}", json={"withhold_in_public": value})
    assert refused.status_code == 422, refused.text
    assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["withhold_in_public"] is False
    born = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "x", "withhold_in_public": value}
    )
    assert born.status_code == 422, born.text


async def test_a_person_takes_the_mark_off_and_it_is_audited(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project, withhold_in_public=True)
    off = await client.patch(f"/api/v1/work-items/{item['id']}", json={"withhold_in_public": False})
    assert off.status_code == 200, off.text
    assert off.json()["withhold_in_public"] is False
    assert [(r.payload["before"], r.payload["after"]) for r in await _rows(item)] == [
        (False, True),
        (True, False),
    ]


async def test_a_token_may_set_the_mark_but_not_take_it_off(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    item = await _item(client, project)
    token = await client.post("/api/v1/me/tokens", json={"name": "bot"})
    assert token.status_code == 201, token.text
    person = dict(client.headers)
    client.cookies.clear()
    client.headers["authorization"] = f"Bearer {token.json()['token']}"
    on = await client.patch(f"/api/v1/work-items/{item['id']}", json={"withhold_in_public": True})
    assert on.status_code == 200, on.text
    off = await client.patch(f"/api/v1/work-items/{item['id']}", json={"withhold_in_public": False})
    assert off.status_code == 403, off.text
    client.headers.clear()
    client.headers.update(person)
    await as_user(client, ADMIN)
    assert (await client.get(f"/api/v1/work-items/{item['id']}")).json()["withhold_in_public"] is True


async def test_a_viewer_may_not_set_the_mark(client: AsyncClient, project: dict[str, Any]) -> None:
    item = await _item(client, project)
    await add_member(client, VIEWER, "viewer")
    await as_user(client, VIEWER)
    refused = await client.patch(f"/api/v1/work-items/{item['id']}", json={"withhold_in_public": True})
    assert refused.status_code == 403, refused.text
