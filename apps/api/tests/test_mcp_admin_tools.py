"""The MCP door's administration tools (ADR 0271): `mcp:admin` + `org_admin`, nothing else sees them.

Announced only to a person's token of the `mcp:admin` scope who administers an organisation; anything else
answers -32602 like an unknown tool. Each write goes through the REST route function (so its service, its
validation and its audit rows) and adds the door's own `mcp.admin.write` row. A secret, a decision, the
removal of the ceiling and an `org_admin` grant are refused with the console link. The second-administrator
gate holds through the door, even where a deployment waives it for API tokens (ADR 0231).
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.mcp_admin_kit import ORG, kube  # noqa: F401
from .kits.mcp_admin_kit import audit_rows as _audit
from .kits.mcp_admin_kit import mint_token as _token
from .kits.mcp_admin_kit import rpc as _rpc

pytestmark = pytest.mark.usefixtures("admin")  # the organisation and its administrator

ADMIN_TOOLS = {
    "admin_list_plugins",
    "admin_list_plugin_profiles",
    "admin_list_server_instances",
    "admin_list_plugin_approvals",
    "admin_list_connectors",
    "admin_list_members",
    "admin_get_policy_ceiling",
    "admin_list_audit",
    "admin_install_plugin",
    "admin_upgrade_plugin",
    "admin_uninstall_plugin",
    "admin_create_server_instance",
    "admin_delete_server_instance",
    "admin_update_connector",
    "admin_set_policy_ceiling",
    "admin_set_member_role",
}
SECOND = "second-admin@northwind.dev"
MEMBER = "lea@northwind.dev"
INSTALL = {"org": "northwind", "source": "offline", "name": "hello", "version": "1.0.0"}


async def _tool(app: Any, token: str, tool: str, /, **arguments: Any) -> Any:
    """`name` is an argument of several tools, so the tool's own name is positional only."""
    return (await _rpc(app, token, "tools/call", {"name": tool, "arguments": arguments}))["result"]


async def _names(app: Any, token: str) -> set[str]:
    listed = await _rpc(app, token, "tools/list")
    return {t["name"] for t in listed["result"]["tools"] if t["name"].startswith("admin_")}


async def _admin(app: Any) -> str:
    return await _token(app, ADMIN, "mcp:read", "mcp:write", "mcp:admin")


async def _approve_as_second(app: Any, client: AsyncClient, approval_id: str) -> None:
    await add_member(client, SECOND, "org_admin")
    await as_user(client, SECOND)
    approved = await client.post(f"{ORG}/plugin-approvals/{approval_id}/approve")
    assert approved.status_code == 200, approved.text
    await as_user(client, ADMIN)


# -- who sees the tools --------------------------------------------------------------------------------


async def test_an_administrator_with_the_admin_scope_sees_every_admin_tool(
    app: Any, client: AsyncClient
) -> None:
    assert await _names(app, await _admin(app)) == ADMIN_TOOLS


async def test_the_tools_are_not_announced_without_the_scope(app: Any, client: AsyncClient) -> None:
    for scopes in (("mcp:read",), ("mcp:read", "mcp:write")):
        assert await _names(app, await _token(app, ADMIN, *scopes)) == set()


async def test_a_member_who_is_not_an_administrator_sees_nothing_even_with_the_scope(
    app: Any, client: AsyncClient
) -> None:
    await add_member(client, MEMBER, "contributor")
    token = await _token(app, MEMBER, "mcp:read", "mcp:write", "mcp:admin")
    assert await _names(app, token) == set()
    answer = await _rpc(
        app, token, "tools/call", {"name": "admin_list_members", "arguments": {"org": "northwind"}}
    )
    assert answer["error"]["code"] == -32602


async def test_calling_an_unannounced_admin_tool_answers_like_an_unknown_tool(
    app: Any, client: AsyncClient
) -> None:
    token = await _token(app, ADMIN, "mcp:read", "mcp:write")
    answer = await _rpc(
        app, token, "tools/call", {"name": "admin_install_plugin", "arguments": dict(INSTALL)}
    )
    assert answer["error"]["code"] == -32602
    assert not await _audit("mcp.admin.write")


async def test_an_organisation_the_person_does_not_administer_is_refused_like_a_missing_one(
    app: Any, client: AsyncClient
) -> None:
    token = await _admin(app)
    for slug in ("elsewhere", "northwind-nope"):
        result = await _tool(app, token, "admin_list_members", org=slug)
        assert result["isError"] is True
        assert "not found, or you do not administer it" in result["content"][0]["text"]


# -- reads -----------------------------------------------------------------------------------------------


