# SPDX-License-Identifier: Apache-2.0
"""A workflow publishes an output to the audience it declares when a step is accepted (S95-12, ADR 0295 §14).

It does by itself what a person would otherwise do by hand, so what is proved here is mostly what it may not
do: act for nobody, or for a person who does not read the ticket now; name an audience that person could not;
confirm a restricted content; undo what the owner of the copy undid; do it twice. A refusal is told on the
ticket, and is never an error of the step.

Who calls it, and when a step is accepted, are the orchestrator's: `apps/orchestrator/tests/
test_workflow_publications.py`. The whole module runs a second time on PostgreSQL under row-level security
(`TRANIBOR_TEST_SUITE_ON_POSTGRES=1`).
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, update
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_contracts import wire

from .kits.assistant_data import plugin_copy
from .kits.assistant_memory import _assistant
from .kits.person_artifacts import _ids, _revisions, _rows
from .kits.shared_outputs import (
    API,
    KEY,
    OTHER,
    OUTSIDE,
    OWNER,
    READER,
    TITLE,
    V1,
    V2,
    Enter,
    Ticket,
    a_ticket,
    copies,
    file_output,
    mark,
    output,
    person,
    reads_it,
    reads_nothing,
    restricted_base,
    setting,
    share,
    shared,
)
from .kits.workflow_publications import (
    APPROVED,
    WORKFLOW,
    RefusingStore,
    grants,
    responsible,
    sentences,
    started_by,
    step,
    told,
)
from .test_knowledge_rights import _checkout, _shape

ACTS = {"projects": {"billing-api": "contributor"}}
SOLO = "solo@northwind.dev"
GROUPS = f"{API}/orgs/northwind/groups"


@pytest.fixture
def offline(tmp_path: Path) -> Iterator[Path]:
    """An assistant whose erasure by user reaches no service of its own."""
    yield from plugin_copy(tmp_path, "by_user")


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


@pytest.fixture
async def enter(client: AsyncClient, admin: str) -> AsyncIterator[Enter]:
    async with AsyncExitStack() as stack:

        async def entered(email: str, **shape: Any) -> AsyncClient:
            return await stack.enter_async_context(person(client, email, **shape))

        yield entered


@pytest.fixture
async def ticket(client: AsyncClient, project: dict[str, Any]) -> Ticket:
    """A work item of `billing-api` with one output, `report`, at version 1; `checkout-web` beside it."""
    await _checkout(client)
    made = await a_ticket(project)
    await output(made, V1)
    return made


async def _user(email: str) -> str:
    return (await _ids(email))[1]


async def _audited(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog

    return await _rows(AuditLog, action=action)


async def _the_copy() -> Any:
    (head,) = await copies()
    return head


# ───────────────────────── the acceptance line: shared when the step ends, once ─────────────────────────


async def test_the_audience_reads_the_new_version_and_nothing_of_the_ticket(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    org_id, owner_id = await _ids(OWNER)
    assert (await reader.get(ticket.url())).status_code == 403

    done = await step(ticket, store, "organisation")
    assert done == {"published": [{"type": "org"}], "refused": {}}
    head = await _the_copy()
    assert (head.owner_user_id, head.name, head.published_version) == (owner_id, "report", 1)
    assert await grants() == {(owner_id, "org", org_id)}
    await reads_it(reader, head.id, V1)
    for path in (f"/artifacts/{head.id}", f"/artifacts/{head.id}/versions/1/content", "/me/artifacts/shared"):
        answered = await reader.get(f"{API}{path}")
        for secret in (*ticket.secrets, WORKFLOW):
            assert secret not in answered.text, f"a reader is told {secret!r}"
    assert (await reader.get(ticket.url())).status_code == 403, "the ticket stays closed to them"

    # The owner finds it among their artifacts, sees who shared it, and withdraws it like any other.
    listed = (await owner.get(f"{API}/me/artifacts")).json()["items"]
    assert [(each["id"], each["shared"]) for each in listed] == [(head.id, True)]
    (grant,) = (await owner.get(f"{API}/artifacts/{head.id}/grants")).json()["grants"]
    assert grant["created_by"] == f"workflow:{WORKFLOW}"
    assert (await owner.delete(f"{API}/artifacts/{head.id}/grants/{grant['id']}")).status_code == 204
    await reads_nothing(reader, head.id)


async def test_a_later_version_is_published_at_the_same_address(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    await step(ticket, store)
    head = await _the_copy()
    await output(ticket, V2)
    await reads_it(reader, head.id, V1)  # written, and not published until a step that publishes it
    await step(ticket, store, key="step-2")
    assert (await _the_copy()).id == head.id
    await reads_it(reader, head.id, V2, version=2)
    assert await told(ticket) == [("published", "responsible"), ("published", "owner")]


async def test_a_step_replayed_retried_or_taken_again_shares_once(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The activity run twice (the same key), and another attempt of the step that wrote the same content
    (another key): one version, one grant, one audit row, one event."""
    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await file_output(ticket, store)
    for name in ("report", "deck"):
        first = await step(ticket, store, "project", "organisation", name=name)
        assert len(first["published"]) == 2
        for key in ("step-1", "step-1", "step-2"):
            again = await step(ticket, store, "project", "organisation", name=name, key=key)
            assert again == {"published": [], "refused": {}}
        await output(ticket, V1)  # the run wrote the same content: no new version
    heads = await copies()
    assert sorted(head.name for head in heads) == ["deck", "report"]
    for head in heads:
        assert len(await _revisions(head.id)) == 1
    assert len(await grants()) == 2 and len(await _audited("artifact.share")) == 4
    assert await _audited("artifact.publish") == []
    assert await told(ticket) == [("published", "responsible")] * 2
    # The second time the version moves: one publication, and one row of it.
    await output(ticket, V2)
    for key in ("step-3", "step-3"):
        await step(ticket, store, "project", "organisation", key=key)
    assert len(await _audited("artifact.publish")) == 1 and len(await told(ticket)) == 3


