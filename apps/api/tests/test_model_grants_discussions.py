"""A discussion about a project uses the models granted to that project (S106-45, ADR 0384).

The discussion is held in its person's space, which is granted nothing; its project is its subject (ADR
0230). The list of models, the choice and the check before each turn admit a model granted to that project
for a person who may start a run there, and the project's data floor counts in the discussion's data class.
"""

# ruff: noqa: F811 - a fixture imported from another module is redefined by the parameter that names it

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_api.db.models import AgentSessionRecord, Membership, User
from tranibor_api.db.session import session_scope

from .egress_support import as_person
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_rights import _turn
from .kits.assistant_rights import _open as _open_installed
from .kits.conversations import ME, _open, _record, _say
from .kits.data_reach import DECLARED, agent, attest, floor, policy
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_assistant_cheaper_model import (
    CAP,
    CHEAP,
    NEAR,
    STANDARD,
    _answered_by,
    _month_at,
    _settings,
    reader,  # noqa: F401
)
from .test_model_grants_run import ELSEWHERE, HERE, _granted, other  # noqa: F401

GRANTED = "platform/strong"
ORG = "/api/v1/orgs/northwind"
DEV = "dev@northwind.dev"
READER = "reader@northwind.dev"


@pytest.fixture
async def dev(
    client: AsyncClient, project: dict[str, Any], other: dict[str, Any], upstream: Upstream
) -> AsyncIterator[AsyncClient]:
    """A contributor of both projects, signed in; `platform/strong` is granted to the first only."""
    await agent(client)
    await _granted(client, HERE, name=GRANTED)
    async with as_person(client, DEV, "contributor") as person:
        yield person


async def _about(email: str, subject: dict[str, Any] | None) -> str:
    scope = ("project", str(subject["id"])) if subject else ("organisation", None)
    return await _open("northwind", email, scope=scope)


async def _listed(person: AsyncClient, conversation: str) -> dict[str, dict[str, Any]]:
    answered = await person.get(f"{ME}/models", params={"conversation": conversation})
    assert answered.status_code == 200, answered.text
    return {m["name"]: m for m in answered.json()["items"]}


async def _choose(person: AsyncClient, conversation: str, model: str = GRANTED) -> Any:
    return await person.patch(f"{ME}/{conversation}", json={"model": model})


async def _set(conversation: str, **values: Any) -> None:
    async with session_scope(orgs="*") as session:
        record = await session.get_one(AgentSessionRecord, conversation)
        for name, value in values.items():
            setattr(record, name, value)


async def _demote(email: str, role: str) -> None:
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        for row in (await session.execute(select(Membership).where(Membership.user_id == user.id))).scalars():
            row.role = role


async def _enable(client: AsyncClient) -> None:
    entries = (await client.get(f"{ORG}/models")).json()["entries"]
    entry = next(e for e in entries if e["model_name"] == GRANTED)
    done = await client.patch(f"{ORG}/models/{entry['id']}", json={"enabled": True, "granted_projects": []})
    assert done.status_code == 200, done.text


async def _refused(person: AsyncClient, conversation: str, upstream: Upstream) -> None:
    """The next turn is refused for its model, before any key."""
    keys = len(upstream.gateway.keys)
    turn = await _say(person, conversation, "And now?")
    assert turn.status_code == 422 and "model_not_choosable" in turn.text, turn.text
    assert len(upstream.gateway.keys) == keys


async def _answered(person: AsyncClient, conversation: str, upstream: Upstream) -> None:
    upstream.model.say("Three.")
    turn = await _say(person, conversation, "How many?")
    assert turn.status_code == 200, turn.text


