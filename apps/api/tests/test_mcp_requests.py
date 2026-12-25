"""A member asks for an MCP server, an administrator decides (ADR 0267), as for a host (ADR 0066)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient

from .egress_support import ORG, as_person

BASE = f"{ORG}/mcp-requests"
ALICE = "alice@northwind.dev"
BOB = "bob@northwind.dev"
HELLO = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "hello"


@pytest.fixture
def sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One source, offering `hello` without its server: a single administrator installs it."""
    from tranibor_api.config import reset_settings_cache
    from tranibor_core.plugins import pack

    plugin, offline = tmp_path / "hello", tmp_path / "offline"
    shutil.copytree(HELLO, plugin)
    shutil.rmtree(plugin / "servers")
    manifest = yaml.safe_load((plugin / "plugin.yaml").read_text(encoding="utf-8"))
    manifest["contents"].pop("servers")
    (plugin / "plugin.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
    offline.mkdir()
    pack(plugin, offline / "hello-1.0.0.tar.gz")
    monkeypatch.setenv("TRANIBOR_PLUGINS_OFFLINE", str(offline))
    reset_settings_cache()


async def _audit() -> list[str]:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog.action).order_by(AuditLog.ts))).tuples()
        return [a for (a,) in rows if a.startswith("mcp.request.")]


async def _install_in_db(entry: str, name: str) -> None:
    """What installing from the library leaves: a connector that names its entry."""
    from sqlalchemy import select
    from tranibor_api.db.models import Organization, OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            OrgConnector(
                org_id=org.id,
                name=name,
                kind="mcp",
                type="mcp",
                config={},
                catalogue_entry=f"{entry}@2026.12.0",
            )
        )


async def test_a_member_asks_for_a_server_and_asking_twice_is_the_same_request(
    client: AsyncClient, admin: str
) -> None:
    async with as_person(client, ALICE, "contributor") as alice, as_person(client, BOB, "contributor") as bob:
        asked = await alice.post(BASE, json={"entry_id": "notion", "reason": "our wiki"})
        assert asked.status_code == 201, asked.text
        request = asked.json()
        assert (request["entry_id"], request["title"], request["status"], request["requested_by"]) == (
            "notion",
            "Notion",
            "requested",
            ALICE,
        )
        assert request["url"] is None and request["reason"] == "our wiki"
        again = await bob.post(BASE, json={"entry_id": "notion"})
        assert again.status_code == 201 and again.json()["id"] == request["id"], (
            "the same server, the same request"
        )
        # A member reads their own requests, not another's; the administrator reads all, and may decide.
        mine = (await alice.get(BASE)).json()
        assert [r["id"] for r in mine["items"]] == [request["id"]] and mine["can_decide"] is False
        assert (await bob.get(BASE)).json()["items"] == []
    waiting = (await client.get(BASE)).json()
    assert [r["id"] for r in waiting["items"]] == [request["id"]] and waiting["can_decide"] is True
    assert await _audit() == ["mcp.request.create"], "the repeat leaves no second trace"


async def test_an_address_the_library_does_not_list_is_kept_without_its_secrets(
    client: AsyncClient, admin: str
) -> None:
    async with as_person(client, ALICE, "contributor") as alice:
        asked = await alice.post(BASE, json={"url": "https://MCP.Acme.test/v1/?token=s3cret#frag"})
        assert asked.status_code == 201, asked.text
        assert (asked.json()["url"], asked.json()["title"], asked.json()["entry_id"]) == (
            "https://mcp.acme.test/v1",
            "mcp.acme.test",
            None,
        )
        same = await alice.post(BASE, json={"url": "https://mcp.acme.test/v1"})
        assert same.json()["id"] == asked.json()["id"]
        for refused in (
            {"url": "http://mcp.acme.test/"},
            {"url": "https://user:pw@mcp.acme.test/"},
            {"url": "not a url"},
            {},
            {"entry_id": "notion", "url": "https://mcp.acme.test/"},
            {"entry_id": "Not An Id"},
        ):
            assert (await alice.post(BASE, json=refused)).status_code == 422, refused


async def test_what_cannot_be_requested(client: AsyncClient, admin: str) -> None:
    async with as_person(client, ALICE, "contributor") as alice:
        assert (await alice.post(BASE, json={"entry_id": "no-such-server"})).status_code == 404
        await _install_in_db("github", "github")
        installed = await alice.post(BASE, json={"entry_id": "github"})
        assert installed.status_code == 409 and "already installed" in installed.text
    # Whoever installs servers does not ask for them.
    assert (await client.post(BASE, json={"entry_id": "notion"})).status_code == 409


async def test_a_person_may_have_twenty_requests_waiting(client: AsyncClient, admin: str) -> None:
    from tranibor_api.services.mcp_requests import MAX_OPEN_REQUESTS

    async with as_person(client, ALICE, "contributor") as alice:
        for n in range(MAX_OPEN_REQUESTS):
            assert (await alice.post(BASE, json={"url": f"https://s{n}.acme.test/"})).status_code == 201
        assert (await alice.post(BASE, json={"url": "https://one-more.acme.test/"})).status_code == 429
        # Asking for what already waits is not one more.
        assert (await alice.post(BASE, json={"url": "https://s0.acme.test/"})).status_code == 201


