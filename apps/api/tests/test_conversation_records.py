# SPDX-License-Identifier: Apache-2.0
"""Ask writes the records of a person's page with `write_records` (S97-09f, ADR 0314 §7).

The tool is offered only where the organisation turned `artifacts.records` on (`records_enabled`, which reads
the setting of (e) since S97-09j; here it is turned on as an administrator turns it on, in the
organisation's settings). It writes as the person through
`artifact_records.put_record`, so the routes' rules hold whatever the model asks: the collection's schema,
the person's role (a viewer writes no shared record), the version. A call writes all its records or none; a
change sets only the properties given. Its answer holds no record it was not given: a record enters the
discussion only through `read`, and that taints the discussion as a file of the person's does (ADR 0238 §5).
After a restricted read it writes no shared record.

The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`): a turn's session names the person, and the policies of
`artifact_records` let the tool write for them and no one else.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes import FakeObjectStore

from .agent_scopes_kit import as_user
from .kits.artifact_records import records_turned
from .kits.ask_sources import _ask_turn, _told
from .kits.conversations import ME, _record
from .kits.discussion_offers import ADMIN, MEMBER, _house, _offered, plugins  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

API = "/api/v1"
#: A word only a record holds, never given to the tool in the call that is answered.
KEPT = "OKAPIHERON"
STEPS: dict[str, Any] = {
    "name": "steps",
    "scope": "shared",
    "schema": {
        "type": "object",
        "properties": {"label": {"type": "string", "maxLength": 200}, "done": {"type": "boolean"}},
        "required": ["label"],
    },
}
NOTES: dict[str, Any] = {
    "name": "notes",
    "scope": "private",
    "schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
}
MANIFEST = json.dumps({"collections": [STEPS, NOTES]})
PAGE = {
    "name": "Board",
    "layout": "page",
    "content": (
        f'<!doctype html><title>Board</title><script type="application/tranibor-records+json">{MANIFEST}'
        '</script><main id="app"></main>'
    ),
}
LOADED = {
    "artifact": "Board",
    "collection": "steps",
    "records": [
        {"id": "s1", "data": {"label": KEPT, "done": False}},
        {"id": "s2", "data": {"label": "Switch the DNS"}},
    ],
}


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store
    from tranibor_api.services import artifact_records

    fake = FakeObjectStore()
    use_object_store(fake)
    artifact_records.WRITES._windows.clear()
    artifact_records._MANIFESTS.clear()
    yield fake
    use_object_store(None)
    artifact_records.WRITES._windows.clear()


@pytest.fixture
async def records_on(org: str) -> None:
    """`artifacts.records` turned on in the organisation's settings, as its administrator turns it on."""
    await records_turned(slug=org)


async def _again(
    client: AsyncClient, upstream: Upstream, conversation: str, *calls: tuple[str, dict[str, Any]]
) -> str:
    """Another turn of the discussion; what the last tool told the model."""
    script = upstream.model
    for tool, arguments in calls:
        script = script.call(tool, arguments)
    script.say("Done again.")
    said = await client.post(f"{ME}/{conversation}/messages", json={"input": "Go on"})
    assert said.status_code == 200, said.text
    return _told(upstream)[-1]


async def _artifact(client: AsyncClient, conversation: str) -> str:
    read = await client.get(f"{ME}/{conversation}")
    assert read.status_code == 200, read.text
    (artifact,) = next(m for m in read.json()["messages"] if m["role"] == "assistant")["artifacts"]
    return str(artifact["id"])


async def _records(client: AsyncClient, artifact: str, collection: str) -> dict[str, tuple[int, Any]]:
    listed = await client.get(f"{API}/artifacts/{artifact}/records/{collection}")
    assert listed.status_code == 200, listed.text
    return {item["id"]: (item["version"], item["data"]) for item in listed.json()["items"]}


async def _written() -> list[dict[str, Any]]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        found = await session.execute(
            select(AuditLog).where(AuditLog.action == "artifact.record.write").order_by(AuditLog.ts)
        )
        return [{"actor": row.actor_id, **(row.payload or {})} for row in found.scalars()]


