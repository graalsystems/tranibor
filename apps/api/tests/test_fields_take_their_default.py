"""A work item is born with the defaults its workflow's inputs declare (S100-06)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_api.services.routing import with_defaults

from .agent_scopes_kit import ADMIN
from .kits.mcp_admin_kit import mint_token, rpc

YAML = """
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: publish-it
  version: 1
  inputs:
    type: object
    required: [topic, tone]
    properties:
      topic: {type: string}
      tone: {type: string, default: plain}
      channels: {type: array, items: {type: string}, default: [blog]}
initial: ready
states:
  ready: {display: Ready, kind: wait}
  done: {display: Done, terminal: true}
actors:
  editor: {type: human, group: editors}
transitions:
  - {id: t-done, from: ready, to: done, by: editor}
"""


async def _born(client: AsyncClient, pid: str, fields: dict[str, Any]) -> Any:
    return await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "A post", "workflow": "publish-it", "fields": fields},
    )


async def test_a_field_left_out_takes_its_default_and_a_given_one_is_kept(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = project["id"]
    published = await client.put(f"/api/v1/projects/{pid}/workflows/publish-it", json={"yaml": YAML})
    assert published.status_code == 200, published.text

    born = await _born(client, pid, {"topic": "gates"})
    assert born.status_code == 201, born.text  # `tone` is required: its default answers for it
    assert born.json()["fields"] == {"topic": "gates", "tone": "plain", "channels": ["blog"]}
    given = await _born(client, pid, {"topic": "gates", "tone": "dry", "channels": []})
    assert given.json()["fields"] == {"topic": "gates", "tone": "dry", "channels": []}
    refused = await _born(client, pid, {})
    assert refused.status_code == 422, "a required field without a default is still asked for"

    removed = await client.patch(
        f"/api/v1/work-items/{born.json()['id']}", json={"fields": {"channels": None}}
    )
    assert removed.status_code == 200 and "channels" not in removed.json()["fields"], "an edit adds nothing"


async def test_a_refused_creation_names_the_field(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    published = await client.put(
        f"/api/v1/projects/{project['id']}/workflows/publish-it", json={"yaml": YAML}
    )
    assert published.status_code == 200, published.text
    token = await mint_token(app, ADMIN, "mcp:write")
    arguments = {"project": "northwind:billing-api", "title": "A post", "workflow": "publish-it"}
    called = await rpc(
        app,
        token,
        "tools/call",
        {"name": "create_work_item", "arguments": {**arguments, "fields": {"topic": 3}}},
    )
    assert called["result"]["isError"] and "fields.topic" in called["result"]["content"][0]["text"]


@pytest.mark.parametrize("schema", [None, {}, {"properties": []}, {"properties": {"a": True}}])
def test_a_schema_without_defaults_changes_nothing(schema: Any) -> None:
    assert with_defaults(schema, {"b": 1}) == {"b": 1}


def test_a_default_is_copied_and_never_written_over_the_platforms_fields() -> None:
    schema = {"properties": {"tags": {"default": []}, "tracker": {"default": {"reporter": "forged"}}}}
    fields = with_defaults(schema, {})
    fields["tags"].append("x")
    assert with_defaults(schema, {}) == {"tags": []}