async def test_the_model_is_offered_chosen_and_called_in_a_discussion_about_its_project(
    dev: AsyncClient, project: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _about(DEV, project)
    assert GRANTED in await _listed(dev, conversation)
    chosen = await _choose(dev, conversation)
    assert chosen.status_code == 200, chosen.text
    await _answered(dev, conversation, upstream)


@pytest.mark.parametrize("case", ["no subject", "another project", "a reader of the project"])
async def test_the_model_is_refused_elsewhere(
    case: str,
    client: AsyncClient,
    dev: AsyncClient,
    project: dict[str, Any],
    other: dict[str, Any],
    upstream: Upstream,
) -> None:
    async with as_person(client, READER, "viewer") as reader:
        person, email, subject = {
            "no subject": (dev, DEV, None),
            "another project": (dev, DEV, other),
            "a reader of the project": (reader, READER, project),
        }[case]
        # The control: what is refused below is offered to a contributor, about the project of the grant.
        assert GRANTED in await _listed(dev, await _about(DEV, project))
        conversation = await _about(email, subject)
        assert GRANTED not in await _listed(person, conversation)
        chosen = await _choose(person, conversation)
        assert chosen.status_code == 422 and "model_not_choosable" in chosen.text, chosen.text
        # Chosen all the same (the column written): the check before the turn refuses it too.
        await _set(conversation, model_choice=GRANTED, model=GRANTED)
        await _refused(person, conversation, upstream)


@pytest.mark.parametrize("gone", ["the grant", "the subject", "the right"])
async def test_the_next_turn_is_refused_once_what_admitted_the_model_is_gone(
    gone: str,
    client: AsyncClient,
    dev: AsyncClient,
    project: dict[str, Any],
    other: dict[str, Any],
    upstream: Upstream,
) -> None:
    conversation = await _about(DEV, project)
    assert (await _choose(dev, conversation)).status_code == 200
    await _answered(dev, conversation, upstream)
    if gone == "the grant":
        await _granted(client, name=GRANTED)
    elif gone == "the subject":
        await _set(conversation, scope_ref=other["id"])
    else:
        await _demote(DEV, "viewer")
    await _refused(dev, conversation, upstream)


@pytest.mark.parametrize("gone", ["the grant", "the subject"])
async def test_the_versions_own_model_admitted_by_a_grant_is_checked_at_every_turn(
    gone: str,
    client: AsyncClient,
    dev: AsyncClient,
    project: dict[str, Any],
    other: dict[str, Any],
    upstream: Upstream,
) -> None:
    """A version that names its model: enabled when the discussion opens, then left to the grant alone."""
    await _enable(client)
    spec = {"instructions": "x", "model": GRANTED, "runtime": {"kind": "prompt"}}
    created = await client.post(f"{ORG}/agents", json={"slug": "named", "display_name": "n", "spec": spec})
    assert created.status_code == 201, created.text
    conversation = await _open("northwind", DEV, "named", scope=("project", str(project["id"])))
    await _granted(client, HERE, name=GRANTED)
    listed = await _listed(dev, conversation)
    assert listed[GRANTED]["default"] is True
    await _answered(dev, conversation, upstream)
    if gone == "the grant":
        await _granted(client, name=GRANTED)
    else:
        await _set(conversation, scope_ref=other["id"])
    await _refused(dev, conversation, upstream)


async def test_the_subjects_data_floor_counts_in_the_discussions_class(
    client: AsyncClient, dev: AsyncClient, project: dict[str, Any], upstream: Upstream
) -> None:
    """The space's floor is the organisation's default; the project the discussion is about is `secret`."""
    name = "platform/cheap"
    await attest(name, DECLARED)  # fit for `internal`, not for `secret`
    about, everything = await _about(DEV, project), await _about(DEV, None)
    await floor(client, project, "secret")
    await policy(client, "enforce")
    said = "required by the project's minimum data class"
    assert (await _listed(dev, everything))[name]["allowed"] is True
    listed = (await _listed(dev, about))[name]
    assert listed["allowed"] is False and said in listed["refusal"], listed
    refused = await _choose(dev, about, name)
    assert refused.status_code == 422 and said in refused.text, refused.text
    assert (await _choose(dev, everything, name)).status_code == 200
    await _set(about, model_choice=name, model=name)
    keys = len(upstream.gateway.keys)
    turn = await _say(dev, about, "And now?")
    assert turn.status_code == 422 and said in turn.text, turn.text
    assert len(upstream.gateway.keys) == keys


async def _near_the_cap(
    client: AsyncClient, person: AsyncClient, project: dict[str, Any], *grants: str
) -> str:
    """A discussion of the installed assistant about `project`, its month at the share that reduces, the
    organisation's cheap model not enabled and granted to `grants`."""
    await _settings(client)
    await _granted(client, *grants, name=CHEAP)
    conversation = await _open_installed(person)
    await _set(conversation, scope_kind="project", scope_ref=str(project["id"]))
    await _month_at(NEAR * CAP)
    return conversation


@pytest.mark.parametrize("case", ["nothing granted", "a person who may not start a run there"])
async def test_the_reduction_does_not_use_a_cheap_model_the_discussion_is_not_granted(
    case: str, client: AsyncClient, project: dict[str, Any], reader: Any, upstream: Upstream
) -> None:
    """ADR 0389: a cheap model that is not admitted leaves the discussion on its own."""
    grants = () if case == "nothing granted" else (HERE,)
    conversation = await _near_the_cap(client, reader, project, *grants)
    if grants:
        await _demote("reader@northwind.dev", "viewer")
    assert await _answered_by(reader, conversation, upstream) == STANDARD
    assert (await _record(conversation)).reduced_from is None


@pytest.mark.parametrize("effort", [None, "high"])
async def test_the_reduction_uses_a_cheap_model_granted_to_the_subject_project(
    effort: str | None, client: AsyncClient, project: dict[str, Any], reader: Any, upstream: Upstream
) -> None:
    conversation = await _near_the_cap(client, reader, project, HERE)
    if effort:
        changed = await reader.patch(f"{ME}/{conversation}", json={"effort": effort})
        assert changed.status_code == 200, changed.text
    assert await _answered_by(reader, conversation, upstream) == CHEAP
    assert (await _record(conversation)).reduced_from == STANDARD
    # The grant gone, the next turn is the discussion's own model again, not a refusal.
    await _granted(client, name=CHEAP)
    answered = await _turn(reader, conversation)
    assert answered.status_code == 200, answered.text
    assert answered.json()["model"] == STANDARD


async def test_a_granted_model_answers_with_an_effort(
    dev: AsyncClient, project: dict[str, Any], upstream: Upstream
) -> None:
    """The effort is shaped for the model called (ADR 0255): resolved with the discussion's grants too."""
    conversation = await _about(DEV, project)
    assert (await _choose(dev, conversation)).status_code == 200
    changed = await dev.patch(f"{ME}/{conversation}", json={"effort": "high"})
    assert changed.status_code == 200, changed.text
    await _answered(dev, conversation, upstream)
