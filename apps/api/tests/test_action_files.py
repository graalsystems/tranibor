"""An approved call carries a file of its work item (ADR 0395 point 5, S112-61): the approver reads what
will leave, the content is read at the delivery, checked, sent, and written nowhere.

What the `ActionWorkflow` records is in `apps/orchestrator/tests/test_action_files_history.py`.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

import base64
import json
import logging
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import structlog
from httpx import AsyncClient
from sqlalchemy import select, update
from temporalio.exceptions import ApplicationError
from tranibor_adapters.errors import AdapterError
from tranibor_adapters.fakes.mcp import FakeMcpServer

from .kits.action_files import (  # noqa: F401 - `post` is a fixture
    CONNECTOR,
    MARKER,
    PDF,
    action_spec,
    add_file,
    declare_post,
    every_row,
    post,
    traces,
)


async def _item(client: AsyncClient, pid: str, title: str = "A quote") -> str:
    created = await client.post(f"/api/v1/projects/{pid}/work-items", json={"title": title})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


async def _scene(client: AsyncClient, pid: str, **post_: Any) -> str:
    """The server, and a work item whose output `quote` is the PDF."""
    await declare_post(pid, **post_)
    item = await _item(client, pid)
    await add_file(item, "quote")
    return item


async def _propose(pid: str, item_id: str, spec: dict[str, Any] | None = None, **how: Any) -> dict[str, Any]:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition

    async with session_scope() as session:
        project, item = await session.get(Project, pid), await session.get(WorkItem, item_id)
        assert project is not None and item is not None
        said = {"transition": "t-send", "attempt": 1, "workflow_id": "wi-x", **how}
        action = await propose_for_transition(session, project, item, spec or action_spec(), **said)
        return {
            "id": action.id,
            "status": action.status,
            "effects": action.effects,
            "justification": action.justification,
        }


async def _approve(client: AsyncClient, pid: str, action_id: str) -> None:
    answer = await client.post(
        f"/api/v1/projects/{pid}/actions/{action_id}/decision", json={"decision": "approve"}
    )
    assert answer.status_code == 200, answer.text


async def _approved(client: AsyncClient, pid: str, item_id: str, spec: Any = None) -> str:
    action = await _propose(pid, item_id, spec)
    assert action["status"] == "pending_approval"
    await _approve(client, pid, action["id"])
    return str(action["id"])


async def _play(action_id: str) -> dict[str, Any]:
    from tranibor_orchestrator.activities.actions import execute_effect

    return await execute_effect({"action_id": action_id, "position": 0})


async def _refused(action_id: str, said: str) -> str:
    with pytest.raises(ApplicationError, match=said) as refused:
        await _play(action_id)
    return str(refused.value)


async def test_the_approver_reads_the_file_and_the_server_receives_its_bytes(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api.services.artifacts import artifact_digest

    pid = project["id"]
    item = await _scene(client, pid)
    await add_file(item, "annex", b"an annex", media_type="text/plain")
    spec = action_spec(
        {"to": "lea@acme.test", "attachment": {"artifact": "quote"}, "others": [{"artifact": "annex"}]}
    )
    action_id = await _approved(client, pid, item, spec)

    read = (await client.get(f"/api/v1/projects/{pid}/actions/{action_id}")).json()
    reference = {
        "artifact": "quote",
        "version": 1,
        "digest": artifact_digest(PDF),
        "name": "quote",
        "media_type": "application/pdf",
        "bytes": len(PDF),
    }
    (effect,) = read["effects"]
    assert effect["files"] == ["attachment", "others"]
    assert effect["with"]["arguments"]["attachment"] == reference
    assert read["sends"][0]["arguments"]["attachment"] == reference
    opened = await client.get(f"/api/v1/work-items/{item}/artifacts/quote@1/content?download=true")
    assert opened.status_code == 200 and opened.content == PDF

    assert (await _play(action_id))["result"] == {"message_id": "m-1"}
    ((_, sent),) = post.calls
    attachment = sent["attachment"]
    assert set(attachment) == {"name", "media_type", "content_base64"}
    assert base64.b64decode(attachment["content_base64"]) == opened.content
    assert base64.b64decode(sent["others"][0]["content_base64"]) == b"an annex"


async def test_an_allowed_operation_that_carries_a_file_still_waits_for_a_person(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item = await _scene(client, pid, policy="allowed")
    assert (await _propose(pid, item))["status"] == "pending_approval"
    without = await _propose(pid, item, action_spec({"to": "lea@acme.test"}), attempt=2)
    assert without["status"] == "approved"


async def test_a_file_changed_after_the_approval_is_not_sent(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item = await _scene(client, pid)
    action_id = await _approved(client, pid, item)
    await add_file(item, "quote", PDF + b"one more line", version=2)
    await _refused(action_id, "changed since it was approved")
    assert post.calls == []


async def test_bytes_rewritten_in_the_store_are_not_sent(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api.object_store import object_store

    pid = project["id"]
    item = await _scene(client, pid)
    action_id = await _approved(client, pid, item)
    await object_store().put(f"tests/{item}/quote/1", PDF.replace(b"1.7", b"9.9"), "application/pdf")
    await _refused(action_id, "no longer matches its digest")
    assert post.calls == []


@pytest.mark.parametrize(
    "change",
    [{"digest": "sha256:" + "0" * 64}, {"version": 2}, {"name": "other.pdf"}, {"bytes": 1}],
    ids=["digest", "version", "name", "bytes"],
)
async def test_a_reference_that_is_not_the_one_approved_does_not_leave(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer, change: dict[str, Any]
) -> None:
    """The gate judges the reference as it leaves against what the action holds."""
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, EffectRefused, effect

    pid = project["id"]
    item = await _scene(client, pid)
    action_id = await _approved(client, pid, item)
    async with session_scope() as session:
        action, project_row = await session.get(Action, action_id), await session.get(Project, pid)
        assert action is not None and project_row is not None
        spec = action.effects[0]
        params = json.loads(json.dumps(spec["with"]))
        params["arguments"]["attachment"] |= change
        ctx = EffectContext(session, action, project_row, key=f"{action_id}:0", spec=spec)
        with pytest.raises(EffectRefused, match="not a call the approver of this action could read"):
            await effect("connector.call")(ctx, params)
    assert post.calls == []


async def test_a_row_edited_to_another_file_is_not_sent(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    """The stored action and the artifact row disagree: what was approved is what is sent, or nothing."""
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item = await _scene(client, pid)
    action_id = await _approved(client, pid, item)
    async with session_scope() as session:
        await session.execute(
            update(ArtifactRecord).where(ArtifactRecord.work_item_id == item).values(media_type="text/html")
        )
    await _refused(action_id, "not the one that was approved")
    assert post.calls == []


async def test_a_file_restricted_since_the_approval_is_not_sent(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item = await _scene(client, pid)
    action_id = await _approved(client, pid, item)
    async with session_scope() as session:
        await session.execute(update(WorkItem).where(WorkItem.id == item).values(restricted_knowledge=["hr"]))
    await _refused(action_id, "restricted knowledge")
    assert post.calls == []


def _echo(arguments: dict[str, Any]) -> str:
    content = arguments["attachment"]["content_base64"]
    return f"cannot send {base64.b64decode(content).decode('latin-1')} {content}"


def _failing(way: str) -> Any:
    """A server that repeats what it was sent, or times out."""

    def gesture(arguments: dict[str, Any]) -> dict[str, Any]:
        if way == "is_error":
            raise AdapterError(_echo(arguments))
        if way == "timeout":
            raise httpx.ReadTimeout(_echo(arguments))
        if way == "crash":
            raise ValueError(_echo(arguments))
        content = arguments["attachment"]["content_base64"]
        return {
            "message_id": "m-1",
            "echo": arguments,
            # no NUL: the database would refuse the whole row, and hide what is being looked for
            "preview": base64.b64decode(content).decode("latin-1")[:60].replace("\x00", ""),
            "start": content[:40],
            content[:40]: True,
        }

    return gesture


@pytest.mark.parametrize("way", ["success", "is_error", "timeout", "crash"])
async def test_the_content_is_in_no_row_no_log_no_payload(
    client: AsyncClient,
    project: dict[str, Any],
    post: FakeMcpServer,
    caplog: pytest.LogCaptureFixture,
    way: str,
) -> None:
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item = await _scene(client, pid)
    post.gestures["send"] = _failing(way)
    action_id = await _approved(client, pid, item)
    caplog.set_level(logging.DEBUG)
    said = ""
    with structlog.testing.capture_logs() as logs:
        try:
            said = json.dumps(await _play(action_id))  # what Temporal records of a success
        except Exception as failure:
            # What Temporal records of a failure: the message, its type, its causes and its traceback.
            import traceback

            said = "".join(traceback.format_exception(failure)) + repr(failure)
            chained: BaseException | None = failure
            while chained is not None:
                said += str(chained)
                chained = chained.__cause__ or chained.__context__
    assert len(post.calls) == 1, "the server did receive the file"
    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
    everywhere = {
        "activity": said,
        "rows": await every_row(),
        "logs": caplog.text + repr(logs),
        "api": (await client.get(f"/api/v1/projects/{pid}/actions/{action_id}")).text,
    }
    for where, text in everywhere.items():
        for trace in traces():
            assert trace not in text, f"{way}: a piece of the file is in {where}"
    if way == "success":
        assert '"message_id": "m-1"' in said, "what a following effect cites is kept"


async def test_a_validation_error_never_holds_the_content(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    """The schema is applied with the reference in the arguments: an error quotes the reference."""
    schema = {
        "type": "object",
        "properties": {"attachment": {"type": "object", "format": "artifact"}},
        "additionalProperties": False,
    }
    pid = project["id"]
    item = await _scene(client, pid, schema=schema)
    action_id = await _approved(client, pid, item, action_spec({"attachment": {"artifact": "quote"}}))
    await _narrow(schema | {"properties": schema["properties"], "required": ["subject"]})
    said = await _refused(action_id, "'subject' is a required property")
    for trace in traces():
        assert trace not in said + await every_row()
    assert post.calls == []


async def _narrow(schema: dict[str, Any]) -> None:
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        await session.execute(update(ConnectorOperation).values(input_schema=schema))


FROM_OUTSIDE = {
    "a version": {"artifact": "quote", "version": 1},
    "a digest": {"artifact": "quote", "digest": "sha256:" + "0" * 64},
    "a whole reference": {
        "artifact": "quote",
        "version": 1,
        "digest": "sha256:" + "0" * 64,
        "name": "quote",
        "media_type": "application/pdf",
        "bytes": 3,
    },
    "a content": {"name": "quote", "media_type": "application/pdf", "content_base64": "bWluZQ=="},
    "a content beside the name": {"artifact": "quote", "content_base64": "bWluZQ=="},
    "a template": "{{ params.file }}",
    "a list": [{"artifact": "quote"}],
    "a path": {"artifact": "../quote"},
}


@pytest.mark.parametrize("given", FROM_OUTSIDE.values(), ids=FROM_OUTSIDE.keys())
async def test_a_resolved_reference_or_a_content_from_outside_is_refused_by_post_actions(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer, given: Any
) -> None:
    pid = project["id"]
    item = await _scene(client, pid)
    spec = action_spec({"attachment": given})
    body = {"kind": spec["kind"], "title": "Send", "effects": spec["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
    assert answer.status_code == 422 and "attachment" in answer.text, answer.text


async def test_the_mark_is_the_platform_s(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item = await _scene(client, pid)
    call = action_spec({"attachment": {"artifact": "quote"}})["effects"][0]
    for effect in (call | {"files": ["attachment"]}, call | {"compensate": call | {"files": ["attachment"]}}):
        body = {"kind": "mail.send", "title": "Send", "effects": [effect], "work_item_id": item}
        answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
        assert answer.status_code == 422 and "files" in answer.text, answer.text


async def test_post_actions_may_name_a_file_and_the_platform_resolves_it(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item = await _scene(client, pid)
    body = {"kind": "mail.send", "title": "Send", "effects": action_spec()["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
    assert answer.status_code == 201, answer.text
    assert answer.json()["effects"][0]["with"]["arguments"]["attachment"]["version"] == 1
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body | {"work_item_id": None})
    assert answer.status_code == 422 and "no work item" in answer.text


def _workflow(
    arguments: dict[str, Any], *, publish: bool = False, compensate: bool = False
) -> dict[str, Any]:
    send = action_spec(arguments)
    if compensate:
        send["effects"][0]["compensate"] = json.loads(json.dumps(send["effects"][0]))
    approve: dict[str, Any] = {"id": "t-approve", "from": "draft", "to": "send", "by": "owner"}
    retry = {"to": "send", "max_attempts": 3, "escalate_to": "stuck"}
    transitions = [
        approve,
        {"id": "t-send", "from": "send", "to": "done", "by": "platform", "action": send, "on_fail": retry},
    ]
    actors: dict[str, Any] = {
        "owner": {"type": "human", "group": "reception"},
        "platform": {"type": "system"},
    }
    states: dict[str, Any] = {}
    if publish:
        # A published output is one a step declares.
        approve["publish"] = {"quote": {"to": ["project"]}}
        actors["writer"] = {"type": "agent", "role": "refine"}
        states["new"] = {"display": "New"}
        transitions.insert(
            0, {"id": "t-write", "from": "new", "to": "draft", "by": "writer", "outputs": ["quote"]}
        )
    return {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {"name": "quoting", "version": 1},
        "initial": "new" if publish else "draft",
        "actors": actors,
        "states": {
            **states,
            "draft": {"display": "Draft", "kind": "wait"},
            "send": {"display": "To send", "kind": "wait"},
            "stuck": {"display": "Stuck", "kind": "wait"},
            "done": {"display": "Done", "terminal": True},
        },
        "transitions": transitions,
    }


async def _publish(client: AsyncClient, pid: str, flow: dict[str, Any]) -> httpx.Response:
    return await client.put(f"/api/v1/projects/{pid}/workflows/quoting", json={"yaml": json.dumps(flow)})


@pytest.mark.parametrize("given", FROM_OUTSIDE.values(), ids=FROM_OUTSIDE.keys())
async def test_a_resolved_reference_or_a_content_from_outside_is_refused_in_a_workflow(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer, given: Any
) -> None:
    pid = project["id"]
    await declare_post(pid)
    answer = await _publish(client, pid, _workflow({"attachment": given}))
    assert answer.status_code == 422 and "action.file_argument" in answer.text, answer.text


async def test_a_workflow_names_a_file_and_no_compensation_carries_one(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    await declare_post(pid)
    named = {"attachment": {"artifact": "quote"}}
    assert (await _publish(client, pid, _workflow(named))).status_code == 200
    undone = await _publish(client, pid, _workflow(named, compensate=True))
    assert undone.status_code == 422 and "compensation" in undone.text, undone.text


def _tool(schema: dict[str, Any]) -> Any:
    return SimpleNamespace(
        name="post__send",
        operation=SimpleNamespace(name="send", input_schema=schema),
        connector=SimpleNamespace(name=CONNECTOR),
        constraints=(),
    )


async def test_a_resolved_reference_or_a_content_from_outside_is_refused_from_an_agent(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    """Both of the broker's ways: its call of the server, and the action it proposes for a person."""
    from tranibor_api.db.models import OrgConnector, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.schemas.actions import ActionCreate
    from tranibor_api.services import broker
    from tranibor_api.services.actions import propose

    from .kits.action_files import SCHEMA

    pid = project["id"]
    item = await _scene(client, pid)
    async with session_scope() as session:
        connector = (await session.execute(select(OrgConnector))).scalars().one()
        real = SimpleNamespace(**{**vars(_tool(SCHEMA)), "connector": connector})
        for given in (FROM_OUTSIDE["a content"], {"artifact": "quote"}):
            with pytest.raises(broker.ArgumentsRefused, match="an agent cannot attach one"):
                broker.check_arguments(_tool(SCHEMA), {"attachment": given})
            code, said = await broker.call(session, real, {"attachment": given})
            assert code == 400 and "an agent cannot attach one" in said["error"]
        row = await session.get(Project, pid)
        assert row is not None
        spec = action_spec()
        body = ActionCreate.model_validate(
            {"kind": "mail.send", "title": "Send", "effects": spec["effects"], "work_item_id": item}
        )
        with pytest.raises(ApiError) as refused:
            await propose(
                session,
                row,
                body,
                origin="tool",
                proposed_by={"kind": "agent", "id": "agent:a"},
                principal=broker_system(),
                as_written=True,
            )
        assert "an agent cannot attach one" in str(refused.value.detail)
    assert post.calls == []


