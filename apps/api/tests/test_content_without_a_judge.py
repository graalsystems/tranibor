"""Moderation and denied topics are refused when written where no judge is configured (S91-40, ADR 0257)."""

from __future__ import annotations

import dataclasses
from typing import Any

import pytest
from httpx import AsyncClient

TOPICS = {"mode": "block", "topics": ["Our pricing"]}
IN_YAML = "content:\n  denied_topics: { mode: block, topics: [Our pricing] }\n"
AGENTS = "/api/v1/orgs/northwind/agents"


@pytest.fixture(autouse=True)
def _no_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("TRANIBOR_CONTENT_JUDGE", "TRANIBOR_CONTENT_JUDGE_URL"):
        monkeypatch.delenv(name, raising=False)


def _with_a_judge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRANIBOR_CONTENT_JUDGE", "http")
    monkeypatch.setenv("TRANIBOR_CONTENT_JUDGE_URL", "http://judge.internal")


POLICY = """apiVersion: tranibor/v1
kind: Policy
metadata: { name: tight, version: 1 }
"""


async def _ceiling(client: AsyncClient, ceiling: dict[str, Any]) -> Any:
    return await client.put("/api/v1/orgs/northwind/policy-ceiling", json={"ceiling": ceiling})


async def _new_project(session: Any, slug: str) -> Any:
    from tranibor_api.db.models import Organization, Project

    org = Organization(slug=slug, name=slug)
    session.add(org)
    await session.flush()
    project = Project(
        org_id=org.id, slug=slug, name=slug, status="active", config={"slug": slug, "org": slug}
    )
    session.add(project)
    await session.flush()
    return project


def _agent(content: dict[str, Any] | None) -> dict[str, Any]:
    spec: dict[str, Any] = {"runtime": {"kind": "prompt"}, "instructions": "Read."}
    return spec | ({"content": content} if content else {})


def _born(content: dict[str, Any] | None) -> dict[str, Any]:
    return {"slug": "reader", "display_name": "Reader", "spec": _agent(content)}


def _refused(response: Any, *loc: str) -> None:
    assert response.status_code == 422, response.text
    (error,) = response.json()["errors"]
    assert (error["code"], error["loc"]) == ("content.no_judge", [*loc, "content", "denied_topics"])
    assert "TRANIBOR_CONTENT_JUDGE" in response.json()["detail"]


async def test_a_project_policy_is_refused_then_taken_with_a_judge(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"/api/v1/projects/{project['id']}/policy"
    _refused(await client.put(url, json={"yaml": POLICY + IN_YAML}), "policy")
    masked = POLICY + "content:\n  pii: { mode: mask, types: [email] }\n"
    assert (await client.put(url, json={"yaml": masked})).status_code == 200, "a check with no judge to ask"
    _with_a_judge(monkeypatch)
    assert (await client.put(url, json={"yaml": POLICY + IN_YAML})).status_code == 200


async def test_the_ceiling_is_refused_and_the_one_in_force_stays(
    client: AsyncClient, admin: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await _ceiling(client, {"attempts": {"default_max": 2}})).status_code == 200
    before = (await client.get("/api/v1/orgs/northwind/policy-ceiling")).json()
    _refused(await _ceiling(client, {"content": {"denied_topics": TOPICS}}), "ceiling")
    assert (await client.get("/api/v1/orgs/northwind/policy-ceiling")).json() == before
    _with_a_judge(monkeypatch)
    assert (await _ceiling(client, {"content": {"denied_topics": TOPICS}})).status_code == 200


async def test_an_agent_version_is_refused_at_birth_and_after(client: AsyncClient, admin: str) -> None:
    content = {"denied_topics": TOPICS}
    _refused(await client.post(AGENTS, json=_born(content)), "spec")
    born = await client.post(AGENTS, json=_born(None))
    assert born.status_code == 201, born.text
    _refused(await client.post(f"{AGENTS}/reader/versions", json=_agent(content)), "spec")


async def test_a_template_s_policy_is_refused_when_a_project_is_created_with_it(
    app: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services import definitions, templates

    real = templates.delivery
    monkeypatch.setattr(
        templates, "delivery", lambda *a, **k: dataclasses.replace(real(*a, **k), policy=POLICY + IN_YAML)
    )
    async with session_scope(orgs="*") as session:
        lazy = await _new_project(session, "lazy")
        await definitions.ensure_defaults(session, lazy)  # a read path never refuses (ADR 0101)
        strict = await _new_project(session, "strict")
        with pytest.raises(ApiError) as refused:
            await definitions.ensure_defaults(session, strict, refuse_unenforced=True)
    assert refused.value.status_code == 422