async def test_reads_answer_with_what_the_console_shows(app: Any, client: AsyncClient) -> None:
    token = await _admin(app)
    members = await _tool(app, token, "admin_list_members", org="northwind")
    assert any(m["email"] == ADMIN for m in members["structuredContent"]["members"])
    plugins = await _tool(app, token, "admin_list_plugins", org="northwind")
    assert plugins["structuredContent"]["plugins"]["items"] == []
    ceiling = await _tool(app, token, "admin_get_policy_ceiling", org="northwind")
    assert "ceiling" in ceiling["structuredContent"]
    audit = await _tool(app, token, "admin_list_audit", org="northwind", limit=5)
    assert audit["isError"] is False
    approvals = await _tool(app, token, "admin_list_plugin_approvals", org="northwind")
    assert approvals["structuredContent"]["confirm_url"].endswith("/library/plugins")


async def test_the_connector_listing_never_carries_secret_references(app: Any, client: AsyncClient) -> None:
    token = await _admin(app)
    listed = await _tool(app, token, "admin_list_connectors", org="northwind")
    assert listed["isError"] is False
    assert all("secret_refs" not in c for c in listed["structuredContent"]["connectors"])


# -- the second administrator ----------------------------------------------------------------------------


async def test_an_install_that_needs_a_second_administrator_returns_the_pending_approval(
    app: Any,
    client: AsyncClient,
    kube: Any,  # noqa: F811
) -> None:
    token = await _admin(app)
    result = await _tool(app, token, "admin_install_plugin", **INSTALL)
    assert result["isError"] is False
    structured = result["structuredContent"]
    assert structured["status"] == "pending_approval"
    assert structured["pending_actions"][0]["confirm_url"].endswith("/library/plugins")
    assert "NOT installed yet" in result["content"][0]["text"]
    assert (await client.get(f"{ORG}/plugins")).json()["items"] == []
    # The approval is a person's: the door offers no tool for it; the second administrator's session works.
    assert not any("approve" in n for n in await _names(app, token))
    await _approve_as_second(app, client, structured["approval_id"])
    assert [p["name"] for p in (await client.get(f"{ORG}/plugins")).json()["items"]] == ["hello"]


