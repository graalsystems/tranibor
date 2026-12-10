# SPDX-License-Identifier: Apache-2.0
"""An operation narrowed for ONE installed assistant (OR-1210, ADR 0281; owner decision, 2026-12-10).

The rule of a connector's operation (`allowed`, `approval`, `forbidden`) is the connector's, shared by every
agent and assistant using it. Those who bind an installation's needs may also switch operations of a bound
need off for that installation only (`setAssistantNeedOperations`): a restriction, never a widening. These
tests drive the investment-assistant fixture through the API and the conversation path:

- the API saves the list, refuses an operation the need does not declare, an unbound need, and a person who
  does not manage the installation; the person's Sources tab reads the operation as unavailable and off;
- a discussion of THAT installation is not offered the operation (the model never sees the tool), while
  another installation bound to the same connector, and a plain agent naming the connector, still reach it;
- a task's read of a switched-off operation is refused;
- the connector's rule still wins: an operation it forbids stays out whatever the list says, and switching
  it off here only stops the readiness from counting it as missing.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .kits.assistant_genericity import AUDIENCE
from .kits.assistant_install import ORG, _bind, _install, offline  # noqa: F401
from .kits.assistant_rights import ME, _as
from .kits.assistant_rights import OPEN as OPEN_INVESTMENT
from .kits.discussion_offers import ADMIN, READER, _investment, _offered, sources  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

SLUG = "investment-assistant"
OTHER = "second-desk"
OPERATIONS = f"{ORG}/assistants/{SLUG}/bindings/market_data/operations"
#: A task step's agent naming the need, as the installation's agent does.
SPEC = {"mcp_servers": [{"connector": "market_data", "tools": ["*"]}]}


async def _switch_off(client: AsyncClient, *operations: str, slug: str = SLUG) -> Any:
    return await client.put(
        f"{ORG}/assistants/{slug}/bindings/market_data/operations", json={"disabled": list(operations)}
    )


def _binding(assistant: dict[str, Any], need: str) -> dict[str, Any]:
    return next(b for b in assistant["bindings"] if b["need"] == need)


async def _need_tools(slug: str) -> set[str]:
    """The `<need>__<operation>` read tools a task step of the installation `slug` is offered in the team
    project, as `agent_reach.tool_reach` asks for them (the `_reached_needs` a discussion goes through)."""
    from tranibor_api.db.models import AssistantInstallation, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_needs import task_need_tools

    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(AssistantInstallation).where(AssistantInstallation.slug == slug))
        ).scalar_one()
        project = (await session.execute(select(Project).where(Project.slug == "billing-api"))).scalar_one()
        _, tools = await task_need_tools(session, row.id, SPEC, project)
        return set(tools)


async def _plain_agent_tools() -> set[str]:
    """What an agent naming the `markets` connector itself reaches in the team project: no installation."""
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.broker import tools_of_selection

    async with session_scope(orgs="*") as session:
        project = (await session.execute(select(Project).where(Project.slug == "billing-api"))).scalar_one()
        found = await tools_of_selection(session, {"markets": {"*"}}, project)
        return {t.operation.name for t in found.values()}


async def _my_operations(app: Any, email: str) -> dict[str, dict[str, Any]]:
    person = await _as(app, email)
    mine = await person.get(f"{ME}/assistants")
    assert mine.status_code == 200, mine.text
    (assistant,) = [a for a in mine.json()["items"] if a["slug"] == SLUG]
    (need,) = [n for n in assistant["needs"] if n["need"] == "market_data"]
    return {o["name"]: o for o in need["operations"]}


async def test_an_administrator_switches_operations_off_for_one_installation_and_its_sources_say_so(
    client: AsyncClient, org: str, app: Any, project: dict[str, Any], offline: Path, sources: Any
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    await _investment(client, selected=False)
    saved = await _switch_off(client, "get_history", "get_history")
    assert saved.status_code == 200, saved.text
    assert _binding(saved.json(), "market_data")["disabled_operations"] == ["get_history"]
    assert _binding(saved.json(), "news")["disabled_operations"] == []
    assert saved.json()["status"] == "ready", "a switched-off operation is not a missing one"

    # Restriction only, on what the need declares: an operation of another need, or none at all, is refused.
    for unknown in (["place_order"], ["get_history", "delete_everything"]):
        refused = await _switch_off(client, *unknown)
        assert refused.status_code == 422, refused.text
        assert "does not use" in refused.text
    unbound = await client.put(
        f"{ORG}/assistants/{SLUG}/bindings/brokerage/operations", json={"disabled": ["list_positions"]}
    )
    assert unbound.status_code == 422 and "not bound" in unbound.text, unbound.text
    missing = await client.put(
        f"{ORG}/assistants/{SLUG}/bindings/no_such_need/operations", json={"disabled": []}
    )
    assert missing.status_code == 404, missing.text
    still = await client.get(f"{ORG}/assistants/{SLUG}")
    assert _binding(still.json(), "market_data")["disabled_operations"] == ["get_history"], "nothing changed"

    # The same permission that binds a need: a member of the audience who does not manage it is refused.
    reader = await _as(app, READER)
    forbidden = await reader.put(OPERATIONS, json={"disabled": []})
    assert forbidden.status_code == 403, forbidden.text

    # The person's Sources tab: off for this assistant, so not callable; the rest as the connector rules.
    operations = await _my_operations(app, READER)
    assert (operations["get_history"]["available"], operations["get_history"]["disabled"]) == (False, True)
    assert (operations["get_quote"]["available"], operations["get_quote"]["disabled"]) == (True, False)

    async with session_scope(orgs="*") as session:
        (line,) = (
            (await session.execute(select(AuditLog).where(AuditLog.action == "assistant.operations")))
            .scalars()
            .all()
        )
        assert line.target_id == SLUG
        assert line.payload.get("disabled") == ["get_history"]


async def test_a_switched_off_operation_is_never_offered_to_this_assistant_s_discussion(
    client: AsyncClient, org: str, app: Any, offline: Path, upstream: Upstream, sources: Any
) -> None:
    await _investment(client, selected=False)
    assert (await _switch_off(client, "get_history")).status_code == 200

    reader = await _as(app, READER)
    opened = await reader.post(OPEN_INVESTMENT, json={})
    assert opened.status_code == 201, opened.text
    upstream.model.say("Noted.")
    turn = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "Hello"})
    assert turn.status_code == 200, turn.text
    offered = _offered(upstream)
    assert "market_data__get_history" not in offered, "the model is never given a switched-off operation"
    kept = {"market_data__get_quote", "market_data__lookup_instrument", "news__search_news"}
    assert kept <= offered, offered

    # Switched back on (an empty list): the next turn is offered it again, as the connector's rule allows.
    await _as(app, ADMIN)
    assert (await _switch_off(client)).status_code == 200
    upstream.model.say("Noted again.")
    again = await reader.post(f"{ME}/conversations/{opened.json()['id']}/messages", json={"input": "Again"})
    assert again.status_code == 200, again.text
    assert "market_data__get_history" in _offered(upstream, len(upstream.model.requests) - 1)


async def test_another_installation_and_a_plain_agent_keep_the_operation_on_the_same_connector(
    client: AsyncClient, org: str, app: Any, project: dict[str, Any], offline: Path, sources: Any
) -> None:
    from tranibor_api.db.models import AssistantInstallation
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_tasks import read_operation

    await _investment(client, selected=False)
    other = await _install(client, slug=OTHER, audience_groups=[AUDIENCE])
    assert other.status_code == 201, other.text
    await _bind(client, "news", "news-feed", slug=OTHER)
    assert (await _bind(client, "market_data", "markets", slug=OTHER)).json()["status"] == "ready"

    assert (await _switch_off(client, "get_history")).status_code == 200
    narrowed = await _need_tools(SLUG)
    assert "market_data__get_history" not in narrowed and "market_data__get_quote" in narrowed, narrowed
    # The same connector, bound by another installation, and named by a plain agent: unaffected.
    assert {"market_data__get_history", "market_data__get_quote"} <= await _need_tools(OTHER)
    assert "get_history" in await _plain_agent_tools()

    # A task's own read of the operation (a poll's) is refused for this installation, never called.
    async with session_scope(orgs="*") as session:
        row = (
            await session.execute(select(AssistantInstallation).where(AssistantInstallation.slug == SLUG))
        ).scalar_one()
        with pytest.raises(ValueError, match="switched off for this assistant"):
            await read_operation(session, row, "market_data__get_history", {})
    assert not any(name == "get_history" for name, _ in sources.calls), "nothing reached the source"


async def test_the_connector_s_rule_wins_over_an_operation_left_on_for_the_installation(
    client: AsyncClient, org: str, app: Any, project: dict[str, Any], offline: Path, sources: Any
) -> None:
    await _investment(client, selected=False)
    closed = await client.patch(
        f"{ORG}/connectors/markets/operations/get_quote", json={"policy": "forbidden"}
    )
    assert closed.status_code == 200, closed.text

    # Nothing is switched off here (every operation "on" for the installation): the connector's rule holds.
    assert (await _switch_off(client)).status_code == 200
    tools = await _need_tools(SLUG)
    assert "market_data__get_quote" not in tools and "market_data__get_history" in tools, tools
    operations = await _my_operations(app, READER)
    assert (operations["get_quote"]["available"], operations["get_quote"]["disabled"]) == (False, False)
    await _as(app, ADMIN)
    readiness = (await client.get(f"{ORG}/assistants/{SLUG}/readiness")).json()
    assert [(i["kind"], i["need"]) for i in readiness["items"]] == [("need_closed", "market_data")]

    # Switching it off for this installation re-opens nothing; it only stops counting it as missing.
    saved = await _switch_off(client, "get_quote")
    assert saved.status_code == 200 and saved.json()["status"] == "ready", saved.text
    assert "market_data__get_quote" not in await _need_tools(SLUG)