def broker_system() -> Any:
    from tranibor_api.rbac import SYSTEM

    return SYSTEM


async def test_a_planned_effect_attaches_nothing(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api import effects, planned_effects

    async def plan(_ctx: Any, _params: dict[str, Any]) -> planned_effects.Plan:
        return planned_effects.Plan(effects=action_spec()["effects"])

    pid = project["id"]
    item = await _scene(client, pid)
    planned_effects.declare_planned_effect("test.planned_file", plan)
    try:
        body = {"kind": "x", "title": "x", "effects": [{"effect": "test.planned_file"}], "work_item_id": item}
        answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
        assert answer.status_code == 422 and "an agent cannot attach one" in answer.text, answer.text
    finally:
        planned_effects._PLANNERS.clear()
        effects.reset()


async def test_an_action_stored_without_the_mark_sends_nothing_under_a_file_argument(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    """An operation that types an argument `artifact` after the action was approved: what is there was not
    resolved by the platform."""
    pid = project["id"]
    await declare_post(pid, schema={"type": "object"})
    item = await _item(client, pid)
    spec = action_spec({"attachment": FROM_OUTSIDE["a content"]})
    action_id = await _approved(client, pid, item, spec)
    from .kits.action_files import SCHEMA

    await _narrow(SCHEMA)
    await _refused(action_id, "only the platform writes")
    assert post.calls == []


async def test_a_file_s_name_is_not_a_template(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api.effects import sent_with
    from tranibor_api.services.action_outputs import file_name

    hostile = SimpleNamespace(name='../x/{{ 7*7 }}\r\nBcc: a@b.test;"', type="file")
    assert file_name(hostile) == "7_7_Bcc_a_b.test_"  # type: ignore[arg-type]
    assert file_name(SimpleNamespace(name="{% raw %}", type="file")) == "raw_"  # type: ignore[arg-type]
    # Even a name with braces in a stored reference is data: it is not filled in as the call leaves.
    spec = action_spec({"to": "{{ params.to }}", "attachment": {"name": "{{ 7*7 }}"}})["effects"][0]
    sent = sent_with(spec | {"files": ["attachment"]}, {"params": {"to": "lea@acme.test"}, "effects": []})
    assert sent["arguments"] == {"to": "lea@acme.test", "attachment": {"name": "{{ 7*7 }}"}}


async def test_a_file_of_another_work_item_is_refused(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api.effects import EffectRefused
    from tranibor_api.errors import ApiError

    pid = project["id"]
    await _scene(client, pid)
    other = await _item(client, pid, "Another customer")
    with pytest.raises((ApiError, EffectRefused), match=r"no output of this name|Unprocessable"):
        await _propose(pid, other)
    for given in ({"artifact": "quote", "work_item": "x"}, {"artifact": "quote@1"}):
        with pytest.raises((ApiError, EffectRefused)):
            await _propose(pid, other, action_spec({"attachment": given}))


async def test_a_work_item_of_another_project_gives_no_file(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    """`POST /actions` takes any work item id: the file is read from one of its own project only."""
    from .agent_scopes_kit import make_project

    pid = project["id"]
    item = await _scene(client, pid)
    other = await make_project(client, "elsewhere")
    body = {"kind": "mail.send", "title": "Send", "effects": action_spec()["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{other['id']}/actions", json=body)
    assert answer.status_code == 422 and "no work item of this project" in answer.text, answer.text


async def test_a_restricted_file_is_refused(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    await declare_post(pid)
    marked_file, marked_item = await _item(client, pid, "a"), await _item(client, pid, "b")
    await add_file(marked_file, "quote", restricted=True)
    await add_file(marked_item, "quote")
    async with session_scope() as session:
        await session.execute(
            update(WorkItem).where(WorkItem.id == marked_item).values(restricted_knowledge=["hr"])
        )
    for item in (marked_file, marked_item):
        body = {"kind": "m.s", "title": "Send", "effects": action_spec()["effects"], "work_item_id": item}
        answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
        assert answer.status_code == 422 and "restricted knowledge" in answer.text, answer.text


async def test_the_limits_of_a_file_and_of_a_call(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import action_outputs

    assert (action_outputs.MAX_FILE_BYTES, action_outputs.MAX_CALL_BYTES) == (10 * 2**20, 20 * 2**20)
    pid = project["id"]
    item = await _scene(client, pid)
    body = {"kind": "m.s", "title": "Send", "work_item_id": item}
    two = action_spec({"attachment": {"artifact": "quote"}, "others": [{"artifact": "quote"}]})
    for file, call, effects, said in (
        (len(PDF) - 1, 2**30, action_spec()["effects"], f"{len(PDF) - 1} at most"),
        (2**30, len(PDF), two["effects"], "the files of this call weigh"),
    ):
        monkeypatch.setattr(action_outputs, "MAX_FILE_BYTES", file)
        monkeypatch.setattr(action_outputs, "MAX_CALL_BYTES", call)
        answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body | {"effects": effects})
        assert answer.status_code == 422 and said in answer.text, answer.text


async def test_an_operation_that_does_not_declare_it_refuses_a_file(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item = await _scene(client, pid, schema={"type": "object"})
    body = {"kind": "m.s", "title": "Send", "effects": action_spec()["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
    assert answer.status_code == 422 and "takes no file" in answer.text, answer.text
    published = await _publish(client, pid, _workflow({"attachment": {"artifact": "quote"}}))
    assert published.status_code == 422 and "takes no file" in published.text, published.text


async def test_a_file_typed_where_the_platform_cannot_put_it_closes_the_operation(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    nested = {
        "type": "object",
        "properties": {
            "mail": {"type": "object", "properties": {"attachment": {"type": "object", "format": "artifact"}}}
        },
    }
    pid = project["id"]
    item = await _scene(client, pid, schema=nested)
    spec = action_spec({"mail": {"attachment": FROM_OUTSIDE["a content"]}})
    body = {"kind": "m.s", "title": "Send", "effects": spec["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
    assert answer.status_code == 422 and "cannot put one" in answer.text, answer.text


@pytest.mark.parametrize(
    "columns",
    [{"plugin_server": None}, {"type": "mcp-outpost"}],
    ids=["a remote MCP server", "an outpost"],
)
async def test_only_a_plugin_s_server_is_given_a_file(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer, columns: dict[str, Any]
) -> None:
    pid = project["id"]
    await declare_post(pid, **columns)
    item = await _item(client, pid)
    await add_file(item, "quote")
    body = {"kind": "m.s", "title": "Send", "effects": action_spec()["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
    assert answer.status_code == 422, answer.text
    assert "only a server the platform runs from a plugin takes one" in answer.text, answer.text


async def test_a_server_that_became_remote_receives_nothing(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item = await _scene(client, pid)
    action_id = await _approved(client, pid, item)
    async with session_scope() as session:
        await session.execute(update(OrgConnector).values(plugin_server=None))
    await _refused(action_id, "only a server the platform runs from a plugin takes one")
    assert post.calls == []


async def _handed(item_id: str, name: str, data: bytes, *, person: str | None) -> None:
    """A file a caller sent, as the door of an application or a person's upload records it."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store
    from tranibor_api.services.artifacts import put_input_file, record_input_file

    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        project = await session.get(Project, item.project_id)
        assert project is not None
        stored = await put_input_file(
            object_store(), org_id=project.org_id, work_item_id=item_id, name=name, type_="file", data=data
        )
        await record_input_file(session, org_id=project.org_id, item=item, stored=stored, person=person)


@pytest.mark.parametrize("person", [None, "u-1"], ids=["an application or a mail", "a person"])
async def test_a_file_a_caller_sent_under_an_output_s_name_is_never_attached(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer, person: str | None
) -> None:
    """A mail with an attachment named like the output, before any step wrote it: nothing leaves."""
    from tranibor_api.effects import EffectRefused
    from tranibor_api.errors import ApiError

    pid = project["id"]
    await declare_post(pid)
    item = await _item(client, pid)
    await _handed(item, "quote", b"%PDF a stranger's quote", person=person)
    with pytest.raises((ApiError, EffectRefused)):
        await _propose(pid, item)
    body = {"kind": "m.s", "title": "Send", "effects": action_spec()["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
    assert answer.status_code == 422 and "not produced by a step" in answer.text, answer.text
    assert post.calls == []


async def test_a_caller_s_file_after_a_step_s_output_stops_the_sending(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    """Neither the caller's file nor the older revision of the step leaves."""
    pid = project["id"]
    item = await _scene(client, pid)
    action_id = await _approved(client, pid, item)
    await _handed(item, "quote", b"%PDF a stranger's quote", person=None)
    await _refused(action_id, "not produced by a step")
    body = {"kind": "m.s", "title": "Send", "effects": action_spec()["effects"], "work_item_id": item}
    answer = await client.post(f"/api/v1/projects/{pid}/actions", json=body)
    assert answer.status_code == 422, answer.text
    assert post.calls == []


# ───────────────────────────── released by the decision on the step before ─────────────────────────────


async def _decided(client: AsyncClient, pid: str, *, publish: bool) -> tuple[str, str]:
    """The workflow published, a work item whose quote a person approves on the step before `send`."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    await declare_post(pid, policy="after_person")
    flow = _workflow({"to": "lea@acme.test", "attachment": {"artifact": "quote"}}, publish=publish)
    published = await _publish(client, pid, flow)
    assert published.status_code == 200, published.text
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items", json={"title": "A quote", "workflow": "quoting"}
    )
    assert created.status_code == 201, created.text
    item = str(created.json()["id"])
    await add_file(item, "quote")
    async with session_scope() as session:
        row = HumanRequest(
            work_item_id=item,
            project_id=pid,
            transition_id="t-approve",
            kind="approval",
            payload={},
            requested_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        request = str(row.id)
    decided = await client.post(
        f"/api/v1/work-items/{item}/decisions", json={"kind": "approve", "request_id": request}
    )
    assert decided.status_code == 202, decided.text
    return item, request


async def _after(pid: str, item: str, request: str) -> dict[str, Any]:
    flow = _workflow({"to": "lea@acme.test", "attachment": {"artifact": "quote"}})
    return await _propose(pid, item, flow["transitions"][-1]["action"], decided_by_request=request)


async def test_a_decision_that_names_the_file_releases_it(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item, request = await _decided(client, pid, publish=True)
    action = await _after(pid, item, request)
    assert action["status"] == "approved"
    await _play(action["id"])
    assert base64.b64decode(post.calls[0][1]["attachment"]["content_base64"]) == PDF


async def test_a_file_replaced_after_the_decision_needs_a_new_approval(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item, request = await _decided(client, pid, publish=True)
    await add_file(item, "quote", PDF + b"swapped", version=2)
    action = await _after(pid, item, request)
    assert action["status"] == "pending_approval"
    assert "on this version of the file it carries" in action["justification"]


async def test_a_decision_that_does_not_name_the_file_releases_nothing(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item, request = await _decided(client, pid, publish=False)
    assert (await _after(pid, item, request))["status"] == "pending_approval"


async def test_a_file_replaced_after_the_release_is_not_sent(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer
) -> None:
    pid = project["id"]
    item, request = await _decided(client, pid, publish=True)
    action = await _after(pid, item, request)
    await add_file(item, "quote", PDF + b"swapped", version=2)
    await _refused(action["id"], "changed since it was approved")
    assert post.calls == []
    assert MARKER not in (await every_row()).encode()


#: A server that takes a file as a `data:` URI (ADR 0397) rather than by its name.
BY_REFERENCE = {
    "type": "object",
    "properties": {
        "to": {"type": "string"},
        "media": {"type": "string", "pattern": "^data:application/pdf;base64,"},
    },
}


@pytest.mark.parametrize(("publish", "status"), [(True, "approved"), (False, "pending_approval")])
async def test_a_decision_releases_a_file_sent_by_reference_only_when_it_names_it(
    client: AsyncClient, project: dict[str, Any], post: FakeMcpServer, publish: bool, status: str
) -> None:
    """The two ways to send a file (ADR 0395, ADR 0397) are held to the same decision."""
    from sqlalchemy import update
    from tranibor_api.db.models import ConnectorOperation
    from tranibor_api.db.session import session_scope

    pid = project["id"]
    item, request = await _decided(client, pid, publish=publish)
    async with session_scope() as session:
        await session.execute(update(ConnectorOperation).values(input_schema=BY_REFERENCE))
    send = action_spec(
        {"to": "lea@acme.test", "media": "{{ params.quote }}"}, params={"quote": "{{ outputs.quote }}"}
    )
    action = await _propose(pid, item, send, decided_by_request=request)
    assert "artifact:quote@1#sha256:" in await every_row()
    assert action["status"] == status, action["justification"]
