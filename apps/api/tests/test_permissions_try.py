"""Try a call against the rules, and the guardrails a version runs under (S91-25, ADR 0257 §9)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_core.permissions import Call, decide

POLICY = """apiVersion: tranibor/v1
kind: Policy
metadata: { name: rules, version: 1 }
scope:
  deny_paths: ["secrets/**"]
permissions:
  deny: ["mcp:github/delete_*", "egress(*.evil.example)", "shell(terraform apply*)"]
  ask: ["connector:argocd.sync(application=*-prod)", "mcp:github/create_*"]
  allow: ["mcp:github/get_*"]
  default: ask
"""

#: What a person might try, as the route takes it.
TABLE: list[dict[str, Any]] = [
    {"kind": "mcp", "target": "github", "name": "delete_repo"},
    {"kind": "mcp", "target": "github", "name": "get_repo"},
    {"kind": "mcp", "target": "github", "name": "create_issue"},
    {"kind": "mcp", "target": "gitlab", "name": "get_repo"},
    {"kind": "connector", "target": "argocd", "name": "sync", "arguments": {"application": "billing-prod"}},
    {"kind": "connector", "target": "argocd", "name": "sync", "arguments": {"application": "billing-dev"}},
    {"kind": "egress", "target": "cdn.evil.example"},
    {"kind": "shell", "target": "terraform apply -auto-approve"},
    {"kind": "write", "target": "secrets/key.pem"},
    {"kind": "read", "target": "src/a.py"},
]


async def _saved(client: AsyncClient, project: dict[str, Any]) -> None:
    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": POLICY})
    assert saved.status_code == 200, saved.text


async def test_the_answer_is_the_decision_function_of_a_run_on_a_table_of_calls(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.permission_rules import levels_for

    await _saved(client, project)
    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        levels = await levels_for(session, row, None)
    for call in TABLE:
        answered = await client.post(
            "/api/v1/orgs/northwind/permissions/try", json={"project": "billing-api", "call": call}
        )
        assert answered.status_code == 200, answered.text
        expected = decide(
            Call(call["kind"], call["target"], call.get("name", ""), call.get("arguments")), levels
        )
        body = answered.json()
        assert (body["effect"], body["rule"], body["level"], body["source"]) == (
            expected.effect,
            expected.rule,
            expected.level,
            expected.source,
        ), call
        assert [(v["level"], v["effect"], v["rule"]) for v in body["trail"]] == list(expected.trail), call


async def test_each_answer_names_the_rule_and_the_level(client: AsyncClient, project: dict[str, Any]) -> None:
    await _saved(client, project)

    async def tried(call: dict[str, Any]) -> dict[str, Any]:
        response = await client.post(
            "/api/v1/orgs/northwind/permissions/try", json={"project": "billing-api", "call": call}
        )
        assert response.status_code == 200, response.text
        return response.json()

    deny = await tried(TABLE[0])
    assert (deny["effect"], deny["rule"], deny["level"]) == ("deny", "mcp:github/delete_*", "project")
    assert "mcp:github/delete_*" in deny["sentence"]
    ask = await tried(TABLE[4])
    assert ask["effect"] == "ask" and ask["rule"] == "connector:argocd.sync(application=*-prod)"
    legacy = await tried(TABLE[8])
    assert (legacy["effect"], legacy["source"]) == ("deny", "legacy")
    default = await tried(TABLE[3])
    assert default["effect"] == "ask" and default["rule"] is None


async def test_the_ceiling_decides_first_and_the_trail_shows_every_level(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _saved(client, project)
    ceiling = {"permissions": {"deny": ["mcp:github/get_secret"]}}
    assert (
        await client.put("/api/v1/orgs/northwind/policy-ceiling", json={"ceiling": ceiling})
    ).status_code == 200
    answer = (
        await client.post(
            "/api/v1/orgs/northwind/permissions/try",
            json={
                "project": "billing-api",
                "call": {"kind": "mcp", "target": "github", "name": "get_secret"},
            },
        )
    ).json()
    assert (answer["effect"], answer["level"]) == ("deny", "ceiling")
    assert answer["trail"][0] == {"level": "ceiling", "effect": "deny", "rule": "mcp:github/get_secret"}
    assert [v["level"] for v in answer["trail"]][:2] == ["ceiling", "project"]


async def test_trying_a_call_writes_nothing(client: AsyncClient, project: dict[str, Any]) -> None:
    from sqlalchemy import func, select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _saved(client, project)
    async with session_scope() as session:
        before = (await session.execute(select(func.count()).select_from(AuditLog))).scalar_one()
    await client.post(
        "/api/v1/orgs/northwind/permissions/try", json={"project": "billing-api", "call": TABLE[0]}
    )
    async with session_scope() as session:
        assert (await session.execute(select(func.count()).select_from(AuditLog))).scalar_one() == before


async def test_an_unknown_project_is_a_404_and_a_bad_kind_a_422(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    missing = await client.post(
        "/api/v1/orgs/northwind/permissions/try",
        json={"project": "nope", "call": {"kind": "mcp", "target": "a", "name": "b"}},
    )
    assert missing.status_code == 404
    bad = await client.post(
        "/api/v1/orgs/northwind/permissions/try",
        json={"project": "billing-api", "call": {"kind": "teleport"}},
    )
    assert bad.status_code == 422


@pytest.mark.parametrize("kind", ["mcp", "connector", "shell", "read", "write", "egress", "model"])
async def test_every_form_is_accepted(client: AsyncClient, project: dict[str, Any], kind: str) -> None:
    response = await client.post(
        "/api/v1/orgs/northwind/permissions/try",
        json={"project": "billing-api", "call": {"kind": kind, "target": "x", "name": "y"}},
    )
    assert response.status_code == 200, response.text
