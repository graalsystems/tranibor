# SPDX-License-Identifier: Apache-2.0
"""A remote MCP server, declared by its URL, implements a plugin's profile (ADR 0387).

The notes plugin of the fixtures declares `notes/notes@1`; here its `add_note` also asks for a person
(`human_approval`), so that the profile's floor shows. The server is a plain `mcp` connector: nothing but
the administrator's claim and what discovery listed says it implements anything."""

from __future__ import annotations

import copy
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient

from .agent_scopes_kit import add_member, as_user
from .kits.broker_profile import FIXTURES, ORG, PROFILE, _install_notes
from .test_broker_profile import _agent, _names, _run

NAME = "shelf-remote"
UPKEEP = "notes/upkeep@1"
CONNECTOR = f"{ORG}/connectors/{NAME}"
DOC = yaml.safe_load((FIXTURES / "notes" / "profiles" / "notes.yaml").read_text(encoding="utf-8"))


#: A second profile of the same plugin, sharing `get_provider` with the first.
UPKEEP_DOC = {
    "name": "upkeep",
    "version": 1,
    "description": "Emptying a shelf.",
    "tools": [
        DOC["tools"][0],
        {
            "name": "purge_notes",
            "access": "write",
            "human_approval": True,
            "input": {"type": "object", "properties": {}},
            "output": {"type": "object"},
        },
    ],
}


def _listed(tool: dict[str, Any]) -> dict[str, Any]:
    """A tool as a server that keeps the profile lists it, annotations of its library included."""
    incoming = copy.deepcopy(tool["input"])
    for argument in tool.get("platform_arguments") or []:
        incoming["properties"][argument] = {"type": "string", "default": ""}
    returned = {**copy.deepcopy(tool["output"]), "$defs": copy.deepcopy(DOC["$defs"])}
    return {
        "name": tool["name"],
        "description": tool["name"],
        "inputSchema": incoming,
        "outputSchema": returned,
        "annotations": {"readOnlyHint": tool["access"] == "read"},
    }


@pytest.fixture
def notes_releases(tmp_path: Path) -> Iterator[None]:
    """notes 1.0.0, whose `add_note` asks for a person, and 1.1.0, whose `list_notes` allows a longer tag."""
    from tranibor_api.services.plugin_supply import OfflineDirectory, use_plugin_supply

    root = tmp_path / "plugins"
    for version in ("1.0.0", "1.1.0"):
        target = root / "notes" / version
        shutil.copytree(FIXTURES / "notes", target)
        manifest = yaml.safe_load((target / "plugin.yaml").read_text(encoding="utf-8"))
        manifest["metadata"]["version"] = version
        manifest["contents"]["profiles"].append("profiles/upkeep.yaml")
        (target / "profiles" / "upkeep.yaml").write_text(
            yaml.safe_dump(UPKEEP_DOC, sort_keys=False), encoding="utf-8"
        )
        (target / "plugin.yaml").write_text(yaml.safe_dump(manifest, sort_keys=False), encoding="utf-8")
        profile = copy.deepcopy(DOC)
        profile["tools"][2]["human_approval"] = True
        if version == "1.1.0":
            profile["tools"][1]["input"]["properties"]["tag"]["maxLength"] = 128
        (target / "profiles" / "notes.yaml").write_text(
            yaml.safe_dump(profile, sort_keys=False), encoding="utf-8"
        )
    use_plugin_supply(OfflineDirectory(root))
    yield
    use_plugin_supply(None)


