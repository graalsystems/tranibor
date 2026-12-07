"""A human step and an exclusion may name the work item's responsible person (ADR 0247 §9, §10, S89-79).

`user: "{{ work_item.responsible }}"` is resolved when a request is listed or answered, never stored when
it is created: the ACCEPTED holder answers, an offered person answers nothing, a hand-over moves the
step to the new holder once they accept, and an administrator's reassignment is not moved by it.
`approval.excluded: ["{{ work_item.responsible }}"]` excludes the holder when the action is proposed and
the holder when it is decided.

The holder is written on the work item's columns here, as `test_work_item_responsible.py` does: the
gestures that set it are S89-76's.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from .kits.approvals import _decide as _decide_action
from .kits.approvals import graph  # noqa: F401 - the fixture
from .kits.human_actor import GROUP, _audit, _decide, _member, _session, _waiting_ticket, _workflow

ME = "/api/v1/me"
LEA = "lea@northwind.dev"
MAX = "max@northwind.dev"
CAP = "cap@northwind.dev"

TEMPLATE = '"{{ work_item.responsible }}"'
RESPONSIBLE_ONLY = _workflow(f"{{type: human, user: {TEMPLATE}}}")
RESPONSIBLE_THEN_GROUP = _workflow(f"{{type: human, user: {TEMPLATE}, group: {GROUP}, sla_hours: 4}}")


async def _hold(item_id: str, email: str | None, state: str = "accepted") -> None:
    """The work item's holder, written on its columns (S89-76 owns the gestures)."""
    from sqlalchemy import select
    from tranibor_api.db.models import User, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope() as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        if email is None:
            item.responsible_user_id = item.responsible_state = None
            item.responsible_since = item.responsible_source = None
            return
        user = (await session.execute(select(User).where(User.email == email))).scalar_one()
        item.responsible_user_id = user.id
        item.responsible_state = state
        item.responsible_since = utcnow()
        item.responsible_source = "claim"


async def _shown(client: AsyncClient, item_id: str) -> dict[str, Any]:
    return (await client.get(f"/api/v1/work-items/{item_id}")).json()["pending_request"]["assignee"]


async def _pending_of(app: Any, email: str) -> list[str]:
    other = await _session(app, email)
    try:
        listed = await other.get(f"{ME}/pending")
        assert listed.status_code == 200, listed.text
        return [str(entry["id"]) for entry in listed.json()["items"] if entry["kind"] == "human_step"]
    finally:
        await other.aclose()


