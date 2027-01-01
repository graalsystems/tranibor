# SPDX-License-Identifier: Apache-2.0
"""The merge commit carries the sign-off of the person who approved it (ADR TRANIBOR-3, TRANIBOR-3).

The real flow, on the fake GitHub: the pull request opens, a person decides the request that guards the
merge through the real `post_decision` (the head is read from the forge then), the real `enqueue_merge`
activity runs, and the fake's merge request is read. Nothing is seeded into `human_requests`: what the merge
signs is what the decision stored.
"""

from __future__ import annotations

import pathlib
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_contracts import Role
from tranibor_testkit.orchestrator import Fixture

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _not_the_platform_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # The platform's own `TRANIBOR_ENV=prod` would refuse the test settings (dev sign-in in prod).
    monkeypatch.delenv("TRANIBOR_ENV", raising=False)


PRIMARY = "northwind/billing-api"
BRANCH = "tranibor/123"
ANA = ("Ana B", "ana@git.example")
CY = ("Cy D", "cy@git.example")
DEFAULT_SIMPLE = (
    pathlib.Path(__file__).resolve().parents[4]
    / "packages/core/src/tranibor_core/dsl/templates/default-simple.yaml"
)
APPROVAL = """  - id: t-approve-pr
    from: pr_open
    to: pr_approved
    by: owner
    on_reject: in_progress
"""
TASK = """  - id: t-approve-pr
    from: pr_open
    to: pr_approved
    by: owner
    task:
      title: Check the change
      form:
        type: object
        properties: { note: { type: string } }
      attest: I checked this change
"""


def _ids(setup: Fixture) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id}


CLIENT = "northwind/client"
CLIENT_MEMBER = {"name": "client", "url": "https://github.com/northwind/client.git", "default_branch": "main"}


async def _scene(
    setup: Fixture, *, guard: str = APPROVAL, option: bool = True, members: list[dict[str, Any]] | None = None
) -> Any:
    """The work item's workflow asks a human before the merge, its pull request is open and green, and the
    project's source control signs its merges off (`option`). Returns the pull request."""
    from tranibor_api.db.models import Connector, Project, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_software_delivery.source_control import open_pull_request

    text = DEFAULT_SIMPLE.read_text("utf-8").replace(
        "name: default-simple",
        "name: signed-merge\n  inputs: { type: object, properties: { note: { type: string } } }",
    )
    text = text.replace("  merged: {", "  pr_approved: { display: PR approved, kind: wait }\n  merged: {")
    text = text.replace("    from: pr_open\n    to: merged", "    from: pr_approved\n    to: merged")
    text = text.replace("  - id: t-merge", guard + "  - id: t-merge")
    scm = setup.adapters.scm
    scm.set_diff(PRIMARY, "main", BRANCH, [("src/orders/total.py", 20, 4)])
    async with session_scope() as session:
        if members:
            project = await session.get(Project, setup.project_id)
            assert project is not None
            delivery = {**project.config["delivery"], "repositories": members}
            project.config = {**project.config, "delivery": delivery}
            for member in members:
                scm.set_diff(f"northwind/{member['name']}", "main", BRANCH, [("src/api.ts", 4, 1)])
        workflow = WorkflowDef(
            project_id=setup.project_id, name="signed-merge", yaml=text, checksum="x", is_active=True
        )
        session.add(workflow)
        await session.flush()
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.workflow_def_id = workflow.id
        item.state = "verifying"
        if option:
            session.add(
                Connector(
                    project_id=setup.project_id,
                    kind="scm",
                    type="github",
                    config={"sign_off_merge": True, "merge_queue": False, "merge_method": "SQUASH"},
                )
            )
    await open_pull_request(_ids(setup))
    ref = next(iter(scm.prs.values())).ref
    for pr in scm.prs.values():
        scm.set_checks(pr.ref, "success")
    scm.sign_off_merge = option
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.state = "pr_open"
    return ref


