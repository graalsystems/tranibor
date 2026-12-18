# SPDX-License-Identifier: Apache-2.0
"""The house assistant writes a recipe with tools and revises it (ADR 0334 §6, S102-07).

Each guard has its test. The assistant proposes a recipe only with the reads its discussion called, as the
person: a read it never called, or called in another discussion, is refused before any card, and so is a read
a column of its form takes its values from; a write is not asked for (calling it would propose a real write).
A change of script is the next version of the same artifact, carrying the new recipe, even when what it made
is byte for byte the same; the same recipe made again is no new version; a revision proposed with the values
the previous recipe ran with keeps the values the owner set in the form since, and one proposed with new
values takes them. The connector and its data are the broker tests' invented supplier.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
from tranibor_adapters.fakes.render_check import FakeRenderChecker

from .kits.ask_sources import SUPPLIER
from .kits.conversations import ME
from .kits.discussion_offers import _house, plugins  # noqa: F401
from .kits.make_jobs import (
    PAGE,
    QUESTION,
    SCRIPT,
    _conversation,
    _deliver,
    _job,
    _makes,
    _messages,
    _read_in_discussion,
    _revisions,
    checker,  # noqa: F401
    store,  # noqa: F401
)
from .kits.task_inputs import _actions, _call
from .kits.user_exchange import _calls, idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401
from .test_recipe_params import NEXT, PARAMETERS, VALUES
from .test_recipe_tools import READ, _ready

API = "/api/v1"
ORG = "/api/v1/orgs/northwind"
#: The supplier's second read, which the form's `kind` column takes its values from.
STOCK = f"{SUPPLIER}__stock"
WRITE = f"{SUPPLIER}__commander_poste"
TOOLS = [{"connector": SUPPLIER, "operations": ["suivi_commande", "commander_poste"]}]
#: The same page made by a changed script: a revision of the recipe, not of what it made.
REVISED = SCRIPT + "# leave out the lines of the excluded category\n"


async def _propose(conversation: str, **inputs: Any) -> str:
    return await _call(
        conversation, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, **inputs}}
    )


async def _turn(
    client: AsyncClient, upstream: Upstream, conversation: str, tool: str, **arguments: Any
) -> None:
    """One turn of the discussion in which the model calls `tool` as the person, then answers."""
    upstream.model.call(tool, arguments).say("Read.")
    turn = await client.post(f"{ME}/{conversation}/messages", json={"input": "Read it"})
    assert turn.status_code == 200, turn.text


async def test_a_recipe_names_only_the_reads_its_discussion_called_as_the_person(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conversation = await _ready(client, monkeypatch)
    patched = await client.patch(
        f"{ORG}/connectors/{SUPPLIER}/operations/commander_poste", json={"policy": "allowed"}
    )
    assert patched.status_code == 200, patched.text

    told = await _propose(conversation, tools=TOOLS)
    assert told.startswith("task not proposed") and READ in told and "call" in told, told
    assert WRITE not in told, "a write is not asked to have been called: that would propose a real write"
    assert await _actions(conversation) == [], "no card"

    # Read in another discussion of the same person: not this one's.
    other = await _conversation(client)
    source.received.clear()
    await _turn(client, upstream, other, READ, numero="42")
    assert len(_calls(source)) == 1, "the other discussion read the supplier"
    assert (await _propose(conversation, tools=TOOLS)).startswith("task not proposed")

    await _turn(client, upstream, conversation, READ, numero="42")
    assert len(_calls(source)) == 2, "this discussion read it, as the person"
    told = await _propose(conversation, tools=TOOLS)
    assert "NOTHING was started" in told, told

    # A column's values come from a read: that read too was called first.
    form = await _propose(conversation, tools=TOOLS, parameters=PARAMETERS, params=VALUES)
    assert form.startswith("task not proposed") and STOCK in form and READ not in form.split(":", 1)[1], form
    await _read_in_discussion(conversation, STOCK)
    assert "NOTHING was started" in await _propose(
        conversation, tools=TOOLS, parameters=PARAMETERS, params=VALUES
    )


async def _make(
    client: AsyncClient, conversation: str, script: str, params: dict[str, Any], *, attempt: int = 1
) -> None:
    """The person's make of `script` with the form and `params`; its job makes `week.html`, always the same
    page, and is delivered."""
    before = {i.id for i in await _makes()}
    started = await client.post(
        f"{ME}/{conversation}/jobs",
        json={
            "task": "make",
            "question": QUESTION,
            "script": script,
            "parameters": PARAMETERS,
            "params": params,
        },
    )
    assert started.status_code == 201, started.text
    (item,) = [i for i in await _makes() if i.id not in before]
    await _job(item.id, {"week.html": ("html", PAGE)}, attempt=attempt)
    await _deliver()
    await _deliver()


async def _versions(conversation: str) -> list[Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    head = (await _revisions(conversation))["week.html"].head_id
    async with session_scope(orgs="*") as session:
        rows = list(
            (
                await session.execute(
                    select(ArtifactRecord)
                    .where(ArtifactRecord.head_id == head)
                    .order_by(ArtifactRecord.version)
                )
            ).scalars()
        )
        for row in rows:
            session.expunge(row)
        return rows


async def test_a_changed_script_is_the_next_version_of_the_same_artifact_and_a_value_is_not(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    await _house(client)
    conversation = await _conversation(client)
    await _make(client, conversation, SCRIPT, VALUES)
    (first,) = await _versions(conversation)
    artifact = str(first.head_id)

    # The owner changes a value in the form: no make, no new version (S102-05's PUT).
    changed = await client.put(f"{API}/artifacts/{artifact}/recipe/params", json={"params": NEXT})
    assert changed.status_code == 200, changed.text
    assert [v.version for v in await _versions(conversation)] == [1]

    # The assistant revises the script, proposing the values it knew: the same page, a new version.
    await _make(client, conversation, REVISED, VALUES, attempt=2)
    versions = await _versions(conversation)
    assert [v.version for v in versions] == [1, 2], "a changed script is a new version, whatever it made"
    assert versions[1].digest == versions[0].digest and versions[1].head_id == first.head_id
    assert versions[1].recipe["script"] == REVISED and versions[0].recipe["script"] == SCRIPT
    form = await client.get(f"{API}/artifacts/{artifact}/recipe/params")
    assert form.json()["params"] == NEXT, (
        "the values the owner set are kept: the assistant did not change them"
    )
    assert form.json()["script_digest"] == versions[1].recipe["script_digest"]
    said = "\n".join(str(m.get("content")) for m in await _messages(conversation))
    assert "with no new make and no new version" in said, "the assistant is told how values change"

    # The same recipe made again: the same page is no new version.
    await _make(client, conversation, REVISED, VALUES, attempt=3)
    assert [v.version for v in await _versions(conversation)] == [1, 2]

    # A revision proposed with new values, confirmed by the person on its card: they are the current ones.
    fresh = {"since": "2026-12-15", "mapping": [{"category": "rail", "kind": "travel"}]}
    await _make(client, conversation, REVISED + "# rail only\n", fresh, attempt=4)
    assert [v.version for v in await _versions(conversation)] == [1, 2, 3]
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe/params")).json()["params"] == fresh


def test_revises_and_keeps_values_read_the_recipe_not_the_bytes() -> None:
    from tranibor_api.services.recipe_proposals import keeps_values, revises, same_recipe

    kept = {
        "script_digest": "sha256:" + __import__("hashlib").sha256(SCRIPT.encode()).hexdigest(),
        "tools": [{"connector": SUPPLIER, "operations": ["suivi_commande"]}],
        "parameters": PARAMETERS,
        "params": VALUES,
        "run_id": "run-1",
    }
    fields = {"script": SCRIPT, "tools": kept["tools"], "parameters": PARAMETERS, "params": VALUES}
    assert same_recipe(kept, SCRIPT, kept["tools"], PARAMETERS)
    assert not revises(kept, "run-2", fields), "the same recipe: no new version for the same content"
    assert not revises(kept, "run-1", {**fields, "script": REVISED}), "its own run wrote it"
    assert revises(kept, "run-2", {**fields, "script": REVISED})
    assert revises(kept, "run-2", {**fields, "tools": TOOLS}), "a change of tools is a revision"
    assert revises(kept, "run-2", {**fields, "parameters": None}), "a change of form is a revision"
    assert not revises(None, "run-2", fields)

    assert keeps_values(kept, NEXT, fields)
    assert not keeps_values(kept, NEXT, {**fields, "params": NEXT}), "new values were proposed and confirmed"
    assert not keeps_values(kept, None, fields), "the owner set none"
    assert not keeps_values(kept, {"mapping": []}, fields), "they no longer fit the form"