async def test_an_administrator_approves_or_refuses_and_a_member_cannot(
    client: AsyncClient, admin: str
) -> None:
    async with as_person(client, ALICE, "contributor") as alice:
        first = (await alice.post(BASE, json={"entry_id": "notion"})).json()
        second = (await alice.post(BASE, json={"entry_id": "linear"})).json()
        assert (await alice.post(f"{BASE}/{first['id']}/approve")).status_code == 403
        assert (await alice.post(f"{BASE}/{first['id']}/refuse")).status_code == 403
    approved = await client.post(f"{BASE}/{first['id']}/approve", json={"connector": "notion", "note": "ok"})
    assert approved.status_code == 200, approved.text
    assert (approved.json()["status"], approved.json()["connector"], approved.json()["decided_by"]) == (
        "approved",
        "notion",
        admin,
    )
    refused = await client.post(f"{BASE}/{second['id']}/refuse", json={"note": "not this quarter"})
    assert (refused.json()["status"], refused.json()["decision_note"]) == ("refused", "not this quarter")
    assert (await client.post(f"{BASE}/{first['id']}/refuse")).status_code == 409, "decided once"
    assert (await client.post(f"{BASE}/{second['id']}/approve")).status_code == 409
    assert (await client.post(f"{BASE}/nope/approve")).status_code == 404
    assert (await client.get(BASE)).json()["items"] == [], "nothing waits any more"
    decided = (await client.get(BASE, params={"status": "all"})).json()["items"]
    assert {r["status"] for r in decided} == {"approved", "refused"}
    assert await _audit() == [
        "mcp.request.create",
        "mcp.request.create",
        "mcp.request.approve",
        "mcp.request.refuse",
    ]
    # A refused server may be asked for again: only a waiting request is the same request.
    async with as_person(client, ALICE) as alice:
        again = await alice.post(BASE, json={"entry_id": "linear"})
        assert again.status_code == 201 and again.json()["id"] != second["id"]


async def test_a_pasted_token_decides_nothing(client: AsyncClient, app: Any, admin: str) -> None:
    """Approving widens what the organisation runs: it is the person's own gesture (ADR 0154 §7)."""
    from tranibor_api.decision_session import CODE

    from .test_agent_release_channels import token_client

    async with as_person(client, ALICE, "contributor") as alice:
        asked = (await alice.post(BASE, json={"entry_id": "notion"})).json()
    async with await token_client(app, client) as machine:
        for verb in ("approve", "refuse"):
            refused = await machine.post(f"{BASE}/{asked['id']}/{verb}")
            assert refused.status_code == 403 and refused.json()["code"] == CODE, refused.text


async def test_a_member_asks_for_a_plugin_and_installing_it_answers_them(
    client: AsyncClient, admin: str, sources: None
) -> None:
    async with as_person(client, ALICE, "contributor") as alice:
        assert (await alice.post(BASE, json={"plugin": "no-such-plugin"})).status_code == 404
        both = await alice.post(BASE, json={"plugin": "hello", "entry_id": "notion"})
        assert both.status_code == 422
        asked = await alice.post(BASE, json={"plugin": "hello", "reason": "to greet"})
        assert asked.status_code == 201, asked.text
        request = asked.json()
        assert (request["plugin"], request["title"], request["entry_id"], request["url"]) == (
            "hello",
            "hello",
            None,
            None,
        )
        again = await alice.post(BASE, json={"plugin": "hello"})
        assert again.json()["id"] == request["id"], "the same plugin, the same request"
        assert (await alice.post(BASE, json={"entry_id": "notion"})).json()["plugin"] is None

        refused = await alice.post(
            f"{ORG}/plugins/install", json={"source": "offline", "name": "hello", "version": "^1"}
        )
        assert refused.status_code == 403, "asking gives no right to install"
        done = await client.post(
            f"{ORG}/plugins/install", json={"source": "offline", "name": "hello", "version": "^1"}
        )
        assert done.status_code == 201, done.text
        mine = {r["title"]: r for r in (await alice.get(BASE, params={"status": "all"})).json()["items"]}
        assert mine["hello"]["status"] == "approved" and mine["hello"]["decided_by"]
        assert mine["Notion"]["status"] == "requested", "only the request for this plugin is answered"
        assert (await alice.post(BASE, json={"plugin": "hello"})).status_code == 409
    assert await _audit() == ["mcp.request.create", "mcp.request.create", "mcp.request.approve"]


async def test_an_administrator_refuses_a_plugin_and_the_member_may_ask_again(
    client: AsyncClient, admin: str, sources: None
) -> None:
    async with as_person(client, ALICE, "contributor") as alice:
        first = (await alice.post(BASE, json={"plugin": "hello"})).json()
        refused = await client.post(f"{BASE}/{first['id']}/refuse", json={"note": "not this quarter"})
        assert refused.status_code == 200 and refused.json()["plugin"] == "hello"
        second = await alice.post(BASE, json={"plugin": "hello"})
        assert second.status_code == 201 and second.json()["id"] != first["id"]


async def test_a_plugin_no_version_of_which_runs_here_is_not_requested(
    client: AsyncClient, admin: str, sources: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import plugin_sources

    monkeypatch.setattr(plugin_sources, "core_version", lambda: "0.0.1")
    async with as_person(client, ALICE, "contributor") as alice:
        refused = await alice.post(BASE, json={"plugin": "hello"})
    assert refused.status_code == 409 and "runs on this version" in refused.text
