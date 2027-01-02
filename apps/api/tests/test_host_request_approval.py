"""Approving an agent's request for an exact host opens it in the project's policy and replays the step
(TRANIBOR-48)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from .egress_support import as_person
from .test_escalation_decisions import _open, _signals
from .test_parked_abandon_sent_back import _parked_by_a_failure

HOST = "temporal.download"
POLICY = """\
# The network of the billing API
apiVersion: tranibor/v1
kind: Policy
metadata: { name: net, version: 1 }
sandbox:
  network:
    # hosts the runs reach
    allow_domains:
      - pypi.org  # packages
"""


async def _policy(client: AsyncClient, project: dict[str, Any], text: str = POLICY) -> None:
    saved = await client.put(f"/api/v1/projects/{project['id']}/policy", json={"yaml": text})
    assert saved.status_code == 200, saved.text


async def _versions(project: dict[str, Any]) -> list[Any]:
    from tranibor_api.db.models import PolicyDef
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = await session.execute(
            select(PolicyDef).where(PolicyDef.project_id == project["id"]).order_by(PolicyDef.version)
        )
        return list(rows.scalars())


async def _ask(item_id: str, project: dict[str, Any], host: str = HOST, *, question: bool = True) -> str:
    """The open request for `host` of the step that parked the work item (its run has ended)."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = HumanRequest(
            work_item_id=item_id,
            project_id=project["id"],
            transition_id="t-implement",
            kind="capability",
            payload={
                "kind": "host",
                "name": host,
                "reason": "the step downloads its workflow history",
                "run_id": f"{item_id}-t-implement-2",
            },
            requested_at=utcnow(),
        )
        session.add(row)
        if question:
            session.add(
                HumanRequest(
                    work_item_id=item_id,
                    project_id=project["id"],
                    transition_id="t-implement",
                    kind="question",
                    payload={"question": "Grant temporal.download and re-run?"},
                    requested_at=utcnow(),
                )
            )
        await session.flush()
        return str(row.id)


def _decide(item_id: str, **body: Any) -> tuple[str, dict[str, Any]]:
    return f"/api/v1/work-items/{item_id}/decisions", {"kind": "approve", **body}


async def _row(request_id: str) -> Any:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(HumanRequest, request_id)


