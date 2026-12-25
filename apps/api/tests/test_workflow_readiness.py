"""The project's validation says what saving would refuse, and what a run would trip on (S100-06).

A person who writes a workflow without an administrator beside them has the validation for only guide: it
answered "valid" for a workflow the publication then refused, and for one whose first run could only fail."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient

ORG = "/api/v1/orgs/northwind"
HEAD = """
apiVersion: tranibor/v1
kind: Workflow
metadata: {name: publish-it, version: 1}
"""
WRITTEN = """
initial: ready
states:
  ready: {display: Ready, kind: wait}
  written: {display: Written, terminal: true}
actors:
  writer: {type: agent, role: deliver, agent: AGENT}
transitions:
  - id: t-write
    from: ready
    to: written
    by: writer
    outputs: [draft]
    gates: [outputs_present]
    on_fail: {to: ready, max_attempts: 1, escalate_to: ready}
"""
PUSHED = """
initial: ready
states:
  ready: {display: Ready, kind: wait}
  sent: {display: Sent, terminal: true}
actors:
  platform: {type: system}
transitions:
  - id: t-send
    from: ready
    to: sent
    by: platform
    action:
      kind: publish.post
      title: Post it
      effects:
        - effect: EFFECT
          with: {connector: CONNECTOR, operation: OPERATION, arguments: {}}
    on_fail: {to: ready, max_attempts: 1, escalate_to: ready}
"""


@pytest.fixture
def directory_secret(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("CONNECTOR_ENTRA_CLIENT_SECRET", "connector-secret")
    yield


def _pushed(
    connector: str = "entra-acme", operation: str = "create_user", effect: str = "connector.call"
) -> str:
    text = PUSHED.replace("CONNECTOR", connector).replace("OPERATION", operation)
    return HEAD + text.replace("EFFECT", effect)


async def _validated(client: AsyncClient, pid: str, yaml: str) -> dict[str, Any]:
    answer = await client.post(f"/api/v1/projects/{pid}/workflows/validate", json={"yaml": yaml})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


async def _saved(client: AsyncClient, pid: str, yaml: str) -> Any:
    return await client.put(f"/api/v1/projects/{pid}/workflows/publish-it", json={"yaml": yaml})


def _of(issues: list[dict[str, Any]], code: str) -> list[dict[str, Any]]:
    return [issue for issue in issues if issue["code"] == code]


async def test_an_agent_nobody_has_is_said_before_the_run(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    yaml = HEAD + WRITTEN.replace("AGENT", "ghost-writer")
    checked = await _validated(client, project["id"], yaml)
    assert checked["valid"], checked["errors"]
    (issue,) = _of(checked["warnings"], "actor.agent_unavailable")
    assert "ghost-writer" in issue["message"] and "does not exist" in issue["message"]
    assert issue["path"] == "actors.writer.agent" and issue["line"], "the editor points at the line"
    assert (await _saved(client, project["id"], yaml)).status_code == 200, "a warning, not a refusal"


async def test_what_saving_refuses_the_validation_refuses_too(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    pid = project["id"]
    for yaml, code in (
        (_pushed(effect="erase.everything"), "action.effect_unknown"),
        (HEAD + "budget: {ticket_usd: 100000}\n" + WRITTEN.replace(", agent: AGENT", ""), "workflow.refused"),
    ):
        checked = await _validated(client, pid, yaml)
        assert not checked["valid"] and _of(checked["errors"], code), checked["errors"]
        assert (await _saved(client, pid, yaml)).status_code == 422


async def test_each_reason_a_connector_cannot_be_called_is_said_with_who_changes_it(
    client: AsyncClient, project: dict[str, Any], directory_secret: None
) -> None:
    pid = project["id"]

    async def said(yaml: str) -> str:
        checked = await _validated(client, pid, yaml)
        assert checked["valid"], checked["errors"]
        return " ".join(i["message"] for i in _of(checked["warnings"], "action.connector_unavailable"))

    assert "no connector `entra-acme`" in await said(_pushed())
    body = {"name": "entra-acme", "type": "entra", "config": {"tenant_id": "acme", "client_id": "acme"},
            "secret_refs": {"client_secret": "env:CONNECTOR_ENTRA_CLIENT_SECRET"}}  # fmt: skip
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text
    assert await said(_pushed()) == "", "installed and allowed: nothing to say"
    assert "no operation `paint_it`" in await said(_pushed(operation="paint_it"))
    assert await said(_pushed(connector='"{{ fields.where }}"')) == "", "only a run knows this name"

    tightened = await client.put(
        f"/api/v1/projects/{pid}/operations/entra-acme/create_user", json={"policy": "forbidden"}
    )
    assert tightened.status_code == 200, tightened.text
    assert "policy" in await said(_pushed())


async def test_a_refused_action_says_why_the_operation_is_forbidden(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    call = {"connector": "nowhere", "operation": "post", "arguments": {}}
    proposed = await client.post(
        f"/api/v1/projects/{project['id']}/actions",
        json={"kind": "x", "title": "x", "effects": [{"effect": "connector.call", "with": call}]},
    )
    assert proposed.status_code == 422
    assert "nowhere/post: forbidden" in proposed.text and "no connector `nowhere`" in proposed.text
