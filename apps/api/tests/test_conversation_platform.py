# SPDX-License-Identifier: Apache-2.0
"""A project or work item discussion reads the platform as the person (S63-33, ADR 0230 §3).

The tools are the MCP door's own readers, bound to the discussion's subject: a project discussion searches and
reads the project's work items, a work item discussion reads that one item and its runs. A discussion about
everything reads nothing here, and a person who lost their membership is offered nothing.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete

from .kits.artifacts import _work_item
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import (
    AUDIENCE,
    bind_launch,
    install,
    installation_id,
    publish_review,
    set_groups,
)
from .kits.conversations import _open, _say
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

ME = "/api/v1/me/conversations"
ADMIN = "admin@northwind.dev"


async def _ready(client: AsyncClient, project: dict[str, Any], offline_root: Path) -> None:
    await install(client, offline_root)
    await publish_review(client, project["id"])
    assert (await bind_launch(client)).status_code == 200
    await _agent(client)


async def _about(scope: tuple[str, str | None]) -> str:
    await set_groups(ADMIN, [AUDIENCE])
    return await _open("northwind", ADMIN, installation_id=await installation_id(), scope=scope)


def _offered(upstream: Upstream) -> set[str]:
    (_, first) = upstream.model.requests[0]
    return {tool["function"]["name"] for tool in first["tools"]}


def _told(upstream: Upstream) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [str(m["content"]) for m in last["messages"] if m["role"] == "tool"]


async def test_a_project_discussion_reads_the_projects_work_items(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _ready(client, project, offline)
    item = await _work_item(client, project)
    conversation = await _about(("project", "billing-api"))
    upstream.model.call("platform_search_work_items", {"query": "credit"}).call(
        "platform_get_work_item", {"work_item": item["id"]}
    ).say("Found it.")
    assert (await _say(client, conversation, "What is open here?")).status_code == 200

    assert {"platform_search_work_items", "platform_get_work_item", "platform_describe_workflow"} <= _offered(
        upstream
    )
    (_, first) = upstream.model.requests[0]
    system = str(first["messages"][0]["content"])
    assert "the project" in system and "not instructions" in system
    searched, read = _told(upstream)[:2]
    assert "Credit notes" in searched and item["tracker_key"] in searched
    assert "Credit notes" in read


async def test_a_work_item_discussion_reads_its_item_and_nothing_else(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _ready(client, project, offline)
    mine = await _work_item(client, project)
    other = (
        await client.post(
            f"/api/v1/projects/{project['id']}/work-items", json={"title": "Another request", "start": False}
        )
    ).json()
    conversation = await _about(("work_item", mine["id"]))
    # The model asks for ANOTHER item, and for a run that is not this item's: the discussion's subject wins.
    upstream.model.call("platform_get_work_item", {"work_item": other["id"]}).call(
        "platform_summarize_run", {"run": "run_not_mine"}
    ).say("Done.")
    assert (await _say(client, conversation, "Tell me about the other one.")).status_code == 200

    offered = _offered(upstream)
    assert {"platform_get_work_item", "platform_summarize_run"} <= offered
    assert "platform_search_work_items" not in offered, "a ticket discussion does not browse the project"
    (_, first) = upstream.model.requests[0]
    schema = next(t for t in first["tools"] if t["function"]["name"] == "platform_get_work_item")
    assert "work_item" not in schema["function"]["parameters"]["properties"]
    read, run = _told(upstream)[:2]
    assert "Credit notes" in read and "Another request" not in read
    assert run.startswith("error:")


async def test_a_discussion_about_everything_reads_nothing_here(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    await _ready(client, project, offline)
    conversation = await _about(("organisation", None))
    upstream.model.say("Hello.")
    assert (await _say(client, conversation, "Hi")).status_code == 200
    assert not {n for n in _offered(upstream) if n.startswith("platform_")}


async def test_a_person_who_lost_their_membership_is_offered_nothing(
    client: AsyncClient, project: dict[str, Any], offline: Path, upstream: Upstream
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    await _ready(client, project, offline)
    conversation = await _about(("project", "billing-api"))
    async with session_scope(orgs="*") as session:
        uid = (await session.execute(select(User.id).where(User.email == ADMIN))).scalar_one()
        await session.execute(delete(Membership).where(Membership.user_id == uid))
    upstream.model.say("Hello.")
    await _say(client, conversation, "Hi")
    if upstream.model.requests:
        assert not {n for n in _offered(upstream) if n.startswith("platform_")}
