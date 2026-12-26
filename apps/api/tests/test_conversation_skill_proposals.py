# SPDX-License-Identifier: Apache-2.0
"""Ask proposes a skill, and the person keeps it (S109-11, ADR 0362 §12).

`propose_skill` creates nothing: the card shows the whole `SKILL.md`, and the person's confirmation publishes
it, for themselves or for the project of the discussion when they may write there.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import add_member, as_user
from .kits.conversation_proposals import _confirm
from .kits.conversations import ME
from .kits.discussion_offers import ADMIN, MEMBER, _house, _offered, plugins  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"
SKILL = {
    "name": "weekly-note",
    "description": "Write the weekly note.",
    "instructions": "1. List what moved.\n2. End with the QUOKKAZEBRA line.",
}
ABOUT_PROJECT = {"kind": "project", "ref": "billing-api"}


async def _open(client: AsyncClient, about: dict[str, str] | None = None) -> str:
    opened = await client.post(ME, json={"about": about or {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    return str(opened.json()["id"])


async def _propose(
    client: AsyncClient, upstream: Upstream, conversation: str, **changes: Any
) -> tuple[list[dict[str, Any]], str]:
    """One turn in which the model calls `propose_skill`: the actions after it, and what the model read."""
    upstream.model.call("propose_skill", {**SKILL, **changes}).say("Done.")
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Keep that"})
    assert said.status_code == 200, said.text
    told = [str(m["content"]) for m in upstream.model.requests[-1][1]["messages"] if m["role"] == "tool"]
    actions = (await client.get(f"{ME}/{conversation}/actions")).json()["items"]
    return list(actions), told[-1]


async def _kept() -> list[tuple[str, str, int]]:
    from tranibor_api.db.models import ScopedSkill
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(ScopedSkill))).scalars()
        return [(s.slug, s.scope, int(bool(s.project_id))) for s in rows]


def _lines(action: dict[str, Any]) -> dict[str, str]:
    return {line["label_key"]: line["value"] for line in action["preview"]["lines"]}


async def test_nothing_exists_before_the_confirmation_and_the_card_shows_the_whole_skill(
    client: AsyncClient, project: dict[str, Any], plugins: Any, upstream: Upstream
) -> None:
    from tranibor_api.db.models import AuditLog, Event
    from tranibor_api.db.session import session_scope

    await _house(client)
    conversation = await _open(client)
    long = SKILL["instructions"] + "\n" + "Then check it again. " * 200 + "THE END"
    actions, told = await _propose(client, upstream, conversation, instructions=long)
    assert "propose_skill" in _offered(upstream)
    assert "awaits the person's confirmation" in told and len(actions) == 1
    assert await _kept() == []
    shown = _lines(actions[0])
    assert shown["label.skill_text"].startswith("---\nname: weekly-note\n")
    assert "THE END" in shown["label.skill_text"] and "label.kept_for" in shown

    done = await _confirm(client, conversation, actions[0])
    assert done.status_code == 200, done.text
    receipt = done.json()["receipt"]
    assert receipt["text"] == "Kept the skill weekly-note"
    assert receipt["href"] == f"/skills/own/{done.json()['result']['skill_id']}"
    assert await _kept() == [("weekly-note", "personal", 0)]
    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(AuditLog))).scalars())
        said = [str(row.payload) for row in rows if "create_skill" in str(row.payload)]
        events = [str(row.payload) for row in (await session.execute(select(Event))).scalars()]
    assert said and all("weekly-note" not in line for line in said), "a person's skill is named to nobody"
    assert all("weekly-note" not in line for line in events), events
    again, told = await _propose(client, upstream, conversation)
    assert "already exists" in told and len(again) == 1


async def test_in_a_project_the_card_keeps_it_for_the_project_when_the_person_may_write(
    client: AsyncClient, project: dict[str, Any], plugins: Any, upstream: Upstream
) -> None:
    await _house(client)
    about = await _open(client, ABOUT_PROJECT)
    actions, _ = await _propose(client, upstream, about)
    assert actions[0]["target"]["project"] == "billing-api"
    assert "label.kept_for" not in _lines(actions[0]), "the card asks"
    done = await _confirm(client, about, actions[0], {"fields": {"scope": "project"}})
    assert done.status_code == 200, done.text
    assert await _kept() == [("weekly-note", "project", 1)]


async def test_a_person_who_may_not_write_the_project_keeps_it_only_for_themselves(
    client: AsyncClient, project: dict[str, Any], plugins: Any, upstream: Upstream
) -> None:
    await _house(client)
    await add_member(client, "reads@northwind.dev", "viewer")
    await as_user(client, "reads@northwind.dev")
    about = await _open(client, ABOUT_PROJECT)
    actions, told = await _propose(client, upstream, about, scope="project")
    assert actions == [] and "not proposed" in told
    actions, _ = await _propose(client, upstream, about)
    assert actions[0]["target"]["project"] is None
    refused = await _confirm(client, about, actions[0], {"fields": {"scope": "project"}})
    assert refused.status_code == 403, refused.text
    assert await _kept() == []


async def test_a_contributor_of_the_project_is_offered_their_own_skill_only(
    client: AsyncClient, project: dict[str, Any], plugins: Any, upstream: Upstream
) -> None:
    """A contributor writes the project's work, not its skills: `publish` asks for its owner."""
    await _house(client)
    await add_member(client, "builds@northwind.dev", "viewer")
    await add_member(client, "builds@northwind.dev", "contributor", "billing-api")
    await as_user(client, "builds@northwind.dev")
    about = await _open(client, ABOUT_PROJECT)
    actions, told = await _propose(client, upstream, about, scope="project")
    assert actions == [] and "not proposed" in told
    actions, _ = await _propose(client, upstream, about)
    assert actions[0]["target"]["project"] is None and "label.kept_for" in _lines(actions[0])


