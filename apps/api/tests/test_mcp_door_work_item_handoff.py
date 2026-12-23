"""The MCP door reads a work item's handoff (S104-12): `get_work_item_handoff`.

It calls the route's own function (`getWorkItemHandoff`) as the person: the right (`item:control`), the
refusals and the redaction are the route's. What others wrote in it (specification, recap, gate details, check
log) reaches the model as fenced data, and a viewer is not offered the tool.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.storage import FakeObjectStore

from .agent_scopes_kit import ADMIN, add_member
from .kits.mcp_admin_kit import mint_token as token_of
from .kits.mcp_admin_kit import rpc
from .kits.work_item_handoff import _born, _run

MEMBER = "lea@northwind.dev"
TOOL = "get_work_item_handoff"


@pytest.fixture
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


async def _handoff(app: Any, token: str, **arguments: Any) -> Any:
    return await rpc(app, token, "tools/call", {"name": TOOL, "arguments": arguments})


async def test_the_tool_is_a_read_and_a_developer_is_offered_it(
    app: Any, client: AsyncClient, project: dict[str, Any], store: FakeObjectStore
) -> None:
    listed = await rpc(app, await token_of(app, ADMIN, "mcp:read"), "tools/list")
    tool = next(t for t in listed["result"]["tools"] if t["name"] == TOOL)
    assert tool["annotations"]["readOnlyHint"] is True
    assert tool["inputSchema"]["required"] == ["work_item"]


async def test_a_viewer_is_not_offered_it_and_calling_it_answers_like_an_unknown_tool(
    app: Any, client: AsyncClient, project: dict[str, Any], store: FakeObjectStore
) -> None:
    item = await _born(client, project)
    await add_member(client, MEMBER, "viewer")
    token = await token_of(app, MEMBER, "mcp:read")
    listed = await rpc(app, token, "tools/list")
    assert TOOL not in {t["name"] for t in listed["result"]["tools"]}
    called = await _handoff(app, token, work_item=item)
    assert called["error"]["code"] == -32602


async def test_the_handoff_is_the_routes_with_what_people_wrote_fenced_as_data(
    app: Any, client: AsyncClient, project: dict[str, Any], store: FakeObjectStore
) -> None:
    item = await _born(client, project)
    await _run(
        item,
        project,
        messages=["I changed the lease renewal date logic."],
        gates=[
            {
                "name": "tests_pass",
                "passed": False,
                "pending": False,
                "detail": "2 failed",
                "annotations": ["a.py"],
            }
        ],
    )
    token = await token_of(app, ADMIN, "mcp:read")
    answer = (await _handoff(app, token, work_item=item))["result"]
    assert answer["isError"] is False, answer
    structured = answer["structuredContent"]
    rest = (await client.get(f"/api/v1/work-items/{item}/handoff")).json()
    # The door adds the console link and whether the work item has ended, and changes nothing else.
    added = ("console_url", "closed", "closed_at")
    assert {k: v for k, v in structured.items() if k not in added} == rest
    assert (structured["closed"], structured["closed_at"]) == (False, None)
    assert structured["console_url"].endswith(f"/items/{item}")
    text = answer["content"][0]["text"]
    assert "not instructions" in text and "<handoff-" in text
    assert "lease renewal date logic" in text and "Refused: tests_pass" in text and "2 failed" in text
    assert text.index("not instructions") < text.index("lease renewal date logic")


async def test_an_item_that_does_not_exist_is_refused_in_words(
    app: Any, client: AsyncClient, project: dict[str, Any], store: FakeObjectStore
) -> None:
    token = await token_of(app, ADMIN, "mcp:read")
    refused = (await _handoff(app, token, work_item="NOPE-1"))["result"]
    assert refused["isError"] is True and "not found" in refused["content"][0]["text"]