async def _call(conversation: str, arguments: dict[str, Any], **context: Any) -> str:
    """`write_records` called in the discussion's own session, as a turn calls it; `context` is set first."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import name_the_user, session_scope
    from tranibor_api.services import conversation_documents

    owner = (await _record(conversation)).user_id
    async with session_scope(orgs=["northwind"]) as session:
        await name_the_user(session, owner)
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        if context:
            record.context = {**(record.context or {}), **context}
        return await conversation_documents.call(session, record, "write_records", arguments)


# ───────────────────────── where it is offered ─────────────────────────


async def test_write_records_is_offered_only_where_the_organisation_turned_records_on(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream
) -> None:
    """S97-09j: the organisation's own setting decides, read through `records_enabled_of`; nothing is
    stubbed. Off (the default): neither offered nor answered, and `write_artifact` says nothing of records.
    On: offered, `write_artifact` teaches the manifest and the page library, and a call writes. Off again:
    refused."""
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_documents

    def write_artifact_told(position: int) -> str:
        (_, sent) = upstream.model.requests[position]
        (tool,) = [t["function"] for t in sent["tools"] if t["function"]["name"] == "write_artifact"]
        return str(tool["description"])

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", PAGE))
    assert {"write_artifact", "edit_artifact"} <= _offered(upstream, 0)
    assert "write_records" not in _offered(upstream, 0), "the setting is off by default"
    assert "Records." not in write_artifact_told(0) and "tranibor-records" not in write_artifact_told(0)
    # Called all the same (a model that names a tool it was not given): refused, and nothing written.
    told = await _call(conversation, LOADED)
    assert told == "not written: this organisation has not turned an artifact's records on."
    artifact = await _artifact(client, conversation)
    assert await _records(client, artifact, "steps") == {}
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert conversation_documents.records_enabled(organisation) is False
        assert conversation_documents.records_enabled(None) is False

    await records_turned("on", slug=org)
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert conversation_documents.records_enabled(organisation) is True
    await _again(client, upstream, conversation)
    assert "write_records" in _offered(upstream, -1)
    assert "application/tranibor-records+json" in write_artifact_told(-1), "the manifest is taught"
    assert "/libs/records-" in write_artifact_told(-1) and "can('write',c)" in write_artifact_told(-1)
    told = await _call(conversation, LOADED)
    assert told.startswith("Wrote 2 records of `steps` in `Board`"), told
    assert set(await _records(client, artifact, "steps")) == {"s1", "s2"}

    await records_turned("off", slug=org)
    await _again(client, upstream, conversation)
    assert "write_records" not in _offered(upstream, -1)
    assert "Records." not in write_artifact_told(-1)
    told = await _call(conversation, {**LOADED, "records": [{"id": "s3", "data": {"label": "Check"}}]})
    assert told == "not written: this organisation has not turned an artifact's records on."
    assert set(await _records(client, artifact, "steps")) == {"s1", "s2"}, "what was kept is still read"


async def test_a_write_is_refused_by_the_records_themselves_while_the_setting_is_off(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S97-09j, defence in depth: were the tool's own check bypassed (here `records_enabled` is made to say
    yes while the organisation's setting is off), `artifact_records.put_record` refuses all the same, with
    `records_off`'s sentence, and nothing is written."""
    from tranibor_api.services import conversation_documents

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", PAGE))
    monkeypatch.setattr(conversation_documents, "records_enabled", lambda organisation: True)
    told = await _call(conversation, LOADED)
    assert told.startswith(
        "not written: record `s1`: this organisation has not turned an artifact's records on, so they"
    ), told
    assert told.endswith("Nothing was written."), told
    assert await _records(client, await _artifact(client, conversation), "steps") == {}


# ───────────────────────── written as the person ─────────────────────────