async def test_the_waiver_of_adr_0231_is_closed_for_the_door_even_where_tokens_may_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`_gate_for` waives the second person for a token only where the deployment lists `plugin_installs`
    in `TRANIBOR_LEGACY_DECISION_ROUTES`: the door's settings never do. (The waiver itself needs a signed OCI
    source: `test_plugin_single_approval.py` proves the gate; this proves the door cannot open it.)"""
    from tranibor_api.config import get_settings
    from tranibor_api.decision_session import PLUGIN_INSTALLS
    from tranibor_api.mcp import admin_tools

    monkeypatch.setenv("TRANIBOR_LEGACY_DECISION_ROUTES", PLUGIN_INSTALLS)
    get_settings.cache_clear()
    try:
        assert PLUGIN_INSTALLS in get_settings().legacy_decision_route_set()
        assert PLUGIN_INSTALLS not in admin_tools._settings().legacy_decision_route_set()
    finally:
        get_settings.cache_clear()


# -- writes go through the service and are audited -------------------------------------------------------


async def test_a_plugin_lifecycle_through_the_door_is_audited(
    app: Any,
    client: AsyncClient,
    kube: Any,  # noqa: F811
) -> None:
    token = await _admin(app)
    asked = await _tool(app, token, "admin_install_plugin", **INSTALL)
    await _approve_as_second(app, client, asked["structuredContent"]["approval_id"])

    instance = await _tool(
        app,
        token,
        "admin_create_server_instance",
        org="northwind",
        plugin="hello",
        server="hello",
        name="paris",
    )
    assert instance["isError"] is False, instance
    assert instance["structuredContent"]["console_url"].endswith("/connectors/installed/paris")
    configured = await _tool(
        app,
        token,
        "admin_update_connector",
        org="northwind",
        name="paris",
        config={"greeting": "bonjour"},
    )
    assert configured["isError"] is False, configured
    assert "secret_refs" not in configured["structuredContent"]["connector"]
    listed = await _tool(
        app, token, "admin_list_server_instances", org="northwind", plugin="hello", server="hello"
    )
    assert "paris" in str(listed["structuredContent"])
    gone = await _tool(
        app,
        token,
        "admin_delete_server_instance",
        org="northwind",
        plugin="hello",
        server="hello",
        instance="paris",
    )
    assert gone["isError"] is False, gone
    removed = await _tool(app, token, "admin_uninstall_plugin", org="northwind", name="hello")
    assert removed["isError"] is False, removed
    assert (await client.get(f"{ORG}/plugins")).json()["items"] == []

    tools = {r.payload["tool"] for r in await _audit("mcp.admin.write")}
    assert tools == {
        "admin_install_plugin",
        "admin_create_server_instance",
        "admin_update_connector",
        "admin_delete_server_instance",
        "admin_uninstall_plugin",
    }
    assert all(r.payload["via"]["door"] == "mcp" for r in await _audit("mcp.admin.write"))
    # The door's usual row counts every write against the day's budget.
    assert len([r for r in await _audit("mcp.call") if r.payload.get("write")]) >= 5
    assert await _audit("plugin.uninstall")


async def test_a_refused_write_leaves_no_door_audit_row(app: Any, client: AsyncClient) -> None:
    result = await _tool(app, await _admin(app), "admin_uninstall_plugin", org="northwind", name="absent")
    assert result["isError"] is True
    assert result["content"][0]["text"].startswith("404")
    assert not await _audit("mcp.admin.write")


async def test_the_policy_ceiling_is_set_through_the_service_and_never_removed(
    app: Any, client: AsyncClient
) -> None:
    token = await _admin(app)
    current = await _tool(app, token, "admin_get_policy_ceiling", org="northwind")
    assert current["isError"] is False
    removed = await _tool(app, token, "admin_set_policy_ceiling", org="northwind", ceiling={})
    assert removed["isError"] is True
    assert "/admin/policy-ceiling" in removed["content"][0]["text"]
    nulled = await _tool(app, token, "admin_set_policy_ceiling", org="northwind", ceiling=None)
    assert nulled["isError"] is True
    assert not await _audit("policy.ceiling")


async def test_a_member_role_changes_but_an_administrator_is_never_granted_or_touched(
    app: Any, client: AsyncClient
) -> None:
    await add_member(client, MEMBER, "contributor")
    await add_member(client, SECOND, "org_admin")
    token = await _admin(app)

    changed = await _tool(app, token, "admin_set_member_role", org="northwind", email=MEMBER, role="approver")
    assert changed["isError"] is False, changed
    assert changed["structuredContent"]["member"]["role"] == "approver"
    row = (await _audit("mcp.admin.write"))[0]
    assert row.payload["previous"] == "contributor" and row.payload["role"] == "approver"

    for email, role in ((MEMBER, "org_admin"), (SECOND, "contributor"), ("new@northwind.dev", "contributor")):
        refused = await _tool(app, token, "admin_set_member_role", org="northwind", email=email, role=role)
        assert refused["isError"] is True, (email, role)
        assert "/admin/members" in refused["content"][0]["text"]
    assert len(await _audit("mcp.admin.write")) == 1


# -- what never goes through the model -------------------------------------------------------------------


@pytest.mark.parametrize("key", ["secret_values", "secret_refs", "api_key", "password"])
async def test_a_secret_is_refused_with_the_console_link(app: Any, client: AsyncClient, key: str) -> None:
    result = await _tool(
        app,
        await _admin(app),
        "admin_update_connector",
        org="northwind",
        name="anything",
        **{key: {"x": "y"}},
    )
    assert result["isError"] is True
    text = result["content"][0]["text"]
    assert "console" in text and "never through a model" in text
    assert not await _audit("mcp.admin.write")


def test_an_agent_a_machine_a_bound_token_and_an_assistant_never_administer() -> None:
    from types import SimpleNamespace

    from tranibor_api.mcp.admin_tools import administered

    def ctx(**changes: Any) -> Any:
        caller: dict[str, Any] = {
            "scopes": frozenset({"mcp:admin"}),
            "agent": None,
            "bound_project": None,
            "principal": SimpleNamespace(
                kind="user", org_roles={"northwind": "org_admin", "acme": "contributor"}
            ),
        }
        door: dict[str, Any] = {"project": None, "assistant": None}
        for key, value in changes.items():
            (caller if key in caller else door)[key] = value
        return SimpleNamespace(caller=SimpleNamespace(**caller), **door)

    assert administered(ctx()) == ["northwind"]
    assert administered(ctx(scopes=frozenset({"mcp:read", "mcp:write"}))) == []
    assert administered(ctx(agent="reviewer")) == []
    assert administered(ctx(bound_project=object())) == []
    assert administered(ctx(project=object())) == []
    assert administered(ctx(assistant=object())) == []
    assert (
        administered(ctx(principal=SimpleNamespace(kind="machine", org_roles={"northwind": "org_admin"})))
        == []
    )