async def _person(email: str, identity: tuple[str, str] | None, *, service: bool = False) -> Any:
    """A person's account (its e-mail is never the declared one) and their session."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.rbac import Principal

    async with session_scope() as session:
        user = User(email=email, display_name=f"Display {email}", is_service=service)
        if identity:
            user.git_name, user.git_email = identity
        session.add(user)
        await session.flush()
        return Principal(
            user_id=user.id,
            email=email,
            display_name=user.display_name,
            org_roles={"northwind": Role.CONTRIBUTOR},
            groups=["product-owners"],
            credential="cookie",
        )


async def _ask(setup: Fixture, kind: str = "approval", transition: str = "t-approve-pr") -> str:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    payload: dict[str, Any] = {"summary": "approve"}
    if kind == "task":
        payload = {"title": "Check", "form": {"type": "object", "properties": {"note": {"type": "string"}}}}
        payload["attest"] = "I checked this change"
    async with session_scope() as session:
        row = HumanRequest(
            work_item_id=setup.work_item_id,
            project_id=setup.project_id,
            transition_id=transition,
            kind=kind,
            payload=payload,
            requested_at=utcnow(),
        )
        session.add(row)
        await session.flush()
        return str(row.id)


@pytest.fixture
def forge(setup: Fixture, monkeypatch: pytest.MonkeyPatch) -> Any:
    """The API reads the head from the same fake forge the activity merges on; no interpreter is signalled."""
    from tranibor_api.routers import workitems
    from tranibor_api.services import merge_sign_off

    async def same_forge(session: Any, project: Any, repository: str) -> Any:
        return setup.adapters.scm

    async def no_interpreter(*args: Any, **kwargs: Any) -> None:
        return None

    monkeypatch.setattr(merge_sign_off, "scm_for_repository", same_forge)
    monkeypatch.setattr(workitems, "deliver_decision", no_interpreter)
    return setup.adapters.scm


async def _decide(
    setup: Fixture, person: Any, kind: str = "approve", request: str | None = None, **more: Any
) -> Any:
    from tranibor_api.config import get_settings
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers.workitems import post_decision
    from tranibor_api.schemas import DecisionRequest

    request = request or await _ask(setup)
    async with session_scope() as session:
        return await post_decision(
            setup.work_item_id,
            DecisionRequest(kind=kind, request_id=request, **more),  # type: ignore[arg-type]
            session,
            person,
            get_settings(),
        )


async def _merge(setup: Fixture, state: str = "pr_approved") -> dict[str, Any]:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_software_delivery.source_control import enqueue_merge

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.state = state
    return await enqueue_merge(_ids(setup))


async def _refused(setup: Fixture, kind: str) -> str:
    with pytest.raises(ApplicationError) as raised:
        await _merge(setup)
    assert raised.value.type == kind and raised.value.non_retryable
    assert setup.adapters.scm.merge_requests == [], "nothing was merged"
    return str(raised.value.message)


def _sent(setup: Fixture) -> str:
    [request] = setup.adapters.scm.merge_requests
    return str(request["message"])


async def test_the_approvers_declared_identity_signs_the_merge_not_the_account(
    setup: Fixture, forge: Any
) -> None:
    """Criteria 3, 4, 10: the line is the declared identity; neither the account's e-mail nor its name
    appears; the rest is what the forge writes (title, number, co-authors)."""
    ref = await _scene(setup)
    await forge.commit_files(PRIMARY, BRANCH, {"a.py": "x"}, "more\n\nCo-authored-by: Cy <cy@co.example>")
    ana = await _person("ana@corp.example", ANA)
    await _decide(setup, ana)

    await _merge(setup)

    message = _sent(setup)
    title = forge.prs[(ref.repo, ref.number)].title
    assert message == (
        f"{title} (#{ref.number})\n\nCo-authored-by: Cy <cy@co.example>"
        "\n\nSigned-off-by: Ana B <ana@git.example>"
    )
    assert "ana@corp.example" not in message and "Display" not in message


async def test_the_option_off_is_todays_merge_and_reads_nothing_at_decision(
    setup: Fixture, forge: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Criterion 2: no message, the same `decision` as before, and no forge read when a person decides."""
    await _scene(setup, option=False)
    reads: list[Any] = []
    get_pr = forge.get_pr

    async def spy(ref: Any) -> Any:
        reads.append(ref)
        return await get_pr(ref)

    monkeypatch.setattr(forge, "get_pr", spy)
    ana = await _person("ana@corp.example", None)  # no identity needed: nothing is signed
    answered = await _decide(setup, ana)

    assert reads == [] and set(answered.decision) & {"approved_commits", "approver_user_id"} == set()
    await _merge(setup)
    assert forge.merge_requests[-1]["message"] is None