async def test_after_a_hand_over_the_new_responsible_answers_the_step(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    item_id, request_id = await _waiting_ticket(client, project["id"], RESPONSIBLE_ONLY)
    await _member(client, LEA, "contributor", [])
    await _member(client, MAX, "contributor", [])
    await _hold(item_id, LEA)

    assert await _shown(client, item_id) == {
        "user": LEA,
        "group": None,
        "reassigned": False,
        "responsible": True,
    }
    assert request_id in await _pending_of(app, LEA)
    assert request_id not in await _pending_of(app, MAX)
    refused = await _decide(app, MAX, item_id)
    assert refused.status_code == 403, refused.text

    await _hold(item_id, MAX)  # the hand-over, accepted: the request row was never touched
    assert (await _shown(client, item_id))["user"] == MAX
    assert request_id in await _pending_of(app, MAX)
    assert request_id not in await _pending_of(app, LEA), "the previous holder no longer answers"
    assert (await _decide(app, LEA, item_id)).status_code == 403
    answered = await _decide(app, MAX, item_id)
    assert answered.status_code == 202, answered.text
    (entry,) = await _audit("workitem.decision")
    assert entry.payload["resolved_responsible"] == MAX, "the person it resolved to, in the audit"


async def test_an_offered_person_does_not_answer(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    item_id, request_id = await _waiting_ticket(client, project["id"], RESPONSIBLE_ONLY)
    await _member(client, LEA, "contributor", [])
    await _hold(item_id, LEA, state="offered")

    shown = await _shown(client, item_id)
    assert shown["user"] is None and shown["responsible"] is True, "nobody has accepted"
    assert request_id not in await _pending_of(app, LEA)
    refused = await _decide(app, LEA, item_id)
    assert refused.status_code == 403 and "nobody has accepted" in refused.text, refused.text

    # Without a group, only an administrator's override moves the step, audited.
    overridden = await client.post(f"/api/v1/work-items/{item_id}/decisions", json={"kind": "approve"})
    assert overridden.status_code == 202, overridden.text
    assert len(await _audit("workitem.decision.group_override")) == 1


async def test_a_group_answers_at_once_while_nobody_has_accepted_and_after_the_sla_otherwise(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    first, _ = await _waiting_ticket(client, project["id"], RESPONSIBLE_THEN_GROUP)
    await _member(client, CAP, "project_owner", [GROUP])
    await _member(client, LEA, "contributor", [])
    await _hold(first, LEA)  # accepted, the SLA not passed: the person is asked first
    assert (await _decide(app, CAP, first)).status_code == 403
    await _hold(first, LEA, state="offered")  # nobody accepted: no person to wait for
    answered = await _decide(app, CAP, first)
    assert answered.status_code == 202, answered.text


async def test_a_reassigned_request_is_not_moved_by_a_hand_over(
    client: AsyncClient, project: dict[str, Any], app: Any
) -> None:
    item_id, request_id = await _waiting_ticket(client, project["id"], RESPONSIBLE_ONLY)
    await _member(client, LEA, "contributor", [])
    await _member(client, MAX, "contributor", [])
    await _member(client, CAP, "contributor", [])
    await _hold(item_id, LEA)
    moved = await client.post(
        f"/api/v1/work-items/{item_id}/human-requests/{request_id}/assignee",
        json={"user": CAP, "reason": "Lea is away"},
    )
    assert moved.status_code == 200, moved.text

    await _hold(item_id, MAX)  # a hand-over
    shown = await _shown(client, item_id)
    assert shown["user"] == CAP and shown["reassigned"] is True
    assert (await _decide(app, MAX, item_id)).status_code == 403
    assert (await _decide(app, LEA, item_id)).status_code == 403
    assert (await _decide(app, CAP, item_id)).status_code == 202


# ── an exclusion ──

EXCLUDING = """
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: grant
  version: 1
initial: requested
actors:
  platform: {type: system}
states:
  requested: {display: Requested, kind: wait}
  to_review: {display: To review, kind: wait}
  granted: {display: Granted, terminal: true}
transitions:
  - id: t-grant
    from: requested
    to: granted
    by: platform
    action:
      kind: access.grant
      title: Grant
      effects:
        - effect: connector.call
          with: {connector: entra-acme, operation: add_to_group, arguments: {upn: x, group_id: y}}
      approval:
        approvers: [{role: approver}]
        excluded: ["{{ work_item.responsible }}"]
    on_fail: {to: requested, max_attempts: 1, escalate_to: to_review}
"""


async def _proposal(client: AsyncClient, pid: str, holder: str | None) -> tuple[Any, str]:
    """An action proposed by the workflow's transition, the work item held by `holder` (offered)."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.actions import propose_for_transition
    from tranibor_core.dsl import parse_workflow

    body = {"name": "entra-acme", "type": "entra", "config": {"tenant_id": "acme", "client_id": "tranibor"},
            "secret_refs": {"client_secret": "env:CONNECTOR_ENTRA_CLIENT_SECRET"}}  # fmt: skip
    await client.post("/api/v1/orgs/northwind/connectors", json=body)
    assert (
        await client.put(f"/api/v1/projects/{pid}/workflows/grant", json={"yaml": EXCLUDING})
    ).status_code == 200
    created = await client.post(
        f"/api/v1/projects/{pid}/work-items", json={"title": "Access", "workflow": "grant", "start": False}
    )
    assert created.status_code == 201, created.text
    item_id = str(created.json()["id"])
    if holder:
        await _hold(item_id, holder, state="offered")
    spec = parse_workflow(EXCLUDING)[0].transitions[0].action
    assert spec is not None
    async with session_scope() as session:
        project_row = await session.get(Project, pid)
        item = await session.get(WorkItem, item_id)
        assert project_row is not None and item is not None
        proposed = await propose_for_transition(
            session,
            project_row,
            item,
            spec.model_dump(mode="json", by_alias=True, exclude_none=True),
            transition="t-grant",
            attempt=1,
            workflow_id="wi-g",
        )
    return proposed, item_id


async def test_the_responsible_person_cannot_approve_an_excluding_action(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    graph: Any,  # noqa: F811
) -> None:
    pid = project["id"]
    await _member(client, LEA, "approver", [])
    await _member(client, CAP, "approver", [])
    proposed, _ = await _proposal(client, pid, LEA)
    assert proposed.approval["excluded"] == [LEA, "{{ work_item.responsible }}"], "rendered when proposed"
    path = f"/api/v1/projects/{pid}/actions/{proposed.id}"

    holder = await _decide_action(app, LEA, path)
    assert holder.status_code == 403 and "may not decide" in holder.text, holder.text
    admin_is_not_the_holder = await _decide_action(app, CAP, path)
    assert admin_is_not_the_holder.status_code == 200, admin_is_not_the_holder.text


async def test_a_hand_over_does_not_lift_the_exclusion(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    graph: Any,  # noqa: F811
) -> None:
    pid = project["id"]
    for email in (LEA, MAX, CAP):
        await _member(client, email, "approver", [])
    proposed, item_id = await _proposal(client, pid, LEA)
    path = f"/api/v1/projects/{pid}/actions/{proposed.id}"
    await _hold(item_id, MAX, state="accepted")  # handed over before the decision

    assert (await _decide_action(app, LEA, path)).status_code == 403, "the holder at the proposal"
    assert (await _decide_action(app, MAX, path)).status_code == 403, "the holder at the decision"
    assert (await _decide_action(app, CAP, path)).status_code == 200


async def test_an_item_nobody_held_excludes_nobody(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    graph: Any,  # noqa: F811
) -> None:
    pid = project["id"]
    await _member(client, LEA, "approver", [])
    proposed, item_id = await _proposal(client, pid, None)
    assert proposed.approval["excluded"] == ["{{ work_item.responsible }}"]
    await _hold(item_id, None)
    approved = await _decide_action(app, LEA, f"/api/v1/projects/{pid}/actions/{proposed.id}")
    assert approved.status_code == 200, approved.text


# ── the validator ──


@pytest.mark.parametrize(
    ("approval", "code"),
    [
        ('excluded: ["{{ work_item.responsible }}"]', None),
        ('excluded: ["{{ work_item.responsible }} and more"]', "action.approval_template"),
        ('excluded: ["{{ work_item.initiator }}"]', "action.approval_template"),
        ('approvers: [{role: approver, group: "{{ work_item.responsible }}"}]', "action.approval_template"),
    ],
)
def test_the_validator_takes_the_responsible_template_only_alone_in_an_exclusion(
    approval: str, code: str | None
) -> None:
    from tranibor_core.dsl import parse_workflow

    yaml = EXCLUDING.replace('excluded: ["{{ work_item.responsible }}"]', approval)
    if "approvers:" in approval:
        yaml = EXCLUDING.replace(
            'approvers: [{role: approver}]\n        excluded: ["{{ work_item.responsible }}"]', approval
        )
    _, report = parse_workflow(yaml, strict=False)
    codes = {issue.code for issue in report.errors}
    assert (code in codes) if code else not codes, report.as_dict()


def test_a_step_addressed_to_the_responsible_person_without_a_group_is_warned() -> None:
    from tranibor_core.dsl import parse_workflow

    _, alone = parse_workflow(RESPONSIBLE_ONLY, strict=False)
    assert [w.code for w in alone.warnings] == ["actor.responsible_without_group"], alone.as_dict()
    _, grouped = parse_workflow(RESPONSIBLE_THEN_GROUP, strict=False)
    assert not grouped.warnings, grouped.as_dict()


# ── the ceiling of an exclusion ──


def test_the_ceiling_is_the_contracts() -> None:
    from tranibor_api.schemas.actions import ApprovalSpec
    from tranibor_api.services.actions import MAX_EXCLUDED

    (maximum,) = [
        m.max_length for m in ApprovalSpec.model_fields["excluded"].metadata if hasattr(m, "max_length")
    ]
    assert maximum == MAX_EXCLUDED


def test_the_holder_added_to_a_full_exclusion_is_refused_and_a_ceiling_one_passes() -> None:
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services.actions import MAX_EXCLUDED, rendered_approval

    people = [f"p{n}@northwind.dev" for n in range(MAX_EXCLUDED - 1)]
    at_the_ceiling = rendered_approval(
        {"excluded": [*people[:-1], "{{ work_item.responsible }}"]}, {}, responsible=LEA
    )
    assert len(at_the_ceiling["excluded"]) == MAX_EXCLUDED - 1 + 1, at_the_ceiling
    full = rendered_approval({"excluded": [*people, "{{ work_item.responsible }}"]}, {}, responsible=None)
    assert len(full["excluded"]) == MAX_EXCLUDED, "nobody holds it: the template alone, no address added"
    with pytest.raises(EffectRefused, match="more than"):
        rendered_approval({"excluded": [*people, "{{ work_item.responsible }}"]}, {}, responsible=LEA)


# ── the validation warning ──


async def test_the_responsible_template_is_not_an_unknown_person_but_a_real_unknown_one_still_is(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    path = f"/api/v1/projects/{project['id']}/workflows/validate"
    templated = (await client.post(path, json={"yaml": RESPONSIBLE_THEN_GROUP})).json()
    assert templated["valid"] is True, templated
    assert "actor.user_unknown" not in [w["code"] for w in templated["warnings"]], templated

    stranger = RESPONSIBLE_THEN_GROUP.replace("{{ work_item.responsible }}", "nobody@elsewhere.dev")
    codes = [w["code"] for w in (await client.post(path, json={"yaml": stranger})).json()["warnings"]]
    assert "actor.user_unknown" in codes, codes
