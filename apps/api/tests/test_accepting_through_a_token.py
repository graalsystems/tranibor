"""A person accepts a work item through their own API token, as their assistant does (S89-100, ADR 0405).

Only where the deployment lets it, only what is offered to them, and it lends their subscription: neither
their rights nor their machine, until they accept in their own session.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from .agent_scopes_kit import ADMIN, add_member, as_user
from .kits.mcp_decisions import _audit, _rpc, _token, _tool
from .test_default_responsible import ADA, GRACE, _born, _gesture
from .test_standing_acceptances import _asked
from .test_work_item_responsible_at_birth import _history, _holder

TOOL = "accept_work_item"


@pytest.fixture
def allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "tokens_may_accept_work_items", True)


async def _names(app: Any, token: str) -> set[str]:
    return {tool["name"] for tool in (await _rpc(app, token, "tools/list"))["result"]["tools"]}


async def _offered(client: AsyncClient, project: dict[str, Any], to: str = ADA) -> str:
    """Grace, a plain member, opens it and offers it to `to`."""
    for email in (ADA, GRACE):
        await add_member(client, email, "contributor")
    await as_user(client, GRACE)
    return await _born(client, project, responsible=to)


async def _rest(app: Any, client: AsyncClient, who: str, item: str) -> Any:
    await as_user(client, who)
    made = await client.post("/api/v1/me/tokens", json={"name": "script", "scopes": ["*"]})
    headers = {"Authorization": f"Bearer {made.json()['token']}"}
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=headers
    ) as script:
        return await _gesture(script, item, "accept")


async def test_it_is_neither_announced_nor_accepted_by_default(
    app: Any, client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    item = await _offered(client, project)
    token = await _token(app, ADA, "mcp:write")
    assert TOOL not in await _names(app, token)
    refused = await _rest(app, client, ADA, item)
    assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
    assert (await _holder(item))[1] == "offered"


async def test_it_lends_the_subscription_and_nothing_else_until_they_accept_themself(
    app: Any, client: AsyncClient, admin: str, project: dict[str, Any], allowed: None
) -> None:
    item = await _offered(client, project)
    token = await _token(app, ADA, "mcp:write")
    assert TOOL in await _names(app, token)
    assert TOOL not in await _names(app, await _token(app, ADA, "mcp:read")), "a write"

    done = await _tool(app, token, TOOL, work_item=item)

    assert not done.get("isError"), done
    assert done["structuredContent"]["responsible_state"] == "accepted"
    assert done["structuredContent"]["accepted_by_token"] is True
    assert await _asked(item, "carries") == ADA, "whoever opened it: they named it themself"
    assert await _asked(item, "by_hand") is None, "their runner and their restricted reads are read from this"
    assert await _asked(item, "acts_for") == GRACE, "the run reads what its initiator may read"
    (row,) = [row for row in await _audit("workitem.responsible.accept") if row.target_id == item]
    assert row.payload["after"]["by_token"] is True and row.payload["canal"] == "mcp"
    written = len(await _history(item))
    await _tool(app, token, TOOL, work_item=item)
    assert len(await _history(item)) == written, "repeated, it writes nothing"

    # In their own session, they lend the rest; the token said again does not take it back.
    await as_user(client, ADA)
    assert (await client.get(f"/api/v1/work-items/{item}")).json()["responsible"]["accepted_by_token"] is True
    mine = await _gesture(client, item, "accept")
    assert mine.status_code == 200 and "accepted_by_token" not in mine.json()["responsible"]
    assert await _asked(item, "by_hand") == ADA
    again = await _tool(app, token, TOOL, work_item=item)
    assert again["structuredContent"]["accepted_by_token"] is False
    assert await _asked(item, "by_hand") == ADA


async def test_nobody_s_token_accepts_for_someone_else(
    app: Any, client: AsyncClient, admin: str, project: dict[str, Any], allowed: None
) -> None:
    item = await _offered(client, project)
    for other in (GRACE, ADMIN):
        refused = await _tool(app, await _token(app, other, "mcp:write"), TOOL, work_item=item)
        assert refused["isError"] and "only the person" in refused["content"][0]["text"], other
    assert (await _rest(app, client, ADMIN, item)).status_code == 403
    assert (await _holder(item))[1] == "offered"


async def test_handed_over_it_forgets_how_it_was_accepted(
    app: Any, client: AsyncClient, admin: str, project: dict[str, Any], allowed: None
) -> None:
    item = await _offered(client, project)
    await _tool(app, await _token(app, ADA, "mcp:write"), TOOL, work_item=item)
    await as_user(client, ADA)
    given = await _gesture(client, item, "offer", {"to": GRACE, "reason": "yours"})
    assert given.status_code == 200, given.text
    await as_user(client, GRACE)
    assert (await _gesture(client, item, "accept")).status_code == 200
    assert await _asked(item, "by_hand") == GRACE


async def test_an_external_agent_s_token_accepts_nothing(
    app: Any,
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    allowed: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.mcp import caller

    async def attached(session: Any, who: Any, **_: Any) -> None:
        who.agent = "triage-bot"

    item = await _offered(client, project)
    token = await _token(app, ADA, "mcp:write")
    monkeypatch.setattr(caller, "act_as_agent", attached)
    refused = await _tool(app, token, TOOL, work_item=item)
    assert refused["isError"], refused
    assert (await _holder(item))[1] == "offered"