async def test_ask_loads_records_into_its_page_as_the_person_and_says_where_they_live(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, records_on: None
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", PAGE), ("write_records", LOADED))
    wrote, loaded = _told(upstream)
    assert wrote.startswith("Wrote `Board`, version 1."), wrote
    assert loaded.startswith("Wrote 2 records of `steps` in `Board`: 2 added, 0 changed."), loaded
    assert "kept with the artifact, not in its page" in loaded
    artifact = await _artifact(client, conversation)
    assert await _records(client, artifact, "steps") == {
        "s1": (1, {"label": KEPT, "done": False}),
        "s2": (1, {"label": "Switch the DNS"}),
    }
    record = await _record(conversation)
    written = await _written()
    assert [(w["actor"], w["record"], w["version"], w["created"]) for w in written] == [
        (record.user_id, "s1", 1, True),
        (record.user_id, "s2", 1, True),
    ]
    assert KEPT not in json.dumps(written), "the audit holds no data"
    read = await client.get(f"{ME}/{conversation}")
    steps = [m for m in read.json()["messages"] if m["role"] == "assistant"][-1]["steps"]
    assert [(s["label"], s["label_key"], s["state"]) for s in steps][-1] == (
        "Worked on the records of Board",
        "ask.step.write_records.done",
        "done",
    )
    assert not (record.context or {}).get("tainted_restricted"), "a write brings nothing into the discussion"


async def test_a_change_sets_only_the_properties_given_and_a_call_writes_all_its_records_or_none(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, records_on: None
) -> None:
    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", PAGE), ("write_records", LOADED))
    artifact = await _artifact(client, conversation)

    # One record of the two is refused: neither is written, and the model is told which and why.
    refused = await _again(
        client,
        upstream,
        conversation,
        (
            "write_records",
            {
                "artifact": "board",
                "collection": "steps",
                "records": [{"id": "s1", "data": {"done": True}}, {"id": "s2", "data": {"label": None}}],
            },
        ),
    )
    assert refused.startswith("FAILED (status 422)"), refused
    assert (
        "not written: record `s2`: the record is refused: `label` is required. Nothing was written."
        in refused
    )
    assert (await _records(client, artifact, "steps"))["s1"] == (1, {"label": KEPT, "done": False})

    # A change names what changes; the rest of the record is kept, and is not told back.
    changed = await _again(
        client,
        upstream,
        conversation,
        (
            "write_records",
            {"artifact": "Board", "collection": "steps", "records": [{"id": "s1", "data": {"done": True}}]},
        ),
    )
    assert changed.startswith("Wrote 1 records of `steps` in `Board`: 0 added, 1 changed."), changed
    assert KEPT not in changed, "the answer holds no record the call was not given"
    assert (await _records(client, artifact, "steps"))["s1"] == (2, {"label": KEPT, "done": True})

    # A record of a collection the page does not declare, or of no such artifact, is refused with a sentence.
    unknown = await _call(conversation, {**LOADED, "collection": "tickets"})
    assert (
        unknown == "not written: this artifact's page declares no collection `tickets`. Nothing was written."
    )
    nowhere = await _call(conversation, {**LOADED, "artifact": "Roadmap"})
    assert nowhere == (
        "not written: `Roadmap` is neither an artifact of this discussion nor one the person reads by that "
        "id. Nothing was written."
    )
    too_many = await _call(
        conversation,
        {**LOADED, "records": [{"id": f"r{n}", "data": {"label": "x"}} for n in range(51)]},
    )
    assert too_many.startswith("not written: a call writes at most 50 records"), too_many


async def test_a_viewer_writes_only_their_own_records_and_an_editor_the_shared_ones(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, records_on: None
) -> None:
    """ADR 0314 §3, through the tool: the person's role, whatever the model asks."""
    from .test_person_artifacts_sharing import _user_id

    await _house(client)
    owners, _ = await _ask_turn(client, upstream, ("write_artifact", PAGE))
    artifact = await _artifact(client, owners)
    member = await _user_id(MEMBER)
    shared = await client.post(
        f"{API}/artifacts/{artifact}/grants", json={"subject_type": "user", "subject": member}
    )
    assert shared.status_code == 201, shared.text

    await as_user(client, MEMBER)
    readers, _ = await _ask_turn(client, upstream)
    by_id = {**LOADED, "artifact": artifact}
    refused = await _call(readers, by_id)
    assert refused.startswith("not written: record `s1`: you read this artifact's shared records"), refused
    own = await _call(
        readers,
        {"artifact": artifact, "collection": "notes", "records": [{"id": "n1", "data": {"text": "mine"}}]},
    )
    assert own.startswith("Wrote 1 records of `notes`"), own
    assert await _records(client, artifact, "steps") == {}

    await as_user(client, ADMIN)
    raised = await client.post(
        f"{API}/artifacts/{artifact}/grants",
        json={"subject_type": "user", "subject": member, "role": "editor"},
    )
    assert raised.status_code in (200, 201), raised.text
    await as_user(client, MEMBER)
    written = await _call(readers, by_id)
    assert written.startswith("Wrote 2 records of `steps`"), written
    assert set(await _records(client, artifact, "steps")) == {"s1", "s2"}
    await as_user(client, ADMIN)
    assert await _records(client, artifact, "notes") == {}, "nobody reads another reader's private records"


# ───────────────────────── what enters the discussion ─────────────────────────


async def test_records_enter_the_discussion_only_when_read_and_then_taint_it_as_a_file_does(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, records_on: None
) -> None:
    from tranibor_api.services.conversation_web import FILE_REASON, is_tainted, read_restricted

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", PAGE), ("write_records", LOADED))
    assert not is_tainted(await _record(conversation))

    shown = await _again(
        client,
        upstream,
        conversation,
        ("write_records", {"artifact": "Board", "collection": "steps", "read": True}),
    )
    assert shown.startswith("2 records of `steps`:\n(What follows was typed by the artifact's readers"), shown
    assert f's1 (version 1): {{"done": false, "label": "{KEPT}"}}' in shown
    record = await _record(conversation)
    assert is_tainted(record) and (record.context or {}).get("tainted_by") == FILE_REASON
    assert not read_restricted(record), "a file's taint, not a restricted read"
    # A page the discussion writes from now on does not run, as after a file of the person's (ADR 0301 §2).
    rewritten = await _again(
        client, upstream, conversation, ("write_artifact", {**PAGE, "content": PAGE["content"] + "<p>v2</p>"})
    )
    assert "It does not run for them" in rewritten, rewritten


async def test_after_a_restricted_read_it_writes_no_shared_record(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, records_on: None
) -> None:
    """Every reader of the artifact reads its shared records: what a restricted read brought must not reach
    them (ADR 0114, ADR 0314 §6). The person's private records are theirs alone."""
    from tranibor_api.services.conversation_web import RESTRICTED_READ

    await _house(client)
    conversation, _ = await _ask_turn(client, upstream, ("write_artifact", PAGE))
    artifact = await _artifact(client, conversation)
    refused = await _call(conversation, LOADED, **{RESTRICTED_READ: True, "tainted_restricted": True})
    assert refused == (
        "not written: this discussion read restricted content, and every reader of `Board` reads its shared "
        "records. Nothing was written."
    )
    assert await _records(client, artifact, "steps") == {}
    own = await _call(
        conversation,
        {"artifact": "Board", "collection": "notes", "records": [{"id": "n1", "data": {"text": "t"}}]},
    )
    assert own.startswith("Wrote 1 records of `notes`"), own
