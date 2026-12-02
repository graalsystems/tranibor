"""Import an agent from a repository or an upload (S91-20, ADR 0260).

No test reaches a host: repositories are recorded tarballs served by `FakeSourceFetcher`.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from .conftest import login
from .test_skills_from_git import ANTHROPICS, SHA1, SHA2, _member, _skill_md, tarball

DECLARED = """\
apiVersion: tranibor/v1
kind: AgentExport
identity:
  slug: triage-bot
  display_name: Triage bot
purpose:
  description: Sorts incoming tickets.
  instructions: Read the ticket and label it.
tools:
  - name: jira.search
access: {everything: true}
cannot_do: [delete]
"""
REPO = {
    "agents/triage.yaml": DECLARED,
    "agents/broken.yaml": "kind: AgentExport\napiVersion: tranibor/v1\nidentity: {slug: Bad Slug}\n",
    "plugin.yaml": "metadata: {name: acme}\ncontents: {servers: [{name: s}]}\n",
    "hosted.yaml": "entrypoint: main.py\n",
    ".well-known/agent-card.json": '{"name": "Remote one"}',
    "skills/pdf/SKILL.md": _skill_md("pdf"),
    "skills/pdf/scripts/fill.py": "print('x')\n",
    "notes.md": "ignored\n",
}


@pytest.fixture
def fake() -> Iterator[Any]:
    from tranibor_api.services.skill_sources import FakeSourceFetcher, set_fetcher

    fetcher = FakeSourceFetcher()
    fetcher.add(ANTHROPICS, SHA1, tarball(REPO), refs={"main": SHA1})
    moved = {**REPO, "agents/triage.yaml": DECLARED.replace("label it", "label it and answer")}
    fetcher.add(ANTHROPICS, SHA2, tarball(moved), refs={"moved": SHA2})
    set_fetcher(fetcher)
    yield fetcher
    set_fetcher(None)


PREVIEW = "/api/v1/orgs/northwind/agent-imports/preview"
APPLY = "/api/v1/orgs/northwind/agent-imports/apply"


async def _preview(client: AsyncClient, ref: str = "main") -> dict[str, Any]:
    response = await client.post(PREVIEW, json={"repo_url": ANTHROPICS, "ref": ref})
    assert response.status_code == 200, response.text
    return response.json()


async def test_the_preview_detects_each_shape_and_writes_nothing(
    client: AsyncClient, admin: str, fake: Any
) -> None:
    body = await _preview(client)
    assert body["sha"] == SHA1 and body["digest"].startswith("sha256:")
    by_path = {i["path"]: i for i in body["items"]}
    assert by_path["agents/triage.yaml"]["shape"] == "declarative_agent"
    assert by_path["agents/triage.yaml"]["gate"] == "one_administrator"
    assert by_path["agents/triage.yaml"]["applicable"] is True
    assert "jira.search" in by_path["agents/triage.yaml"]["notes"][0]
    assert by_path["agents/triage.yaml"]["ignored"] == ["access", "cannot_do"], "computed parts are dropped"
    assert by_path["agents/broken.yaml"]["problem"]
    assert by_path["plugin.yaml"]["gate"] == "second_person"
    assert by_path["hosted.yaml"]["gate"] == "second_person"
    assert by_path[".well-known/agent-card.json"]["shape"] == "a2a_card"
    assert by_path["skills/pdf"]["gate"] == "second_person", "a script makes a skill high"
    assert not by_path["plugin.yaml"]["applicable"]
    assert "notes.md" not in by_path
    agents = (await client.get("/api/v1/orgs/northwind/agents")).json()["items"]
    assert agents == [], "a preview writes nothing"


async def test_apply_creates_the_declared_agent_and_audits_it(
    client: AsyncClient, admin: str, fake: Any
) -> None:
    preview = await _preview(client)
    applied = await client.post(
        APPLY,
        json={
            "repo_url": ANTHROPICS,
            "sha": preview["sha"],
            "digest": preview["digest"],
            "item": "agents/triage.yaml",
        },
    )
    assert applied.status_code == 201, applied.text
    agent = applied.json()
    assert agent["slug"] == "triage-bot" and agent["display_name"] == "Triage bot"
    version = (await client.get("/api/v1/orgs/northwind/agents/triage-bot/versions/1")).json()
    assert version["spec"]["instructions"] == "Read the ticket and label it."
    assert version["spec"]["mcp_servers"] == [], "a named tool stays closed"
    assert SHA1[:12] in version["message"]


async def test_apply_is_a_409_when_the_source_moved(client: AsyncClient, admin: str, fake: Any) -> None:
    preview = await _preview(client)
    other = await _preview(client, "moved")
    assert other["digest"] != preview["digest"]
    stale = await client.post(
        APPLY,
        json={
            "repo_url": ANTHROPICS,
            "sha": other["sha"],
            "digest": preview["digest"],
            "item": "agents/triage.yaml",
        },
    )
    assert stale.status_code == 409, stale.text
    assert (await client.get("/api/v1/orgs/northwind/agents")).json()["items"] == []


@pytest.mark.parametrize("item", ["plugin.yaml", "hosted.yaml", "skills/pdf", "agents/broken.yaml"])
async def test_a_plugin_a_hosted_source_a_script_skill_or_a_broken_file_is_not_created_here(
    client: AsyncClient, admin: str, fake: Any, item: str
) -> None:
    preview = await _preview(client)
    refused = await client.post(
        APPLY,
        json={"repo_url": ANTHROPICS, "sha": preview["sha"], "digest": preview["digest"], "item": item},
    )
    assert refused.status_code == 422, refused.text
    assert (await client.get("/api/v1/orgs/northwind/agents")).json()["items"] == []


async def test_apply_refuses_a_branch_instead_of_a_commit(client: AsyncClient, admin: str, fake: Any) -> None:
    preview = await _preview(client)
    refused = await client.post(
        APPLY,
        json={
            "repo_url": ANTHROPICS,
            "sha": "main",
            "digest": preview["digest"],
            "item": "agents/triage.yaml",
        },
    )
    assert refused.status_code == 422 and "SHA" in refused.text


async def test_an_uploaded_definition_previews_and_applies(
    client: AsyncClient, admin: str, fake: Any
) -> None:
    preview = await client.post(PREVIEW, json={"document": DECLARED})
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["sha"] is None and body["items"][0]["applicable"] is True
    applied = await client.post(
        APPLY,
        json={
            "document": DECLARED,
            "digest": body["digest"],
            "item": body["items"][0]["path"],
            "slug": "triage-two",
        },
    )
    assert applied.status_code == 201, applied.text
    assert applied.json()["slug"] == "triage-two"


async def test_a_source_needs_exactly_one_of_repository_or_document(
    client: AsyncClient, admin: str, fake: Any
) -> None:
    both = await client.post(PREVIEW, json={"document": DECLARED, "repo_url": ANTHROPICS, "ref": "main"})
    neither = await client.post(PREVIEW, json={})
    assert both.status_code == neither.status_code == 422
    no_ref = await client.post(PREVIEW, json={"repo_url": ANTHROPICS})
    assert no_ref.status_code == 422


async def test_a_developer_without_the_role_cannot_import(client: AsyncClient, admin: str, fake: Any) -> None:
    await _member("dev@northwind.dev", "developer")
    async with AsyncClient(transport=ASGITransport(app=client._transport.app), base_url="http://test") as dev:  # type: ignore[attr-defined]
        await login(dev, "dev@northwind.dev")
        assert (await dev.post(PREVIEW, json={"repo_url": ANTHROPICS, "ref": "main"})).status_code == 403
        assert (await dev.post(PREVIEW, json={"document": DECLARED})).status_code == 403