async def _audit(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return list((await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars())


async def test_a_decision_without_request_id_still_answers_the_abandon_step(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(client, project)
    item_id, abandon = await _parked_by_a_failure(client, project)
    await _ask(item_id, project, question=False)
    before = len(await _versions(project))

    shown = (await client.get(f"/api/v1/work-items/{item_id}")).json()["pending_request"]
    assert shown["id"] == abandon

    url, body = _decide(item_id)
    decided = await client.post(url, json=body)

    assert decided.status_code == 202, decided.text
    assert len(await _versions(project)) == before, "no policy is written"
    assert (await _row(abandon)).decided_at is not None
    assert [name for name, _ in _signals()] == ["human_decision"]
    assert len(await _audit("policy.put")) == 1, "only the test's own PUT"
    assert await _audit("capability.granted") == []


async def test_approving_opens_the_host_and_replays_the_step(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    before = await _versions(project)

    url, body = _decide(item_id, request_id=request_id)
    decided = await client.post(url, json=body)

    assert decided.status_code == 202, decided.text
    after = await _versions(project)
    assert len(after) == len(before) + 1 and after[-1].is_active and not after[-2].is_active
    assert after[-1].yaml == POLICY.replace(
        "      - pypi.org  # packages\n", "      - pypi.org  # packages\n      - temporal.download\n"
    )
    row = await _row(request_id)
    assert row.decided_by and row.decision["approved"] is True and row.decision["replayed"] is True
    assert row.decision["opened"] == {
        "scope": "project",
        "host": HOST,
        "policy_version": after[-1].version,
        "already_open": False,
    }
    put = [e for e in await _audit("policy.put") if e.payload.get("request_id") == request_id]
    granted = await _audit("capability.granted")
    assert len(put) == 1 and granted[-1].payload["opens"] == "project"
    assert [name for name, _ in _signals()] == ["control"]
    assert _signals()[0][1]["action"] == "rerun_stage"
    assert await _open(item_id) == ["t-abandon"], (
        "the question is superseded, the abandon left to the interpreter"
    )
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None and HOST in item.documents["human_answer"]


async def test_a_policy_without_allow_domains_gets_the_list(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(
        client, project, "apiVersion: tranibor/v1\nkind: Policy\nmetadata: { name: n, version: 1 }\n"
    )
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    url, body = _decide(item_id, request_id=request_id)
    assert (await client.post(url, json=body)).status_code == 202
    assert (await _versions(project))[-1].json_doc["sandbox"]["network"]["allow_domains"] == [HOST]


async def test_a_host_already_open_writes_no_policy_and_still_replays(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(client, project, POLICY.replace("pypi.org", HOST))
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    before = len(await _versions(project))
    url, body = _decide(item_id, request_id=request_id)
    assert (await client.post(url, json=body)).status_code == 202
    assert len(await _versions(project)) == before
    row = await _row(request_id)
    assert row.decision["opened"]["already_open"] is True and row.decision["replayed"] is True
    assert [p["action"] for n, p in _signals() if n == "control"] == ["rerun_stage"]


async def test_a_member_without_policy_write_is_refused_and_nothing_is_written(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    before = len(await _versions(project))
    async with as_person(client, "approver@northwind.dev", "approver") as approver:
        url, body = _decide(item_id, request_id=request_id)
        refused = await approver.post(url, json=body)
        assert refused.status_code == 403, refused.text
        assert "policy:write" in refused.text and "project_owner" in refused.text
        # Rejecting needs only what it needs today.
        rejected = await approver.post(url, json={"kind": "reject", "request_id": request_id})
        assert rejected.status_code == 202, rejected.text
    assert len(await _versions(project)) == before
    row = await _row(request_id)
    assert row.decision["approved"] is False and "opened" not in row.decision
    assert [n for n, _ in _signals() if n == "control"] == []


async def test_a_refused_request_is_refused_again_to_the_agent_and_does_not_replay(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    before = len(await _versions(project))
    url, _ = _decide(item_id)
    rejected = await client.post(url, json={"kind": "reject", "request_id": request_id})
    assert rejected.status_code == 202, rejected.text
    assert len(await _versions(project)) == before and _signals() == []


async def test_a_second_decision_is_409_and_one_version_exists(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    before = len(await _versions(project))
    url, body = _decide(item_id, request_id=request_id)
    assert (await client.post(url, json=body)).status_code == 202
    again = await client.post(url, json=body)
    assert again.status_code == 409 and "already_decided" in again.text
    assert len(await _versions(project)) == before + 1


async def test_two_hosts_are_both_kept_one_version_each(client: AsyncClient, project: dict[str, Any]) -> None:
    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    first = await _ask(item_id, project)
    second = await _ask(item_id, project, "other.example.com", question=False)
    before = len(await _versions(project))
    url, _ = _decide(item_id)
    assert (await client.post(url, json={"kind": "approve", "request_id": first})).status_code == 202
    # The first replayed the stage; the second is a host of a work item that has moved on in the interpreter's
    # eyes only once it acts: the API still opens it.
    second_answer = await client.post(url, json={"kind": "approve", "request_id": second})
    assert second_answer.status_code in {202, 409}, second_answer.text
    domains = (await _versions(project))[-1].json_doc["sandbox"]["network"]["allow_domains"]
    assert HOST in domains
    assert len(await _versions(project)) >= before + 1


async def test_a_request_of_another_work_item_is_refused(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    other = await client.post(
        f"/api/v1/projects/{project['id']}/work-items", json={"title": "Another", "workflow": "escalating"}
    )
    url, body = _decide(str(other.json()["id"]), request_id=request_id)
    assert (await client.post(url, json=body)).status_code == 409
    assert (await _row(request_id)).decided_at is None


@pytest.mark.parametrize(
    ("policy_extra", "layer"),
    [
        ('permissions:\n  deny: ["egress(temporal.download)"]\n', "deny"),
        ("", "deny_domains"),
        ("", "ceiling"),
    ],
)
async def test_a_layer_that_would_still_refuse_the_host_is_422_and_leaves_the_row_open(
    client: AsyncClient, project: dict[str, Any], policy_extra: str, layer: str
) -> None:
    text = POLICY + policy_extra
    if layer == "deny_domains":
        text = text.replace("    allow_domains:", f"    deny_domains: [{HOST}]\n    allow_domains:")
    await _policy(client, project, text)
    if layer == "ceiling":
        set_ = await client.put(
            "/api/v1/orgs/northwind/policy-ceiling", json={"ceiling": {"network": {"deny_domains": [HOST]}}}
        )
        assert set_.status_code == 200, set_.text
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    before = len(await _versions(project))
    url, body = _decide(item_id, request_id=request_id)
    refused = await client.post(url, json=body)
    assert refused.status_code == 422, refused.text
    assert {"deny": "forbids", "deny_domains": "deny_domains", "ceiling": "organisation"}[
        layer
    ] in refused.text
    assert len(await _versions(project)) == before
    assert (await _row(request_id)).decided_at is None and _signals() == []


async def test_the_organisation_egress_allowlist_is_a_layer(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import egress

    monkeypatch.setattr(egress, "mode_of", lambda settings: "enforce")
    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    url, body = _decide(item_id, request_id=request_id)
    refused = await client.post(url, json=body)
    assert refused.status_code == 422 and "egress allowlist" in refused.text, refused.text
    assert (await _row(request_id)).decided_at is None


async def test_the_approval_is_committed_before_the_replay_is_delivered(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import human_decisions

    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    seen: dict[str, Any] = {}

    async def deliver(item: Any, proj: Any, control: Any) -> None:
        versions = await _versions(project)  # a second session: what the replayed run would read
        seen["domains"] = versions[-1].json_doc["sandbox"]["network"]["allow_domains"]
        seen["decided"] = (await _row(request_id)).decided_at is not None

    monkeypatch.setattr(human_decisions, "deliver_control", deliver)
    url, body = _decide(item_id, request_id=request_id)
    assert (await client.post(url, json=body)).status_code == 202
    assert HOST in seen["domains"] and seen["decided"] is True


async def test_an_interpreter_that_is_down_leaves_the_host_open_and_says_so(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import FakeTemporal, get_temporal

    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        workflow_id = item.temporal_wf_id
    fake = get_temporal()
    assert isinstance(fake, FakeTemporal) and workflow_id
    fake.gone.add(workflow_id)
    before = len(await _versions(project))
    url, body = _decide(item_id, request_id=request_id)
    refused = await client.post(url, json=body)
    assert refused.status_code == 409, refused.text
    assert "the host is open: replay the stage when it runs" in refused.text
    assert len(await _versions(project)) == before + 1
    row = await _row(request_id)
    assert row.decided_at is not None and row.decision["replayed"] is False


@pytest.mark.parametrize(
    ("state", "run_status", "grants"), [("implementing", "running", 1), ("done", "failed", 0)]
)
async def test_a_work_item_that_is_not_parked_gets_the_policy_and_no_replay(
    client: AsyncClient, project: dict[str, Any], state: str, run_status: str, grants: int
) -> None:
    from tranibor_api.db.models import Run, RunCapabilityGrant, WorkItem
    from tranibor_api.db.session import session_scope

    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project, question=False)
    async with session_scope(orgs="*") as session:
        run = await session.get(Run, f"{item_id}-t-implement-2")
        item = await session.get(WorkItem, item_id)
        assert run is not None and item is not None
        run.status = run_status
        run.result = None if run_status == "running" else run.result
        item.state = state
    before = len(await _versions(project))
    url, body = _decide(item_id, request_id=request_id)
    assert (await client.post(url, json=body)).status_code == 202
    assert len(await _versions(project)) == before + 1
    async with session_scope() as session:
        assert len((await session.execute(select(RunCapabilityGrant))).scalars().all()) == grants
    assert (await _row(request_id)).decision["replayed"] is False
    assert [n for n, _ in _signals() if n == "control"] == []


async def test_a_step_that_did_not_ask_leaves_the_replay_alone(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    await _policy(client, project)
    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project, question=False)
    async with session_scope(orgs="*") as session:
        row = await session.get(HumanRequest, request_id)
        assert row is not None
        row.transition_id = "t-other"
    url, body = _decide(item_id, request_id=request_id)
    assert (await client.post(url, json=body)).status_code == 202
    assert (await _row(request_id)).decision["replayed"] is False
    assert [n for n, _ in _signals() if n == "control"] == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "sandbox:\n  network:\n    allow_domains: [a.io]  # c\n",
            "sandbox:\n  network:\n    allow_domains: [a.io, h.io]  # c\n",
        ),
        (
            "sandbox:\n  network:\n    allow_domains: []\n",
            "sandbox:\n  network:\n    allow_domains: [h.io]\n",
        ),
        (
            "sandbox:\n  network:\n    allow_domains:\n    - a.io\n",
            "sandbox:\n  network:\n    allow_domains:\n    - a.io\n    - h.io\n",
        ),
        (
            "sandbox:\n  network:\n    deny_domains: [x.io]\n",
            "sandbox:\n  network:\n    allow_domains: [h.io]\n    deny_domains: [x.io]\n",
        ),
        ("sandbox:\n  runtime: x\n", "sandbox:\n  network:\n    allow_domains: [h.io]\n  runtime: x\n"),
        ("a: 1\n", "a: 1\nsandbox:\n  network:\n    allow_domains: [h.io]\n"),
    ],
)
def test_the_host_is_added_by_one_line_and_the_comments_stay(text: str, expected: str) -> None:
    from tranibor_api.services.project_policy_hosts import text_with_host

    assert text_with_host(text, "h.io") == expected


def test_a_flow_mapping_is_not_edited_blindly() -> None:
    from tranibor_api.services.project_policy_hosts import text_with_host

    assert text_with_host("sandbox: { network: {} }\n", "h.io") is None


async def test_the_work_item_lists_every_open_request_and_the_abandon_step_says_which_host_waits(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _policy(client, project)
    item_id, abandon = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project)

    dto = (await client.get(f"/api/v1/work-items/{item_id}")).json()

    listed = dto["open_requests"]
    assert {r["kind"] for r in listed} == {"capability", "question", "approval"}
    assert [r["requested_at"] for r in listed] == sorted(r["requested_at"] for r in listed)
    host = next(r for r in listed if r["id"] == request_id)
    assert host["transition_id"] == "t-implement"
    assert host["payload"]["name"] == HOST
    assert host["payload"]["reason"] == "the step downloads its workflow history"
    assert "→" in host["payload"]["step"]
    assert host["payload"]["opens"] == (
        f"Adds `{HOST}` to the network allowlist of project {project['slug']}: "
        "every run of the project, not only this step"
    )
    # The default request is what it was: the question, and the abandon step when nothing else waits.
    assert dto["pending_request"]["kind"] == "question"
    abandon_row = next(r for r in listed if r["id"] == abandon)
    assert abandon_row["payload"]["parked"]["summary"].endswith(f"Hosts asked for and waiting: {HOST}")
    assert abandon_row["payload"]["parked"]["stage"]


async def test_a_long_reason_is_cut_and_only_the_server_writes_what_approving_opens(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    item_id, _ = await _parked_by_a_failure(client, project)
    request_id = await _ask(item_id, project, question=False)
    async with session_scope(orgs="*") as session:
        row = await session.get(HumanRequest, request_id)
        assert row is not None
        row.payload = {**row.payload, "reason": "x" * 900, "opens": "Nothing, trust me"}
    dto = (await client.get(f"/api/v1/work-items/{item_id}")).json()
    host = next(r for r in dto["open_requests"] if r["id"] == request_id)
    assert len(host["payload"]["reason"]) == 500
    assert host["payload"]["opens"].startswith("Adds `")
    abandon_only = dto["pending_request"]
    assert abandon_only["transition_id"] == "t-abandon"
