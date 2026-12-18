# SPDX-License-Identifier: Apache-2.0
"""A discussion reads a project's code through its source control connector (ADR 0300)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.errors import UpstreamError
from tranibor_api.mcp.caller import Caller
from tranibor_api.mcp.tools import Context, ToolRefused, core_tools, project_schema
from tranibor_api.rbac import Principal
from tranibor_api.services import conversation_code as code
from tranibor_contracts import Role
from tranibor_software_delivery.connectors.fakes.scm import FakeScm

PROJECT = "northwind:billing-api"
PRIMARY, OTHER = "northwind/billing", "northwind/agents"
DELIVERY = {
    "repo": {"url": f"https://github.com/{PRIMARY}.git", "default_branch": "main"},
    "repositories": [{"name": "agents", "url": f"https://github.com/{OTHER}.git"}],
}
MEMBER = Principal("u1", "member@northwind.dev", project_roles={"northwind/billing-api": Role.VIEWER})
ORG_WIDE = Principal("u2", "reader@northwind.dev", org_roles={"northwind": Role.VIEWER})
ADMIN = Principal("u3", "admin@northwind.dev", org_roles={"northwind": Role.ORG_ADMIN})


@pytest.fixture
async def forge(
    client: AsyncClient, project: dict[str, Any], github: Any, monkeypatch: pytest.MonkeyPatch
) -> FakeScm:
    from tranibor_adapters.registry import _REGISTRY

    github.add_installation(1, "northwind")
    url = f"/api/v1/projects/{project['id']}"
    config = {k: v for k, v in (await client.get(url)).json()["config"].items() if k != "delivery"}
    saved = await client.patch(url, json={"config": {**config, "delivery": DELIVERY}})
    assert saved.status_code == 200, saved.text
    scm = FakeScm()
    scm.code = {
        PRIMARY: {
            "api/app.py": 'ROUTE = "/results"\npassword = "hunter2hunter2"\n',
            "README.md": "# Billing\n",
        },
        OTHER: {"agent.py": "RESULTS = []\n"},
    }
    for type_name in ("github", "fake"):
        monkeypatch.setitem(_REGISTRY, ("scm", type_name), lambda cfg: scm)
    put = await client.put(f"{url}/connectors/scm", json={"type": "github", "config": {}})
    assert put.status_code == 200, put.text
    return scm


async def _read(principal: Principal, name: str, **arguments: Any) -> tuple[str, Any]:
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        ctx = Context(
            session, Caller(principal, None, frozenset({"mcp:read"})), None, "northwind", "https://c"
        )
        tool = next(t for t in code.tools(project_schema(ctx)) if t.name == name)
        return await tool.execute(ctx, {"project": PROJECT, **arguments})


async def _offered(principal: Principal) -> bool:
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        ctx = Context(
            session, Caller(principal, None, frozenset({"mcp:read"})), None, "northwind", "https://c"
        )
        return await code.available(ctx)


async def test_a_member_searches_lists_and_reads_with_the_connectors_identity(forge: FakeScm) -> None:
    """A viewer of the project, whom the forge has never heard of."""
    text, found = await _read(MEMBER, "search_code", query="/results")
    assert "api/app.py" in text and found["repository"] == PRIMARY and found["files"] == 1
    assert OTHER in text, "the other repositories are named, so that the model may ask for one"
    text, _ = await _read(MEMBER, "list_code")
    assert "- api/\n- README.md" in text
    text, read = await _read(MEMBER, "read_code", path="api/app.py")
    assert '1: ROUTE = "/results"' in text and read["url"].endswith("/api/app.py")
    text, _ = await _read(MEMBER, "read_code", path="agent.py", repository="agents")
    assert "RESULTS" in text


async def test_a_secret_written_in_the_code_is_not_served(forge: FakeScm) -> None:
    text, _ = await _read(MEMBER, "read_code", path="api/app.py")
    assert "hunter2" not in text
    text, _ = await _read(MEMBER, "search_code", query="password")
    assert "hunter2" not in text


async def test_only_a_member_of_the_project_or_the_administrator_reads_its_code(forge: FakeScm) -> None:
    """A role on the whole organisation reads the project's tickets, not its code: nobody added them."""
    assert await _offered(MEMBER) and await _offered(ADMIN)
    assert not await _offered(ORG_WIDE)
    assert (await _read(ADMIN, "list_code"))[0]
    for name, arguments in (
        ("search_code", {"query": "x"}),
        ("list_code", {}),
        ("read_code", {"path": "api/app.py"}),
    ):
        with pytest.raises(ToolRefused, match="not added to the project"):
            await _read(ORG_WIDE, name, **arguments)
    stranger = Principal("u4", "x@globex.dev", project_roles={"globex/billing-api": Role.PROJECT_OWNER})
    with pytest.raises(ToolRefused, match="not found"):
        await _read(stranger, "list_code")


@pytest.mark.parametrize("path", ["../other/contents/x", "api/../../x", "./x", "a//b"])
async def test_a_path_never_climbs_out_of_the_repository(forge: FakeScm, path: str) -> None:
    with pytest.raises(ToolRefused, match="not a path"):
        await _read(MEMBER, "read_code", path=path)


async def test_a_repository_the_project_does_not_declare_is_refused(forge: FakeScm) -> None:
    with pytest.raises(ToolRefused, match="not one of this project's"):
        await _read(MEMBER, "list_code", repository="northwind/payroll")


async def test_a_long_file_is_read_in_parts(forge: FakeScm) -> None:
    forge.code[PRIMARY]["long.py"] = "\n".join(f"line{n}" for n in range(1, 1001))
    text, _ = await _read(MEMBER, "read_code", path="long.py")
    assert "lines 1 to 400 of 1000; read on with `start_line` 401" in text
    text, _ = await _read(MEMBER, "read_code", path="long.py", start_line=995)
    assert "995: line995" in text and "read on" not in text


async def test_a_forge_that_fails_is_a_sentence_never_an_absence(
    forge: FakeScm, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_: Any) -> None:
        raise UpstreamError("github", "quota exhausted", status_code=403)

    monkeypatch.setattr(forge, "read_code", down)
    with pytest.raises(ToolRefused, match=r"refused the read: .*quota exhausted"):
        await _read(MEMBER, "read_code", path="api/app.py")


async def test_without_a_source_control_the_readers_are_not_offered(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    assert not await _offered(MEMBER)
    with pytest.raises(ToolRefused, match="no source control connected"):
        await _read(MEMBER, "list_code")


async def test_the_mcp_door_does_not_announce_them(forge: FakeScm) -> None:
    """An `mcp:read` token given before ADR 0300 opens no code."""
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        ctx = Context(session, Caller(MEMBER, None, frozenset({"mcp:read"})), None, "northwind", "https://c")
        assert not {t.name for t in core_tools(ctx)} & set(code.CODE_READERS)