async def test_the_audit_says_the_workflow_published_it_and_for_whom(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await step(ticket, store, "project")
    await output(ticket, V2)
    await step(ticket, store, "project", key="step-2", transition="approve")
    owner_id = await _user(OWNER)
    (made,), (moved,), (kept,) = [
        await _audited(f"artifact.{action}") for action in ("share", "publish", "keep")
    ]
    for row, transition, basis in (
        (made, "write", "responsible"),
        (kept, "write", "responsible"),
        (moved, "approve", "owner"),
    ):
        assert (row.actor_id, row.actor_kind) == (None, "system"), "no person made this gesture"
        said = {
            key: row.payload[key]
            for key in ("by", "workflow", "workflow_version", "transition", "run", "on_behalf_of", "basis")
        }
        assert said == {
            "by": "workflow",
            "workflow": WORKFLOW,
            "workflow_version": 3,
            "transition": transition,
            "run": "run-heronledger-1",
            "on_behalf_of": owner_id,
            "basis": basis,
        }
    assert (made.payload["work_item"], made.payload["source_version"]) == (KEY, 1)
    assert moved.payload["source_version"] == 2


# ───────────────────────── the version that was accepted, and no other ─────────────────────────


async def test_a_version_written_after_the_acceptance_is_not_published(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """Nobody accepted it. The same step tried again, later still, publishes the accepted one too, and no step
    moves the readers back from a newer version that was accepted."""
    from tranibor_api.db.models import OutputPublication

    await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    await output(ticket, V2)
    assert (await step(ticket, store, version=1))["published"] == [{"type": "org"}]
    head = (await _the_copy()).id
    await reads_it(reader, head, V1)
    await output(ticket, "# Report\n\nThe third, nobody read it.\n")
    assert await step(ticket, store, version=1) == {"published": [], "refused": {}}
    await reads_it(reader, head, V1)
    assert len(await _revisions(head)) == 1
    assert (await sentences(ticket))[-1][0] == "version 1 of report was published to the organisation"

    await step(ticket, store, key="step-2", version=2)
    await reads_it(reader, head, V2, version=2)
    # An attempt of the first step that ends late: to its audience, nothing; to another, what is read now.
    assert await step(ticket, store, "organisation", "project", version=1) == {
        "published": [{"type": "project"}],
        "refused": {},
    }
    assert (await _the_copy()).published_version == 2 and len(await _revisions(head)) == 2
    assert (await sentences(ticket))[-1][0] == "version 2 of report was published to the project"
    (row,) = await _rows(OutputPublication)
    assert row.version == 2, "the late attempt does not lower what the workflow published"


async def test_an_accepted_version_that_is_gone_or_restricted_is_not_replaced_by_the_next(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await output(ticket, V2)
    first = (ArtifactRecord.work_item_id == ticket.id, ArtifactRecord.version == 1)
    async with session_scope(orgs="*") as session:
        await session.execute(update(ArtifactRecord).where(*first).values(restricted=True))
    assert list((await step(ticket, store, version=1))["refused"]) == ["restricted_confirmation_required"]
    async with session_scope(orgs="*") as session:
        await session.execute(delete(ArtifactRecord).where(*first))
    assert list((await step(ticket, store, key="step-2", version=1))["refused"]) == ["version_gone"]
    detail = (await sentences(ticket))[-1][1]
    assert detail is not None and "no other is published in its place" in detail
    assert list((await step(ticket, store, key="step-3", version=None))["refused"]) == ["no_output"]
    assert await copies() == []


async def test_a_version_the_owner_chose_by_hand_is_given_to_nobody_else(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """A head has one published version: shared with the project too, the owner's own choice would be what the
    workflow publishes, and no step accepted it. The next accepted version, newer, is published to both."""
    owner = await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    org_id, owner_id = await _ids(OWNER)
    await output(ticket, V2)
    head = await shared(owner, ticket, None, version=2)
    done = await step(ticket, store, "organisation", "project", version=1)
    assert done == {"published": [], "refused": {"chosen_by_hand": [{"type": "org"}, {"type": "project"}]}}
    assert await grants() == {(owner_id, "org", org_id)}
    await reads_it(reader, head, V2)
    detail = (await sentences(ticket))[-1][1]
    assert detail is not None and "a version its owner chose by hand" in detail

    # Accepted in its turn, the version they chose is given to whom the step names; a newer one moves both.
    done = await step(ticket, store, "organisation", "project", key="step-2", version=2)
    assert done == {"published": [{"type": "project"}], "refused": {}}
    await output(ticket, "# Report\n\nThe third.\n")
    done = await step(ticket, store, "organisation", "project", key="step-3", version=3)
    assert len(done["published"]) == 2 and (await _the_copy()).published_version == 2


async def test_a_version_published_of_another_output_says_nothing_of_this_one(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    for text in ("one", "two"):
        await output(ticket, text, name="minutes")
    assert len((await step(ticket, store, name="minutes", version=2))["published"]) == 1
    await output(ticket, V2)
    await shared(owner, ticket, None, version=2)
    assert list((await step(ticket, store, "project", version=1))["refused"]) == ["chosen_by_hand"]


@pytest.mark.parametrize("decided", ["approve", "reject"])
async def test_an_approval_keeps_the_versions_the_person_approved(
    client: AsyncClient, ticket: Ticket, decided: str
) -> None:
    """Read with their decision, sent to the workflow with it, and kept on the request: only for the outputs
    the transition publishes, and only when they approve."""
    from tranibor_api.db.models import HumanRequest, WorkflowDef, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.temporal import FakeTemporal, get_temporal
    from tranibor_core import utcnow

    path = f"{API}/projects/{ticket.slug}/workflows/approved-report"
    saved = await client.put(path, json={"yaml": APPROVED})
    assert saved.status_code == 200, saved.text
    (definition,) = await _rows(WorkflowDef, name="approved-report")
    await output(ticket, "minutes", name="minutes")

    async def answered(transition: str) -> dict[str, Any]:
        async with session_scope(orgs="*") as session:
            pinned = update(WorkItem).where(WorkItem.id == ticket.id)
            await session.execute(pinned.values(workflow_def_id=definition.id))
            asked = HumanRequest(
                work_item_id=ticket.id,
                project_id=ticket.project_id,
                transition_id=transition,
                kind="approval",
                payload={},
                requested_at=utcnow(),
            )
            session.add(asked)
        answer = await client.post(f"{API}/work-items/{ticket.id}/decisions", json={"kind": decided})
        assert answer.status_code == 202, answer.text
        await output(ticket, V2)  # written before the workflow reads the decision
        fake = get_temporal()
        assert isinstance(fake, FakeTemporal)
        sent = [payload for _, name, payload in fake.signals if name == "human_decision"][-1]
        assert sent["outputs"] == answer.json()["decision"]["outputs"]
        return dict(sent["outputs"])

    assert await answered("read-it") == {}, "this transition publishes nothing"
    assert await answered("approve") == ({"report": 2} if decided == "approve" else {})


# ───────────────────────── who is acting ─────────────────────────


#: Who the ticket names: the responsible person and their state, who started it, who the workflow then acts
#: for (`None`: nobody) and why.
WHO: dict[str, tuple[tuple[str, str] | None, str | None, str | None, str]] = {
    "who accepted it, before who started it": ((OWNER, "accepted"), f"person:{OTHER}", OWNER, "responsible"),
    "an offer is not consent": ((OWNER, "offered"), f"person:{OTHER}", OTHER, "initiator"),
    "an offer alone": ((OWNER, "offered"), None, None, "nobody"),
    "who started it from an assistant": (None, f"mcp:{OTHER}", OTHER, "initiator"),
    "whoever lost the organisation": (
        (SOLO, "accepted"),
        f"person:{OTHER}",
        OTHER,
        "initiator",
    ),
    "whoever no longer reads the project": (("gone@northwind.dev", "accepted"), None, None, "nobody"),
    "a starter who reads nothing now": (None, "person:gone@northwind.dev", None, "nobody"),
    "a starter with a project role only": (None, f"person:{SOLO}", None, "nobody"),
    "a starter without an account": (None, "person:unknown@northwind.dev", None, "nobody"),
    "a machine": (None, "person:robot@northwind.dev", None, "nobody"),
    "a machine account": (None, "machine:robot@northwind.dev", None, "nobody"),
    "a standing subscription": (None, f"subscriber:{OTHER}", None, "nobody"),
    "a schedule": (None, "schedule:nightly", None, "nobody"),
    "the tracker": (None, f"tracker:{OTHER}", None, "nobody"),
    "nobody at all": (None, None, None, "nobody"),
}


@pytest.mark.parametrize("who", sorted(WHO))
async def test_who_the_workflow_acts_for(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, who: str
) -> None:
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    holder, starter, expected, basis = WHO[who]
    await enter(OWNER, **ACTS)
    await enter(OTHER, **ACTS)
    await enter(SOLO, org_role=None, **ACTS)
    await enter("gone@northwind.dev", org_role=None)
    await enter("robot@northwind.dev", org_role="org_admin")
    async with session_scope(orgs="*") as session:
        robot = update(User).where(User.email == "robot@northwind.dev")
        await session.execute(robot.values(is_service=True))
    await responsible(ticket, *(holder or (None,)))
    await started_by(ticket, starter)

    done = await step(ticket, store)
    if expected is None:
        assert done == {"published": [], "refused": {"nobody": [{"type": "org"}]}}
        assert await copies() == [] and await grants() == set()
        assert await told(ticket) == [("not_published", "nobody")]
        ((title, detail),) = await sentences(ticket)
        assert title == "report was not published to the organisation"
        assert detail is not None and "Take charge of the ticket, or share the output by hand" in detail
        return
    assert (await _the_copy()).owner_user_id == await _user(expected)
    assert await told(ticket) == [("published", basis)]
    ((title, detail),) = await sentences(ticket)
    assert title == "version 1 of report was published to the organisation"
    because = {"responsible": "is responsible for", "initiator": "started"}[basis]
    assert detail is not None and f"who {because} the ticket" in detail


@pytest.mark.parametrize("recorded", [True, False])
async def test_a_child_ticket_acts_for_who_started_the_parent_it_records(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, recorded: bool
) -> None:
    """A ticket an action of another project filed carries a key too, which may be another ticket's here: it
    records no parent, acts for nobody and publishes nothing."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core.domain import PARENT

    await enter(OTHER, **ACTS)
    async with session_scope(orgs="*") as session:
        parent = WorkItem(project_id=ticket.project_id, tracker_key="PARENT-1", title="P", state="review")
        parent.initiated_by = f"person:{OTHER}"
        session.add(parent)
        await session.flush()
        if recorded:
            child = await session.get(WorkItem, ticket.id)
            assert child is not None
            child.documents = {**(child.documents or {}), PARENT: {"work_item_id": parent.id}}
    await started_by(ticket, "work_item:PARENT-1")
    done = await step(ticket, store)
    if recorded:
        assert (await _the_copy()).owner_user_id == await _user(OTHER)
    else:
        assert done == {"published": [], "refused": {"nobody": [{"type": "org"}]}}
        assert await copies() == [] and await grants() == set()


async def test_the_readers_keep_one_address_while_its_owner_may_act(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The ticket is handed over between two versions: the next one is published where its readers already
    read, and the new responsible person gets no second copy. Once the first owner no longer reads the
    ticket, the workflow goes on through the new one, at a new address; what the first published is left
    as it is, and does not move."""
    owner = await enter(OWNER, **ACTS)
    await enter(OTHER, **ACTS)
    await responsible(ticket, OWNER)
    await step(ticket, store)
    head = await _the_copy()
    await responsible(ticket, OTHER)
    await output(ticket, V2)
    await step(ticket, store, key="step-2")
    assert [(each.id, each.published_version) for each in await copies()] == [(head.id, 2)]

    await _shape(OWNER, None, {"checkout-web": "viewer"}, [])
    await output(ticket, "# Report\n\nThe third.\n")
    await step(ticket, store, key="step-3")
    by_owner = {each.owner_user_id: each for each in await copies()}
    assert set(by_owner) == {await _user(OWNER), await _user(OTHER)}
    assert by_owner[await _user(OWNER)].published_version == 2
    later = by_owner[await _user(OTHER)]
    assert (later.id != head.id, later.published_version) == (True, 1)
    # ... and it stays with the second, should the first read the ticket again, and act on their own copy.
    await _shape(OWNER, "viewer", {"billing-api": "contributor"}, [])
    await _stop(owner, head.id, "org")
    await output(ticket, "# Report\n\nThe fourth.\n")
    await step(ticket, store, key="step-4")
    versions = {each.owner_user_id: each.published_version for each in await copies()}
    assert versions == {await _user(OWNER): None, await _user(OTHER): 2}


# ───────────────────────── what is never automatic ─────────────────────────


async def test_a_restricted_content_waits_for_a_person(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The owner reads the restricted base, and could confirm: the workflow does not confirm for them. They
    share by hand; the next version of the marked ticket is not published either."""
    owner = await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await restricted_base(client, OWNER)
    await responsible(ticket, OWNER)
    await mark(ticket, "hr")
    done = await step(ticket, store)
    assert done == {"published": [], "refused": {"restricted_confirmation_required": [{"type": "org"}]}}
    assert await copies() == [] and store.objects == {}
    ((title, detail),) = await sentences(ticket)
    assert title == "report was not published to the organisation"
    assert detail is not None and "must share it by hand" in detail
    head = await shared(owner, ticket, None, version=1, confirm_restricted=True)
    await output(ticket, V2)
    assert (await step(ticket, store, key="step-2"))["published"] == []
    await reads_it(reader, head, V1)


async def test_whoever_the_restricted_mark_closes_the_ticket_to_does_not_act(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """They started it, and do not read it now: the ticket asks for somebody who does, not for their
    confirmation."""
    await enter(OWNER, **ACTS)
    await enter(OTHER, **ACTS)
    await restricted_base(client, OTHER)
    await started_by(ticket, f"person:{OWNER}")
    await mark(ticket, "hr")
    assert list((await step(ticket, store))["refused"]) == ["nobody"]


async def test_a_restricted_revision_is_not_published_once_the_mark_is_gone(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import ArtifactRecord
    from tranibor_api.db.session import session_scope

    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    async with session_scope(orgs="*") as session:
        rows = update(ArtifactRecord).where(ArtifactRecord.work_item_id == ticket.id)
        await session.execute(rows.values(restricted=True))
    assert list((await step(ticket, store))["refused"]) == ["restricted_confirmation_required"]
    assert await copies() == []


@pytest.mark.parametrize(
    ("choice", "marked", "reason"),
    [("off", False, "sharing_off"), ("not_restricted", True, "restricted_not_shared")],
)
async def test_the_organisation_s_setting_is_asked_at_each_step(
    client: AsyncClient,
    enter: Enter,
    ticket: Ticket,
    store: FakeObjectStore,
    choice: str,
    marked: bool,
    reason: str,
) -> None:
    await enter(OWNER, **ACTS)
    await restricted_base(client, OWNER)
    await responsible(ticket, OWNER)
    await step(ticket, store, "project")
    head = await _the_copy()
    await output(ticket, V2)
    await setting(choice)
    if marked:
        await mark(ticket, "hr")
    assert await step(ticket, store, "project", key="step-2") == {
        "published": [],
        "refused": {reason: [{"type": "project"}]},
    }
    assert (await _the_copy()).published_version == head.published_version == 1
    assert (await told(ticket))[-1] == ("not_published", reason)


async def test_an_audience_that_is_gone_is_told_and_does_not_hold_the_others(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The group was there when the workflow was saved; it is not when the step ends."""
    await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    to = ({"group": "captains"}, {"group": "{project}-readers"}, "project")
    for slug in ("captains", "billing-api-readers"):
        assert (await client.post(GROUPS, json={"slug": slug, "name": slug})).status_code == 201
        member = {"user_id": await _user(READER)}
        assert (await client.post(f"{GROUPS}/{slug}/members", json=member)).status_code == 201
    assert (await client.delete(f"{GROUPS}/captains")).is_success
    done = await step(ticket, store, *to)
    assert done == {
        "published": [{"type": "group", "group": "billing-api-readers"}, {"type": "project"}],
        "refused": {"unknown_subject": [{"type": "group", "group": "captains"}]},
    }
    await reads_it(reader, (await _the_copy()).id, V1)
    said = await sentences(ticket)
    assert said[0][0] == (
        "version 1 of report was published to the group billing-api-readers and the project"
    )
    assert said[1][0] == "report was not published to the group captains"
    # The same step again tells nothing twice.
    await step(ticket, store, *to)
    assert await sentences(ticket) == said


# ───────────────────────── the owner has the last word ─────────────────────────


async def _stop(owner: AsyncClient, head: str, subject_type: str) -> None:
    held = (await owner.get(f"{API}/artifacts/{head}/grants")).json()["grants"]
    (grant,) = [each for each in held if each["subject_type"] == subject_type]
    assert (await owner.delete(f"{API}/artifacts/{head}/grants/{grant['id']}")).status_code == 204


async def test_what_the_owner_stopped_sharing_stays_so_until_they_share_again(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    org_id, owner_id = await _ids(OWNER)
    await step(ticket, store, "project", "organisation")
    head = (await _the_copy()).id
    await _stop(owner, head, "org")
    await output(ticket, V2)
    done = await step(ticket, store, "project", "organisation", key="step-2")
    assert done == {"published": [{"type": "project"}], "refused": {"withdrawn": [{"type": "org"}]}}
    assert await grants() == {(owner_id, "project", ticket.slug)}
    await reads_nothing(reader, head, 1, 2)
    detail = (await sentences(ticket))[-1][1]
    assert detail is not None and "its owner stopped sharing it" in detail

    again = await share(owner, ticket, None)
    assert again.status_code == 201, again.text
    await output(ticket, "# Report\n\nThe third.\n")
    done = await step(ticket, store, "project", "organisation", key="step-3")
    assert done["refused"] == {} and await grants() == {
        (owner_id, "project", ticket.slug),
        (owner_id, "org", org_id),
    }


@pytest.mark.parametrize("gesture", ["the last grant", "erased"])
async def test_an_owner_who_stopped_altogether_is_not_overruled_by_a_new_audience(
    enter: Enter, ticket: Ticket, store: FakeObjectStore, gesture: str
) -> None:
    """Nobody reads it any more, or the copy is gone: the next step shares it with no audience, not even one
    the workflow did not name before, and no other person is given a copy in the owner's place."""
    owner = await enter(OWNER, **ACTS)
    await enter(OTHER, **ACTS)
    await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    await step(ticket, store, "project")
    head = (await _the_copy()).id
    if gesture == "erased":
        assert (await owner.delete(f"{API}/artifacts/{head}")).status_code == 204
        assert await copies() == []
    else:
        await _stop(owner, head, "project")
    await responsible(ticket, OTHER)
    await output(ticket, V2)
    done = await step(ticket, store, "project", "organisation", key="step-2")
    assert done == {"published": [], "refused": {"withdrawn": [{"type": "project"}, {"type": "org"}]}}
    assert await grants() == set()
    # Shared again by hand with one person: the workflow may publish again, but not to the project, which
    # they took back by name.
    assert (await share(owner, ticket)).status_code == 201
    done = await step(ticket, store, "project", "organisation", key="step-3")
    assert done == {"published": [{"type": "org"}], "refused": {"withdrawn": [{"type": "project"}]}}


async def test_whoever_erased_their_data_is_published_for_no_more(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore, offline: Path
) -> None:
    """The erasure by user takes every copy the person holds (ADR 0295 §14): the next step does not make one
    again in their name, nor through the next person in line."""
    await _assistant(client)
    owner = await enter(OWNER, **ACTS)
    await enter(OTHER, **ACTS)
    await responsible(ticket, OWNER)
    assert (await step(ticket, store, "project", "organisation"))["refused"] == {}
    erased = await owner.delete(f"{API}/me/assistants/northwind/investment-assistant")
    assert erased.status_code == 200 and erased.json()["others"]["artifact_copies"] == 1
    assert await copies() == []
    await responsible(ticket, OTHER)
    for key, again in (("step-2", V1), ("step-3", V2)):
        await output(ticket, again)
        done = await step(ticket, store, "project", "organisation", key=key)
        assert done["published"] == [] and list(done["refused"]) == ["withdrawn"], key
    assert await copies() == [] and await grants() == set()


@pytest.mark.parametrize(
    "spelled", ["captains", *(f"{prefix}northwind:captains" for prefix in wire.GROUP_PREFIXES)]
)
async def test_a_group_the_owner_took_back_stays_so_however_the_workflow_spells_it(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore, spelled: str
) -> None:
    owner = await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    _, owner_id = await _ids(OWNER)
    assert (await client.post(GROUPS, json={"slug": "captains", "name": "Captains"})).status_code == 201
    to = ("project", {"group": spelled}, {"group": "captains"})
    done = await step(ticket, store, *to)
    assert len(done["published"]) == 2 and done["refused"] == {}, "one group, however often it is named"
    await _stop(owner, (await _the_copy()).id, "group")
    await output(ticket, V2)
    done = await step(ticket, store, *to, key="step-2")
    assert [each["type"] for each in done["refused"]["withdrawn"]] == ["group"]
    assert await grants() == {(owner_id, "project", ticket.slug)}


async def test_a_withdrawal_before_the_workflow_ever_published_counts(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    head = await shared(owner, ticket, None)
    await _stop(owner, head, "org")
    assert list((await step(ticket, store))["refused"]) == ["withdrawn"]


async def test_a_version_the_owner_went_back_from_is_not_published_again(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    owner = await enter(OWNER, **ACTS)
    reader = await enter(READER, **OUTSIDE)
    await responsible(ticket, OWNER)
    await step(ticket, store)
    await output(ticket, V2)
    await step(ticket, store, key="step-2")
    head = (await _the_copy()).id
    back = await owner.post(f"{API}/artifacts/{head}/publish", json={"source_version": 1})
    assert back.status_code == 200, back.text
    assert await step(ticket, store, "organisation", "project", key="step-3") == {
        "published": [{"type": "project"}],
        "refused": {},
    }
    await reads_it(reader, head, V1)
    assert (await sentences(ticket))[-1][0] == "version 1 of report was published to the project"


async def test_a_group_that_ended_is_no_withdrawal_of_the_owner(
    client: AsyncClient, enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    created = {"slug": "captains", "name": "Captains"}
    assert (await client.post(GROUPS, json=created)).status_code == 201
    to = {"group": "captains"}
    await step(ticket, store, to)
    assert (await client.delete(f"{GROUPS}/captains")).is_success
    assert await grants() == set()
    assert (await client.post(GROUPS, json=created)).status_code == 201
    done = await step(ticket, store, to, key="step-2")
    assert done == {"published": [{"type": "group", "group": "captains"}], "refused": {}}


# ───────────────────────── what cannot be published, and what fails ─────────────────────────


async def test_an_output_that_is_not_there_or_is_no_document_is_told(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await output(ticket, {"Period": "May"}, name="facts", types={"facts": "keyvalue"})
    assert list((await step(ticket, store, name="minutes"))["refused"]) == ["no_output"]
    assert list((await step(ticket, store, name="facts"))["refused"]) == ["type"]
    await responsible(ticket, None)
    assert list((await step(ticket, store, key="step-2", name="facts"))["refused"]) == ["type"], (
        "nobody could share it: the ticket does not ask for somebody"
    )
    assert await copies() == []


async def test_a_store_that_does_not_answer_is_an_error_to_try_again(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """The one case that raises: nothing is written, the same step tried again publishes, and only when every
    attempt failed is the ticket told."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.workflow_publications import Step, publication_failed
    from tranibor_contracts import Publication

    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await file_output(ticket, store)
    refusing = RefusingStore()
    refusing.objects = store.objects
    with pytest.raises(ApiError):
        await step(ticket, refusing, name="deck")
    assert await copies() == [] and await told(ticket) == []

    async def gave_up(key: str) -> None:
        async with session_scope(orgs="*") as session:
            at = Step(ticket.id, WORKFLOW, 3, "write", key)
            to = Publication.model_validate({"to": ["project"]})
            await publication_failed(session, at, "deck", to, "the store does not answer")

    await gave_up("step-1")
    await gave_up("step-1")
    assert await told(ticket) == [("not_published", "failed")]
    ((title, detail),) = await sentences(ticket)
    assert title == "deck was not published to the project"
    assert detail is not None and "The ticket went on" in detail
    # An attempt that published and whose answer was lost is not told as a failure.
    await step(ticket, store, name="deck", key="step-2")
    await gave_up("step-2")
    assert await told(ticket) == [("not_published", "failed"), ("published", "responsible")]


async def test_every_reason_has_its_sentence() -> None:
    from tranibor_api.services import artifact_grants, workflow_publications
    from tranibor_api.services.tickets import NOT_PUBLISHED

    reasons = {
        workflow_publications.NOBODY,
        workflow_publications.WITHDRAWN,
        workflow_publications.NO_OUTPUT,
        workflow_publications.VERSION_GONE,
        workflow_publications.CHOSEN_BY_HAND,
        workflow_publications.FAILED,
        artifact_grants.SHARING_OFF,
        artifact_grants.RESTRICTED_NOT_SHARED,
        artifact_grants.CONFIRMATION_REQUIRED,
        artifact_grants.UNKNOWN_SUBJECT,
        artifact_grants.TOO_MANY,
        "type",
        "handed",
        "too_large",
        "too_many",
    }
    assert reasons == set(NOT_PUBLISHED)


async def test_the_timeline_says_it_in_the_words_of_the_contract(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    """A refusal is no error: only a publication that failed is one."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.workflow_publications import Step, publication_failed
    from tranibor_contracts import Publication, load_openapi

    owner = await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await step(ticket, store, "organisation", {"group": "nobody-carries"})
    async with session_scope(orgs="*") as session:
        failed = Step(ticket.id, WORKFLOW, 3, "write", "step-2", None)
        await publication_failed(session, failed, "report", Publication(to=["project"]), "timed out")
    answered = await owner.get(f"{API}/work-items/{ticket.id}/timeline")
    assert answered.status_code == 200, answered.text
    kinds = [each["kind"] for each in answered.json()["items"] if "published" in each["title"]]
    assert kinds == ["publication", "publication", "error"]
    entry = load_openapi()["components"]["schemas"]["TimelineEntry"]
    assert set(kinds) <= set(entry["properties"]["kind"]["enum"])


async def test_the_events_carry_no_content_and_no_title(
    enter: Enter, ticket: Ticket, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import Event

    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await step(ticket, store, "organisation", {"group": "nobody-carries"})
    said = [row.payload for row in await _rows(Event, work_item_id=ticket.id) if "output_" in row.type]
    assert len(said) == 2
    for payload in said:
        assert "MARMOTFALCON" not in str(payload) and TITLE not in str(payload)


async def test_the_mark_goes_with_the_ticket(enter: Enter, ticket: Ticket, store: FakeObjectStore) -> None:
    from tranibor_api.db.models import OutputPublication, Run, WorkItem
    from tranibor_api.db.session import session_scope

    await enter(OWNER, **ACTS)
    await responsible(ticket, OWNER)
    await step(ticket, store)
    (row,) = await _rows(OutputPublication)
    assert (row.name, row.workflow, row.version, row.withdrawn) == ("report", WORKFLOW, 1, [])
    async with session_scope(orgs="*") as session:
        await session.execute(delete(Run).where(Run.work_item_id == ticket.id))
        await session.execute(delete(WorkItem).where(WorkItem.id == ticket.id))
    assert await _rows(OutputPublication) == []


# ───────────────────────── when the workflow is saved ─────────────────────────


def _definition(*to: Any, name: str = "monthly-report") -> str:
    """A workflow whose writer's step publishes its report to these audiences; without any, the same one
    with no `publish`."""
    import yaml

    write: dict[str, Any] = {
        "id": "write",
        "from": "todo",
        "to": "written",
        "by": "writer",
        "outputs": ["report"],
    }
    if to:
        write["publish"] = {"report": {"to": list(to)}}
    document = {
        "apiVersion": "tranibor/v1",
        "kind": "Workflow",
        "metadata": {"name": name, "version": 1},
        "actors": {"writer": {"type": "agent", "role": "refiner"}},
        "states": {
            "todo": {"display": "To write", "kind": "work"},
            "written": {"display": "Written", "kind": "terminal", "terminal": True},
        },
        "transitions": [write],
    }
    return yaml.safe_dump(document, sort_keys=False)


async def _save(who: AsyncClient, slug: str, *to: Any) -> tuple[int, list[str]]:
    """(status, error codes) of saving the workflow, which validation in the project says too."""
    source = {"yaml": _definition(*to)}
    checked = await who.post(f"{API}/projects/{slug}/workflows/validate", json=source)
    assert checked.status_code == 200, checked.text
    saved = await who.put(f"{API}/projects/{slug}/workflows/monthly-report", json=source)
    codes = [each["code"] for each in saved.json().get("errors") or []] if not saved.is_success else []
    body = checked.json()
    assert [each["code"] for each in body["errors"]] == codes and body["valid"] is (not codes)
    if codes:
        assert body["errors"][0]["path"] == "transitions[0].publish.report" and body["errors"][0]["line"]
    return saved.status_code, codes


async def test_a_workflow_publishes_to_whom_its_author_could_share_with(
    client: AsyncClient, enter: Enter, ticket: Ticket
) -> None:
    """The second acceptance line: an audience the author could not name by hand is refused when the workflow
    is saved, and when it is validated in the project."""
    assert (await client.post(GROUPS, json={"slug": "captains", "name": "Captains"})).status_code == 201
    writer = {"org_role": "viewer", "projects": {"billing-api": "project_owner"}}
    author = await enter(OWNER, **writer, groups=["night-shift"])
    captains, readers, ours = {"group": "captains"}, {"group": "no-such-group"}, {"group": "night-shift"}
    slug = ticket.slug
    assert (await _save(author, slug, "project", "organisation", captains, ours))[0] == 200
    assert await _save(author, slug, "project", readers) == (422, ["publish.unknown_group"])
    assert await _save(author, slug, {"group": "tranibor:acme:spies"}) == (422, ["publish.unknown_group"])
    # A group only another person carries is not the author's to name.
    other = await enter(OTHER, **writer)
    assert await _save(other, slug, ours) == (422, ["publish.unknown_group"])
    # No role in the organisation: they write the project's workflow, and publish to the project alone.
    guest = await enter(SOLO, org_role=None, projects={"billing-api": "project_owner"})
    assert await _save(guest, slug, "project", "organisation", captains) == (422, ["publish.author"] * 2)
    assert (await _save(guest, slug, "project"))[0] == 200


async def test_an_audience_an_extension_refuses_is_refused_when_the_workflow_is_saved(
    client: AsyncClient, enter: Enter, ticket: Ticket
) -> None:
    from tranibor_api.extensions import GestureRefused, declare_gesture_check, reset_gesture_checks

    def check(session: Any, request: Any) -> None:
        if request.target["subject_type"] == "org":
            raise GestureRefused("not the whole organisation")

    author = await enter(OWNER, org_role="viewer", projects={"billing-api": "project_owner"})
    declare_gesture_check("artifact.share", "audience", check)
    try:
        assert await _save(author, ticket.slug, "organisation") == (422, ["publish.refused"])
        assert (await _save(author, ticket.slug, "project"))[0] == 200
    finally:
        reset_gesture_checks()


async def test_sharing_off_refuses_every_audience_of_a_workflow_and_no_other_workflow(
    enter: Enter, ticket: Ticket
) -> None:
    author = await enter(OWNER, projects={"billing-api": "project_owner"})
    await setting("off")
    assert await _save(author, ticket.slug, "project", "organisation") == (422, ["publish.sharing_off"] * 2)
    assert (await _save(author, ticket.slug))[0] == 200
    await setting("not_restricted")
    assert (await _save(author, ticket.slug, "project", "organisation"))[0] == 200


async def test_a_machine_the_platform_and_a_template_name_the_project_only(ticket: Ticket) -> None:
    from dataclasses import replace

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import SYSTEM
    from tranibor_api.services.definitions import publish_workflow
    from tranibor_api.services.workflow_publications import refusals
    from tranibor_contracts import Role
    from tranibor_core import parse_workflow

    machine = replace(SYSTEM, kind="machine", org_roles={"northwind": Role.ORG_ADMIN})
    async with session_scope(orgs="*") as session:
        project = await session.get(Project, ticket.project_id)
        assert project is not None
        source = _definition("project", "organisation")
        workflow, _ = parse_workflow(source)
        for author in (SYSTEM, machine, None):
            found = await refusals(session, author, project, workflow, source)
            assert [issue.code for issue in found] == ["publish.author"]
        with pytest.raises(ApiError) as refused:
            await publish_workflow(session, SYSTEM, project, source)
        assert refused.value.status_code == 422
        await publish_workflow(session, SYSTEM, project, _definition("project"))


async def test_a_template_that_publishes_beyond_the_project_is_refused(ticket: Ticket) -> None:
    from types import SimpleNamespace

    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.errors import ApiError
    from tranibor_api.services.definitions import _publish_what_template_delivers

    async with session_scope(orgs="*") as session:
        project = await session.get(Project, ticket.project_id)
        delivered = SimpleNamespace(workflows=[_definition("organisation")], default=None, routing=[])
        with pytest.raises(ApiError) as refused:
            await _publish_what_template_delivers(session, project, delivered)
        assert [each["code"] for each in refused.value.errors or []] == ["publish.author"]


async def test_a_personal_space_has_no_project_audience(enter: Enter, ticket: Ticket) -> None:
    from tranibor_api.db.models import Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.deps import principal_for_user
    from tranibor_api.services.personal_spaces import personal_space
    from tranibor_api.services.workflow_publications import refusals
    from tranibor_core import parse_workflow

    await enter(OWNER, **ACTS)
    org_id, user_id = await _ids(OWNER)
    async with session_scope(orgs="*") as session:
        org, user = await session.get(Organization, org_id), await session.get(User, user_id)
        assert org is not None and user is not None
        space = await personal_space(session, org, user)
        source = _definition("project", "organisation")
        workflow, _ = parse_workflow(source)
        author = await principal_for_user(session, user, narrow=False)
        found = await refusals(session, author, space, workflow, source)
        assert [issue.code for issue in found] == ["publish.personal_space"]