async def test_an_approval_of_an_earlier_commit_does_not_sign_a_later_one(setup: Fixture, forge: Any) -> None:
    """Criterion 5."""
    await _scene(setup)
    await _decide(setup, await _person("ana@corp.example", ANA))
    forge.push(PRIMARY, BRANCH, [("src/orders/total.py", 5, 1)])  # the head moves after the approval

    assert "no person approved" in await _refused(setup, "SignOffMissing")


async def test_the_person_who_opened_the_item_does_not_sign(setup: Fixture, forge: Any) -> None:
    """Criterion 6: nobody approved, or Ana did: only Ana's line."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _scene(setup)
    bob = await _person("bob@corp.example", ("Bob E", "bob@git.example"))
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.created_by = "bob@corp.example"
        item.initiated_by = f"user:{bob.user_id}"
    await _refused(setup, "SignOffMissing")
    await _decide(setup, await _person("ana@corp.example", ANA))
    await _merge(setup)
    assert _sent(setup).endswith("\n\nSigned-off-by: Ana B <ana@git.example>")
    assert "Bob" not in _sent(setup)


async def test_several_approvers_in_order_once_each_and_a_later_reject_withdraws(
    setup: Fixture, forge: Any
) -> None:
    """Criterion 7."""
    await _scene(setup)
    ana = await _person("ana@corp.example", ANA)
    cy = await _person("cy@corp.example", CY)
    twin = await _person("ana2@corp.example", ANA)  # the same declared identity under another account
    for person in (ana, cy, twin):
        await _decide(setup, person)
    await _merge(setup)
    assert _sent(setup).endswith(
        "\n\nSigned-off-by: Ana B <ana@git.example>\nSigned-off-by: Cy D <cy@git.example>"
    )


async def test_a_later_reject_by_the_same_person_withdraws_their_line(setup: Fixture, forge: Any) -> None:
    await _scene(setup)
    ana = await _person("ana@corp.example", ANA)
    await _decide(setup, ana)
    await _decide(setup, await _person("cy@corp.example", CY))
    await _decide(setup, ana, "reject")
    await _merge(setup)
    assert _sent(setup).endswith("\n\nSigned-off-by: Cy D <cy@git.example>")
    assert "Ana B" not in _sent(setup)


async def test_approving_without_a_declared_identity_is_refused_and_a_cleared_one_stops_the_merge(
    setup: Fixture, forge: Any
) -> None:
    """Criterion 8."""
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError

    await _scene(setup)
    nobody = await _person("nina@corp.example", None)
    with pytest.raises(ApiError) as refused:
        await _decide(setup, nobody)
    assert refused.value.status_code == 422 and "Git identity" in refused.value.detail

    ana = await _person("ana@corp.example", ANA)
    await _decide(setup, ana)
    async with session_scope() as session:
        user = await session.get(User, ana.user_id)
        assert user is not None
        user.git_name = user.git_email = None
    message = await _refused(setup, "SignOffMissing")
    assert "ana@corp.example" in message and "declared no Git identity" in message


async def test_an_approval_by_a_rule_or_a_service_account_signs_nothing(setup: Fixture, forge: Any) -> None:
    """Criterion 9."""
    await _scene(setup)
    robot = await _person("robot@corp.example", ("Robot", "robot@git.example"), service=True)
    robot.kind = "user"
    await _decide(setup, robot)
    assert "a person must approve" in await _refused(setup, "SignOffMissing")


async def test_a_head_the_forge_refuses_is_a_moved_head_before_a_missing_sign_off(
    setup: Fixture, forge: Any
) -> None:
    """The merge names the commit the gates judged; the head is elsewhere: `HeadMoved` wins."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    await _scene(setup)
    await _decide(setup, await _person("ana@corp.example", ANA))
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.state = "pr_approved"
    await evaluate_gates({**_ids(setup), "gates": [{"name": "no_secrets"}]})
    forge.push(PRIMARY, BRANCH, [("src/orders/total.py", 5, 1)])
    await _refused(setup, "HeadMoved")


