"""Import an agent from a repository or an upload (S91-20, ADR 0260).

No test reaches a host: repositories are recorded tarballs served by `FakeSourceFetcher`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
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
    response = await client.post(PREVIEW, json={"url": ANTHROPICS, "ref": ref})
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
            "url": ANTHROPICS,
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
            "url": ANTHROPICS,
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
        json={"url": ANTHROPICS, "sha": preview["sha"], "digest": preview["digest"], "item": item},
    )
    assert refused.status_code == 422, refused.text
    assert (await client.get("/api/v1/orgs/northwind/agents")).json()["items"] == []


async def test_apply_refuses_a_branch_instead_of_a_commit(client: AsyncClient, admin: str, fake: Any) -> None:
    preview = await _preview(client)
    refused = await client.post(
        APPLY,
        json={
            "url": ANTHROPICS,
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
    both = await client.post(PREVIEW, json={"document": DECLARED, "url": ANTHROPICS, "ref": "main"})
    neither = await client.post(PREVIEW, json={})
    assert both.status_code == neither.status_code == 422
    no_ref = await client.post(PREVIEW, json={"url": ANTHROPICS})
    assert no_ref.status_code == 422


async def test_a_developer_without_the_role_cannot_import(client: AsyncClient, admin: str, fake: Any) -> None:
    await _member("dev@northwind.dev", "contributor")
    async with AsyncClient(transport=ASGITransport(app=client._transport.app), base_url="http://test") as dev:  # type: ignore[attr-defined]
        await login(dev, "dev@northwind.dev")
        assert (await dev.post(PREVIEW, json={"url": ANTHROPICS, "ref": "main"})).status_code == 403
        assert (await dev.post(PREVIEW, json={"document": DECLARED})).status_code == 403


# ── several items, each through its own gate (S91-20b, ADR 0260 point 5) ─────────────────────────


@pytest.fixture
def remote() -> Iterator[Any]:
    from .conftest_remote import remote_agent

    yield from remote_agent()


def _repo_with(remote: Any) -> dict[str, str]:
    import json

    return {
        **{k: v for k, v in REPO.items() if k != ".well-known/agent-card.json"},
        ".well-known/agent.json": json.dumps({"name": "Rovo Helper", "url": remote.host}),
        "skills/notes/SKILL.md": _skill_md("notes"),
    }


@pytest.fixture
def fake_with_remote(remote: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    from tranibor_api.services.skill_sources import FakeSourceFetcher, set_fetcher

    from .conftest_remote import set_sealing_key

    set_sealing_key(monkeypatch)
    remote.security = "none"
    fetcher = FakeSourceFetcher()
    fetcher.add(ANTHROPICS, SHA1, tarball(_repo_with(remote)), refs={"main": SHA1})
    set_fetcher(fetcher)
    yield fetcher
    set_fetcher(None)


ITEMS = "/api/v1/orgs/northwind/agent-imports/apply-items"


async def _apply_items(client: AsyncClient, paths: list[str], preview: dict[str, Any]) -> Any:
    return await client.post(
        ITEMS,
        json={"url": ANTHROPICS, "sha": preview["sha"], "digest": preview["digest"], "items": paths},
    )


async def test_the_preview_says_what_each_item_will_do(
    client: AsyncClient, admin: str, fake_with_remote: Any
) -> None:
    body = await _preview(client)
    outcome = {i["path"]: i["outcome"] for i in body["items"]}
    assert outcome["agents/triage.yaml"] == "creates"
    assert outcome[".well-known/agent.json"] == "creates"
    assert outcome["skills/notes"] == "creates"
    assert outcome["skills/pdf"] == "waits", "a script makes it high: a second reviewer"
    assert outcome["plugin.yaml"] == "waits", "a plugin is a request for a second administrator"
    assert outcome["hosted.yaml"] == "listed"


async def test_apply_items_creates_what_one_administrator_may_and_lists_what_waits(
    client: AsyncClient, admin: str, fake_with_remote: Any
) -> None:
    preview = await _preview(client)
    applied = await _apply_items(
        client,
        ["agents/triage.yaml", ".well-known/agent.json", "skills/notes", "skills/pdf", "plugin.yaml"],
        preview,
    )
    assert applied.status_code == 201, applied.text
    body = applied.json()
    created = {o["path"]: o for o in body["created"]}
    assert set(created) == {"agents/triage.yaml", ".well-known/agent.json", "skills/notes"}
    assert created["skills/notes"]["ref"] == "notes"
    waiting = body["waiting"]
    assert [w["path"] for w in waiting] == ["skills/pdf"]
    assert waiting[0]["waits_for"] and waiting[0]["request"]
    assert [r["path"] for r in body["refused"]] == ["plugin.yaml"]
    agents = {a["slug"]: a for a in (await client.get("/api/v1/orgs/northwind/agents")).json()["items"]}
    assert set(agents) == {"triage-bot", "rovo-helper"} and agents["rovo-helper"]["kind"] == "remote"
    version = (await client.get("/api/v1/orgs/northwind/agents/rovo-helper/versions/1")).json()
    assert version["spec"]["runtime"]["pinned_card"]["digest"], "the live card was read and pinned"
    skills = {s["slug"]: s for s in (await client.get("/api/v1/orgs/northwind/skills")).json()["items"]}
    assert set(skills) == {"notes", "pdf"}


async def test_a_high_skill_is_not_usable_until_a_second_person_reviews_it(
    client: AsyncClient, admin: str, fake_with_remote: Any
) -> None:
    preview = await _preview(client)
    await _apply_items(client, ["skills/pdf"], preview)
    skill = (await client.get("/api/v1/orgs/northwind/skills/pdf")).json()
    assert skill["versions"][0]["review_status"] != "approved"


async def test_apply_items_is_a_409_when_the_source_moved(
    client: AsyncClient, admin: str, fake_with_remote: Any
) -> None:
    preview = await _preview(client)
    stale = await client.post(
        ITEMS, json={"url": ANTHROPICS, "sha": SHA1, "digest": "sha256:other", "items": ["skills/notes"]}
    )
    assert stale.status_code == 409 and preview["digest"] != "sha256:other"
    assert (await client.get("/api/v1/orgs/northwind/skills")).json()["items"] == []


async def test_one_refused_item_does_not_undo_the_others(
    client: AsyncClient, admin: str, fake_with_remote: Any
) -> None:
    preview = await _preview(client)
    await _apply_items(client, ["skills/notes"], preview)
    again = await _apply_items(client, ["skills/notes", "agents/broken.yaml"], preview)
    body = again.json()
    assert [r["path"] for r in body["refused"]] == ["agents/broken.yaml"]
    assert body["refused"][0]["detail"].startswith("refused:")


async def test_a_card_that_asks_for_authentication_is_refused_with_the_reason(
    client: AsyncClient, admin: str, fake_with_remote: Any, remote: Any
) -> None:
    remote.security = "bearer"
    preview = await _preview(client)
    body = (await _apply_items(client, [".well-known/agent.json"], preview)).json()
    assert body["created"] == [] and "credential" in body["refused"][0]["detail"]
    assert (await client.get("/api/v1/orgs/northwind/agents")).json()["items"] == []


HELLO = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "hello"
SECOND = "second-admin@northwind.dev"


@pytest.fixture
def fake_with_plugin(remote: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    from tranibor_api.services.skill_sources import FakeSourceFetcher, set_fetcher

    files: dict[str, str | bytes] = {
        f"plugins/hello/{p.relative_to(HELLO).as_posix()}": p.read_bytes()
        for p in sorted(HELLO.rglob("*"))
        if p.is_file()
    }
    fetcher = FakeSourceFetcher()
    fetcher.add(ANTHROPICS, SHA1, tarball(files), refs={"main": SHA1})
    set_fetcher(fetcher)
    yield fetcher
    set_fetcher(None)


async def test_a_plugin_from_a_repository_waits_for_a_second_administrator_who_then_approves_it(
    client: AsyncClient, admin: str, fake_with_plugin: Any
) -> None:
    from .agent_scopes_kit import add_member, as_user

    org = "/api/v1/orgs/northwind"
    preview = await _preview(client)
    applied = await _apply_items(client, ["plugins/hello/plugin.yaml"], preview)
    assert applied.status_code == 201, applied.text
    body = applied.json()
    assert body["created"] == [] and body["refused"] == []
    [waiting] = body["waiting"]
    assert waiting["ref"] == "hello" and waiting["request"] and "second administrator" in waiting["waits_for"]
    assert (await client.get(f"{org}/plugins")).json()["items"] == [], "nothing is installed by the import"
    pending = (await client.get(f"{org}/plugin-approvals")).json()
    assert [p["name"] for p in pending["items"]] == ["hello"]
    assert pending["items"][0]["source"].startswith(f"git:{ANTHROPICS}@{SHA1}#plugins/hello")
    # A second administrator approves; the plugin is obtained again at the same commit.
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{org}/plugin-approvals/{waiting['request']}/approve")
    assert approved.status_code == 200, approved.text
    assert [p["name"] for p in (await client.get(f"{org}/plugins")).json()["items"]] == ["hello"]


@pytest.fixture
def fake_with_hosted() -> Iterator[Any]:
    from tranibor_adapters.fakes.storage import FakeObjectStore
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services.skill_sources import FakeSourceFetcher, set_fetcher

    use_object_store(FakeObjectStore())
    files = {
        "agents/echo/hosted.yaml": "display_name: Echo\nentrypoint: main.py\n",
        "agents/echo/main.py": "print('hi')\n",
        "agents/echo/requirements.txt": "httpx==0.28.1\n",
        "agents/lost/hosted.yaml": "display_name: Lost\n",
    }
    fetcher = FakeSourceFetcher()
    fetcher.add(ANTHROPICS, SHA1, tarball(files), refs={"main": SHA1})
    set_fetcher(fetcher)
    yield fetcher
    set_fetcher(None)
    use_object_store(None)


async def test_a_hosted_folder_becomes_a_hosted_agent_built_at_publication(
    client: AsyncClient, admin: str, fake_with_hosted: Any
) -> None:
    preview = await _preview(client)
    outcome = {i["path"]: i["outcome"] for i in preview["items"]}
    assert outcome == {"agents/echo/hosted.yaml": "creates", "agents/lost/hosted.yaml": "listed"}
    applied = await _apply_items(client, list(outcome), preview)
    assert applied.status_code == 201, applied.text
    body = applied.json()
    [created] = body["created"]
    assert created["ref"] == "echo" and "release gate" in created["detail"]
    assert [r["path"] for r in body["refused"]] == ["agents/lost/hosted.yaml"]
    version = (await client.get("/api/v1/orgs/northwind/agents/echo/versions/1")).json()
    source = version["spec"]["runtime"]["source"]
    assert source["entry_point"] == ["python", "main.py"] and source["sha256"].startswith("sha256:")
    assert version["spec"]["runtime"]["build"]["status"] == "pending", "built later, never at import"
    stored = (await client.get(f"/api/v1/orgs/northwind/hosted-sources/{source['sha256']}")).json()
    assert sorted(stored["files"]) == ["hosted.yaml", "main.py", "requirements.txt"]
