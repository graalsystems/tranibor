"""A human task (S20-06): a form and an attestation, API side.

`complete` accepts only what the form describes, required fields included, and the attestation when
the task asks for one; the values become fields of the work item (a following action reads them),
and the decision keeps the values and the attested sentence, as it was shown: the proof.
"""

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

BADGE = """
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: onboarding
  version: 1
  inputs:
    type: object
    required: [upn]
    properties:
      upn: {type: string}
      badge_uid: {type: string}
initial: badge
actors:
  reception: {type: human, group: reception}
states:
  badge: {display: Badge to hand over, kind: wait}
  fait: {display: Done, terminal: true}
transitions:
  - id: t-badge
    from: badge
    to: fait
    by: reception
    task:
      title: Hand over the badge
      form:
        type: object
        required: [badge_uid]
        properties:
          badge_uid: {type: string, minLength: 8}
      attest: I handed the badge over in person to its holder
"""
ATTESTED = "I handed the badge over in person to its holder"


async def _waiting_work_item(
    client: AsyncClient, pid: str, kind: str = "task", yaml: str = BADGE
) -> dict[str, Any]:
    """The work item, and the request the interpreter would have created on reaching the task."""
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    published = await client.put(f"/api/v1/projects/{pid}/workflows/onboarding", json={"yaml": yaml})
    assert published.status_code == 200, published.text
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "Lea arrives", "workflow": "onboarding", "fields": {"upn": "lea@acme.test"}},
    )
    assert created.status_code == 201, created.text
    ticket = dict(created.json())
    payload = (
        {"summary": "Hand over the badge", "form": {"type": "object", "required": ["badge_uid"],
         "properties": {"badge_uid": {"type": "string", "minLength": 8}}}, "attest": ATTESTED}
        if kind == "task"
        else {"summary": "Validation required"}
    )  # fmt: skip
    async with session_scope() as session:
        session.add(
            HumanRequest(
                work_item_id=ticket["id"],
                project_id=pid,
                transition_id="t-badge",
                kind=kind,
                payload=payload,
                requested_at=utcnow(),
            )
        )
    return ticket