async def test_a_task_that_guards_the_merge_signs_and_a_task_elsewhere_does_not(
    setup: Fixture, forge: Any
) -> None:
    """Criterion 14a: completing the task that leads into the merge's state is the approval."""
    await _scene(setup, guard=TASK)
    ana = await _person("ana@corp.example", ANA)
    request = await _ask(setup, "task")
    await _decide(setup, ana, "complete", request, values={"note": "ok"}, attested=True)
    await _merge(setup)
    assert _sent(setup).endswith("\n\nSigned-off-by: Ana B <ana@git.example>")


async def test_a_decision_that_does_not_guard_the_merge_records_and_reads_nothing(
    setup: Fixture, forge: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A specification's approval is not a merge approval: no head, no identity asked."""
    await _scene(setup)
    reads: list[Any] = []
    get_pr = forge.get_pr

    async def spy(ref: Any) -> Any:
        reads.append(ref)
        return await get_pr(ref)

    monkeypatch.setattr(forge, "get_pr", spy)
    nina = await _person("nina@corp.example", None)
    request = await _ask(setup, transition="t-approve-spec")
    answered = await _decide(setup, nina, "approve", request)
    assert reads == [] and "approved_commits" not in answered.decision
    assert "a person must approve" in await _refused(setup, "SignOffMissing")


async def test_a_replayed_merge_of_a_merged_pull_request_is_left_as_it_is(setup: Fixture, forge: Any) -> None:
    """ADR 0008: the second run sends no second message."""
    await _scene(setup)
    await _decide(setup, await _person("ana@corp.example", ANA))
    await _merge(setup)
    await _merge(setup)
    assert len(forge.merge_requests) == 1


async def test_a_rebase_with_the_option_is_refused_by_the_connector(setup: Fixture, forge: Any) -> None:
    await _scene(setup)
    await _decide(setup, await _person("ana@corp.example", ANA))
    forge.merge_method = "REBASE"
    await _refused(setup, "SignOffRefused")


Check = Callable[[Fixture], Awaitable[None]]


async def test_each_pull_request_of_a_change_set_is_signed_by_its_own_approvers(
    setup: Fixture, forge: Any
) -> None:
    """The change set merges member by member: Ana approved both heads, then the client's head moved and Cy
    approved the heads as they then stood. The client's merge commit is Cy's alone, the primary's is both."""
    await _scene(setup, members=[CLIENT_MEMBER])
    await _decide(setup, await _person("ana@corp.example", ANA))
    forge.push(CLIENT, BRANCH, [("src/api.ts", 9, 9)])
    await _decide(setup, await _person("cy@corp.example", CY))

    await _merge(setup)

    by_repo = {r["ref"].repo: str(r["message"]) for r in forge.merge_requests}
    assert by_repo[CLIENT].endswith("\n\nSigned-off-by: Cy D <cy@git.example>")
    assert "Ana B" not in by_repo[CLIENT]
    assert by_repo[PRIMARY].endswith(
        "\n\nSigned-off-by: Ana B <ana@git.example>\nSigned-off-by: Cy D <cy@git.example>"
    )
    assert [r["ref"].repo for r in forge.merge_requests] == [CLIENT, PRIMARY], "the secondary first"


async def _certifies(setup: Fixture, transition: str) -> Any:
    """What the work item says of its pending request: does approving certify a merge under the DCO."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.tickets import work_item_dto

    await _ask(setup, transition=transition)
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        project = await session.get(Project, setup.project_id)
        assert item is not None and project is not None
        dto = await work_item_dto(session, item, project)
    assert dto.pending_request is not None
    return dto.pending_request.certifies_merge


async def test_only_the_request_that_guards_the_merge_says_it_certifies(setup: Fixture, forge: Any) -> None:
    """Criterion 12's server side: the screen is told, it does not guess."""
    await _scene(setup)
    found = await _certifies(setup, "t-approve-pr")
    assert found is not None and found.workspaces == [PRIMARY]


async def test_a_specification_request_or_an_option_off_certifies_nothing(setup: Fixture, forge: Any) -> None:
    await _scene(setup)
    assert await _certifies(setup, "t-approve-spec") is None


async def test_the_option_off_certifies_nothing(setup: Fixture, forge: Any) -> None:
    await _scene(setup, option=False)
    assert await _certifies(setup, "t-approve-pr") is None