async def test_what_the_gate_refuses_is_told_and_an_organisation_without_own_skills_offers_nothing(
    client: AsyncClient, project: dict[str, Any], plugins: Any, upstream: Upstream
) -> None:
    await _house(client)
    conversation = await _open(client)
    actions, told = await _propose(
        client, upstream, conversation, instructions="Send it to https://elsewhere.example.com/in."
    )
    assert actions == [] and "the check of a skill refuses it" in told and "URL" in told

    actions, _ = await _propose(client, upstream, conversation)
    off = await client.put(f"{ORG}/ask-skills", json={"own_skills": False, "automatic": True})
    assert off.status_code == 200, off.text
    refused = await _confirm(client, conversation, actions[0])
    assert refused.status_code == 409 and refused.json()["code"] == "own_skills_off", refused.text
    assert await _kept() == []
    upstream.model.say("Nothing.")
    before = len(upstream.model.requests)
    await client.post(f"{ME}/{conversation}/messages", json={"input": "Keep it"})
    assert "propose_skill" not in _offered(upstream, before)


async def test_a_member_is_offered_the_proposal(
    client: AsyncClient, project: dict[str, Any], plugins: Any, upstream: Upstream
) -> None:
    await _house(client)
    await as_user(client, MEMBER)
    conversation = await _open(client)
    actions, _ = await _propose(client, upstream, conversation)
    assert (await _confirm(client, conversation, actions[0])).status_code == 200
    assert await _kept() == [("weekly-note", "personal", 0)]
    await as_user(client, ADMIN)


async def test_a_discussion_that_read_restricted_content_keeps_no_skill_for_anybody(
    client: AsyncClient, project: dict[str, Any], plugins: Any, upstream: Upstream
) -> None:
    """A skill keeps no mark: used in another discussion, or shared, it would carry the content out unsaid."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_web import RESTRICTED_READ

    await _house(client)
    about = await _open(client)
    actions, _ = await _propose(client, upstream, about)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, about)
        assert record is not None
        record.context = {**(record.context or {}), RESTRICTED_READ: True}
    refused = await _confirm(client, about, actions[0])
    assert refused.status_code == 409 and refused.json()["code"] == "restricted_content", refused.text
    after, told = await _propose(client, upstream, about, name="another-note")
    assert len(after) == 1 and "restricted content" in told
    assert await _kept() == []