async def test_a_task_is_filled_attested_and_its_values_become_fields(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.temporal import FakeTemporal, get_temporal

    ticket = await _waiting_work_item(client, project["id"])
    base = f"/api/v1/work-items/{ticket['id']}"
    decisions = f"{base}/decisions"

    approved = await client.post(decisions, json={"kind": "approve"})
    assert approved.status_code == 422 and "is completed" in approved.text
    empty = await client.post(decisions, json={"kind": "complete", "values": {}, "attested": True})
    assert empty.status_code == 422 and "badge_uid" in empty.text, "a required field is missing"
    short = await client.post(
        decisions, json={"kind": "complete", "values": {"badge_uid": "04A1"}, "attested": True}
    )
    assert short.status_code == 422 and short.json()["errors"][0]["loc"] == ["values", "badge_uid"]
    outside = await client.post(
        decisions,
        json={"kind": "complete", "values": {"badge_uid": "04A1B2C3", "upn": "x"}, "attested": True},
    )
    assert outside.status_code == 422 and "not in the task's form" in outside.text, (
        "a task fills only its form"
    )
    without = await client.post(decisions, json={"kind": "complete", "values": {"badge_uid": "04A1B2C3"}})
    assert without.status_code == 422 and ATTESTED in without.text, (
        "the attestation is asked for, word for word"
    )

    done = await client.post(
        decisions, json={"kind": "complete", "values": {"badge_uid": "04A1B2C3"}, "attested": True}
    )
    assert done.status_code == 202, done.text
    decision = done.json()["decision"]
    assert (decision["kind"], decision["approved"]) == ("task", True)
    assert decision["values"] == {"badge_uid": "04A1B2C3"} and decision["attestation"] == ATTESTED
    assert (await client.get(base)).json()["fields"] == {"upn": "lea@acme.test", "badge_uid": "04A1B2C3"}
    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    (sent,) = [p for _, name, p in fake.signals if name == "human_decision"]
    assert sent["values"] == {"badge_uid": "04A1B2C3"}, "the interpreter receives the values"
    timeline = (await client.get(f"{base}/timeline")).text
    assert ATTESTED in timeline, "the proof reads in the history of the work item"


async def test_an_impossible_task_is_sent_back_and_complete_only_holds_for_a_task(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    ticket = await _waiting_work_item(client, project["id"], kind="approval")
    decisions = f"/api/v1/work-items/{ticket['id']}/decisions"
    refusal = await client.post(decisions, json={"kind": "complete", "values": {"badge_uid": "04A1B2C3"}})
    assert refusal.status_code == 422 and "only a task is completed" in refusal.text

    other = await _another_waiting_work_item(client, project["id"])
    sent_back = await client.post(
        f"/api/v1/work-items/{other}/decisions", json={"kind": "reject", "reason": "reader out of order"}
    )
    assert sent_back.status_code == 202 and sent_back.json()["decision"]["approved"] is False


async def _another_waiting_work_item(client: AsyncClient, pid: str) -> str:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    created = await client.post(
        f"/api/v1/projects/{pid}/work-items",
        json={"title": "Paul arrives", "workflow": "onboarding", "fields": {"upn": "paul@acme.test"}},
    )
    assert created.status_code == 201, created.text
    async with session_scope() as session:
        session.add(
            HumanRequest(
                work_item_id=created.json()["id"],
                project_id=pid,
                transition_id="t-badge",
                kind="task",
                payload={"form": {"type": "object", "properties": {"badge_uid": {"type": "string"}}}},
                requested_at=utcnow(),
            )
        )
    return str(created.json()["id"])


async def test_the_values_of_a_task_remain_fields_validated_by_the_workflow(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The form does not say everything: `metadata.inputs` has the last word on a field."""
    hex_only = BADGE.replace(
        "      badge_uid: {type: string}\n", "      badge_uid: {type: string, pattern: '^[0-9A-F]+$'}\n", 1
    )
    assert hex_only != BADGE
    ticket = await _waiting_work_item(client, project["id"], yaml=hex_only)
    refusal = await client.post(
        f"/api/v1/work-items/{ticket['id']}/decisions",
        json={"kind": "complete", "values": {"badge_uid": "zz-not-hex"}, "attested": True},
    )
    assert refusal.status_code == 422 and refusal.json()["errors"][0]["loc"] == ["fields", "badge_uid"]


#: A waiting state with two human transitions (#2110, ADR 0320): the request offers both, each with its form.
TWO_WAYS = BADGE.replace(
    "      attest: I handed the badge over in person to its holder\n",
    "      attest: I handed the badge over in person to its holder\n"
    "  - id: t-no-badge\n"
    "    from: badge\n"
    "    to: fait\n"
    "    by: reception\n"
    "    task:\n"
    "      title: No badge today\n"
    "      form:\n"
    "        type: object\n"
    "        required: [no_badge_reason]\n"
    "        properties:\n"
    "          no_badge_reason: {type: string, minLength: 1}\n",
).replace(
    "      badge_uid: {type: string}\n",
    "      badge_uid: {type: string}\n      no_badge_reason: {type: string}\n",
)
NO_BADGE_FORM = {
    "type": "object",
    "required": ["no_badge_reason"],
    "properties": {"no_badge_reason": {"type": "string", "minLength": 1}},
}


async def _offering_both(client: AsyncClient, pid: str) -> dict[str, Any]:
    from sqlalchemy import select
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope

    ticket = await _waiting_work_item(client, pid, yaml=TWO_WAYS)
    async with session_scope() as session:
        row = (
            await session.execute(select(HumanRequest).where(HumanRequest.work_item_id == ticket["id"]))
        ).scalar_one()
        own = {"transition_id": "t-badge", "to": "fait", "kind": "task", **dict(row.payload)}
        other = {"transition_id": "t-no-badge", "to": "fait", "kind": "task", "title": "No badge today",
                 "form": NO_BADGE_FORM, "attest": None}  # fmt: skip
        row.payload = {**dict(row.payload), "choices": [own, other]}
    return ticket


async def test_a_task_is_done_by_the_transition_the_person_chooses(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    from tranibor_api.temporal import FakeTemporal, get_temporal

    ticket = await _offering_both(client, project["id"])
    decisions = f"/api/v1/work-items/{ticket['id']}/decisions"
    first_form = await client.post(
        decisions, json={"kind": "complete", "values": {"no_badge_reason": "Sick"}, "attested": True}
    )
    assert first_form.status_code == 422 and "not in the task's form" in first_form.text, (
        "a decision that names no transition takes the first, and its form"
    )
    unknown = await client.post(
        decisions,
        json={"kind": "complete", "transition_id": "t-elsewhere", "values": {"no_badge_reason": "Sick"}},
    )
    assert unknown.status_code == 422 and "does not offer `t-elsewhere`" in unknown.text

    done = await client.post(
        decisions,
        json={"kind": "complete", "transition_id": "t-no-badge", "values": {"no_badge_reason": "Sick"}},
    )
    assert done.status_code == 202, done.text
    decision = done.json()["decision"]
    assert (decision["transition_id"], decision["values"], decision["attestation"]) == (
        "t-no-badge",
        {"no_badge_reason": "Sick"},
        None,
    ), "the chosen transition's form is checked, and it asks for no attestation"
    fake = get_temporal()
    assert isinstance(fake, FakeTemporal)
    (sent,) = [p for _, name, p in fake.signals if name == "human_decision"]
    assert sent["transition_id"] == "t-no-badge", "the interpreter is told which transition was taken"


async def test_naming_the_request_s_own_transition_changes_nothing(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    ticket = await _waiting_work_item(client, project["id"])
    done = await client.post(
        f"/api/v1/work-items/{ticket['id']}/decisions",
        json={
            "kind": "complete",
            "transition_id": "t-badge",
            "values": {"badge_uid": "04A1B2C3"},
            "attested": True,
        },
    )
    assert done.status_code == 202, done.text
    assert done.json()["decision"]["transition_id"] is None