@pytest.fixture
def remote(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    import tranibor_adapters
    from tranibor_adapters.fakes.mcp import FakeMcpServer

    tools = [_listed(t) for t in DOC["tools"]]
    tools.append({"name": "purge_notes", "inputSchema": {"type": "object"}})
    fake = FakeMcpServer(tools=tools, token="cle")
    monkeypatch.setattr(tranibor_adapters, "FAKE_MCP", fake)
    monkeypatch.setenv("CONNECTOR_TEST_CLE", "cle")
    yield fake


async def _discover(client: AsyncClient) -> None:
    found = await client.post(f"{CONNECTOR}/discover")
    assert found.status_code == 200, found.text


async def _connect(client: AsyncClient, policy: str = "allowed") -> None:
    body = {"name": NAME, "type": "mcp", "config": {"url": "https://shelf.test/mcp"},
            "secret_refs": {"token": "env:CONNECTOR_TEST_CLE"}}  # fmt: skip
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text
    await _discover(client)
    listed = {o["name"] for o in (await _connector(client))["operations"]}
    for tool in sorted(listed & {"get_provider", "list_notes", "add_note"}):
        opened = await client.patch(f"{CONNECTOR}/operations/{tool}", json={"policy": policy})
        assert opened.status_code == 200, opened.text


async def _claim(client: AsyncClient, implements: list[str] | None = None) -> Any:
    return await client.patch(CONNECTOR, json={"implements": [PROFILE] if implements is None else implements})


async def _connector(client: AsyncClient) -> dict[str, Any]:
    return (await client.get(CONNECTOR)).json()


async def _operation(client: AsyncClient, name: str) -> dict[str, Any]:
    return next(o for o in (await _connector(client))["operations"] if o["name"] == name)


async def _as_ask(project: dict[str, Any]) -> dict[str, Any]:
    """The tools Ask is offered of the connector: `service_decides` (ADR 0282), as `ask_sources` asks."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tools_of_selection

    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return await tools_of_selection(session, {NAME: ["*"]}, row, service_decides=True)


async def test_a_claimed_server_that_keeps_the_profile_is_reached_by_a_profile_entry(
    client: AsyncClient, project: dict[str, Any], remote: Any, notes_releases: None
) -> None:
    await _install_notes(client)
    await _connect(client)
    await _agent(client, [{"profile": PROFILE, "tools": ["*"]}])
    base, headers = await _run(project)
    assert await _names(client, base, headers) == [], "nothing is inferred from what the server lists"

    claimed = await _claim(client)
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["profiles"] == [{"profile": PROFILE, "problems": []}]
    assert await _names(client, base, headers) == [
        f"{NAME}__add_note",
        f"{NAME}__get_provider",
        f"{NAME}__list_notes",
    ], "`purge_notes` is the server's own"

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.readiness import _profile_connectors
    from tranibor_orchestrator.activities.gates import _profile_tools

    gate = {"name": "tool_called", "params": {"tools": [f"profile:{PROFILE}/list_notes"]}}
    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        assert await _profile_connectors(session, row) == ((PROFILE, NAME),)
        called = await _profile_tools(session, row.org_id, [gate])
    assert f"{NAME}__list_notes" in str(called)

    assert (await _claim(client, [])).json()["profiles"] == []
    assert await _names(client, base, headers) == []


async def test_the_profile_floor_holds_in_a_run_whatever_the_administrator_chose(
    client: AsyncClient, project: dict[str, Any], remote: Any, notes_releases: None
) -> None:
    await _install_notes(client)
    await _connect(client, "allowed")
    assert (await _operation(client, "add_note"))["policy"] == "allowed", "no claim, no floor"

    assert (await _claim(client)).status_code == 200
    assert (await _operation(client, "add_note"))["policy"] == "approval", "the row says what happens"
    again = await client.patch(f"{CONNECTOR}/operations/add_note", json={"policy": "allowed"})
    assert again.status_code == 422 and "approved by a person" in again.text
    lowered = await client.patch(f"{CONNECTOR}/operations/add_note", json={"access": "read"})
    assert lowered.status_code == 422, lowered.text

    # A row edited behind the API does not open it either.
    from sqlalchemy import update
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        await session.execute(
            update(ConnectorOperation).where(ConnectorOperation.name == "add_note").values(policy="allowed")
        )
    await _agent(client, [{"profile": PROFILE, "tools": ["add_note"]}])
    base, headers = await _run(project)
    (tool,) = [t for t in (await client.get(base, headers=headers)).json()["tools"] if NAME in t["name"]]
    assert "needs a human approval" in tool["description"]
    proposed = await client.post(f"{base}/{NAME}__add_note", headers=headers, json={"text": "a"})
    assert proposed.json()["result"]["status"] == "pending_approval", proposed.text
    assert remote.calls == []


async def test_one_server_implements_two_profiles_that_share_a_tool(
    client: AsyncClient, project: dict[str, Any], remote: Any, notes_releases: None
) -> None:
    """One `get_provider` of the server answers both profiles; each profile holds or fails on its own."""
    remote.tools[-1] = _listed(UPKEEP_DOC["tools"][1])
    await _install_notes(client)
    await _connect(client)
    claimed = await _claim(client, [PROFILE, UPKEEP])
    assert claimed.status_code == 200, claimed.text
    assert claimed.json()["profiles"] == [
        {"profile": PROFILE, "problems": []},
        {"profile": UPKEEP, "problems": []},
    ]
    opened = await client.patch(f"{CONNECTOR}/operations/purge_notes", json={"policy": "approval"})
    assert opened.status_code == 200, opened.text
    entries = [{"profile": PROFILE, "tools": ["*"]}, {"profile": UPKEEP, "tools": ["*"]}]
    await _agent(client, entries)
    base, headers = await _run(project)
    both = [f"{NAME}__{t}" for t in ("add_note", "get_provider", "list_notes", "purge_notes")]
    assert await _names(client, base, headers) == both

    remote.tools.pop()  # the server no longer lists `purge_notes`: only the profile that names it goes
    await _discover(client)
    kept, lost = (await _connector(client))["profiles"]
    assert kept == {"profile": PROFILE, "problems": []}
    assert lost["profile"] == UPKEEP and "`purge_notes`" in lost["problems"][0]
    assert await _names(client, base, headers) == both[:3], "the agent keeps what the other profile opens"


async def test_a_write_that_the_server_now_calls_a_read_stays_a_write_for_ask(
    client: AsyncClient, project: dict[str, Any], remote: Any, notes_releases: None
) -> None:
    """Ask calls a read directly and asks its person to confirm a write (ADR 0282): a profile write must
    never turn into the first, at any step of a drift."""
    await _install_notes(client)
    await _connect(client)
    assert (await _claim(client)).status_code == 200
    assert (await _as_ask(project))[f"{NAME}__add_note"].is_write

    remote.tools[2]["annotations"] = {"readOnlyHint": True}
    await _discover(client)
    (claim,) = (await _connector(client))["profiles"]
    assert any("is a write of the profile, declared `read`" in p for p in claim["problems"]), claim
    assert f"{NAME}__add_note" not in await _as_ask(project), "drifted: held until a person reopens it"

    held = (await _operation(client, "add_note"))["pending_definition"]
    reopened = await client.patch(
        f"{CONNECTOR}/operations/add_note",
        json={"definition_digest": held["definition_digest"], "policy": "approval"},
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["access"] == "write"
    assert (await _as_ask(project))[f"{NAME}__add_note"].is_write

    # Gone, then listed again as a read: the new row is a write too.
    tool = remote.tools.pop(2)
    await _discover(client)
    remote.tools.insert(2, tool)
    await _discover(client)
    assert (await _operation(client, "add_note"))["access"] == "write"
    assert (await _as_ask(project))[f"{NAME}__add_note"].is_write


async def test_a_server_that_does_not_keep_the_profile_is_refused_with_every_reason(
    client: AsyncClient, project: dict[str, Any], remote: Any, notes_releases: None
) -> None:
    await _install_notes(client)
    del remote.tools[0]  # a server that lists only what its caller may use, or does not support one tool
    del remote.tools[0]["outputSchema"]
    remote.tools[1]["annotations"] = {"readOnlyHint": True}
    del remote.tools[1]["inputSchema"]["properties"]["action_key"]
    await _connect(client)

    refused = await _claim(client)
    assert refused.status_code == 422, refused.text
    for reason in (
        "`get_provider` of `notes/notes@1` is not listed by the last discovery",
        "`list_notes` of `notes/notes@1` declares no `output_schema`",
        "`add_note` of `notes/notes@1` is a write of the profile, declared `read`",
        "must list ['action_key'] as optional arguments",
    ):
        assert reason in refused.text, (reason, refused.text)
    assert (await _connector(client))["profiles"] == []
    assert (await _operation(client, "add_note"))["policy"] == "allowed", "a refusal writes nothing"

    unknown = await _claim(client, ["notes/other@1"])
    assert unknown.status_code == 422 and "no installed plugin declares" in unknown.text


async def test_a_later_discovery_that_breaks_the_profile_unbinds_it_and_one_that_mends_it_binds_it(
    client: AsyncClient, project: dict[str, Any], remote: Any, notes_releases: None
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import ProfileEntry, ProfileReport, tools_of_selection

    await _install_notes(client)
    await _connect(client)
    assert (await _claim(client)).status_code == 200
    kept = copy.deepcopy(remote.tools[1])
    remote.tools[1]["inputSchema"]["properties"]["limit"]["maximum"] = 50
    await _discover(client)

    note = ProfileReport()
    async with session_scope() as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        entry = ProfileEntry(PROFILE, ("*",))
        assert await tools_of_selection(session, {}, row, profiles=[entry], report=note) == {}
        entries = (await session.execute(select(AuditLog))).scalars().all()
    assert note.unbound == {PROFILE: "no connector of the organisation implements it"}
    (claim,) = (await _connector(client))["profiles"]
    assert any("`maximum`" in p for p in claim["problems"]), claim
    assert any("profiles_no_longer_implemented" in str(e.payload) for e in entries)

    remote.tools[1] = kept
    await _discover(client)
    assert (await _connector(client))["profiles"] == [{"profile": PROFILE, "problems": []}]


async def test_the_plugin_that_declares_a_claimed_profile_stays_and_an_upgrade_may_not_break_it(
    client: AsyncClient, admin: str, remote: Any, notes_releases: None
) -> None:
    await _install_notes(client)
    await _connect(client)
    assert (await _claim(client)).status_code == 200

    refused = await client.post(f"{ORG}/plugins/notes/upgrade", json={"version": "1.1.0"})
    assert refused.status_code == 409, refused.text
    assert f"connector `{NAME}`" in refused.text and "`maxLength`" in refused.text

    kept = await client.delete(f"{ORG}/plugins/notes")
    assert kept.status_code == 409 and NAME in kept.text, kept.text

    remote.tools[1]["inputSchema"]["properties"]["tag"]["maxLength"] = 128
    await _discover(client)
    upgraded = await client.post(f"{ORG}/plugins/notes/upgrade", json={"version": "1.1.0"})
    assert upgraded.status_code == 200, upgraded.text
    assert (await _connector(client))["profiles"] == [{"profile": PROFILE, "problems": []}]

    assert (await _claim(client, [])).status_code == 200
    assert (await client.delete(f"{ORG}/plugins/notes")).status_code == 200


async def test_only_an_administrator_says_what_a_connector_implements(
    client: AsyncClient, admin: str, remote: Any, notes_releases: None
) -> None:
    await _install_notes(client)
    await _connect(client)
    await add_member(client, "dev@northwind.dev", "viewer")
    await as_user(client, "dev@northwind.dev")
    assert (await _claim(client)).status_code == 403
