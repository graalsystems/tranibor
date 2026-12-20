# SPDX-License-Identifier: Apache-2.0
"""A tool is offered to groups; each member who takes it has their own (S102-11, ADR 0338 §1).

Each guard has its test. Only the owner of an automation offers one of its revisions; only an administrator
approves it, for the digest of the script they read; only a member of a group the offer names sees and takes
it, and only once it is approved; a take is refused, naming the connectors, when the member does not reach
every operation it names; a copy runs as its member and never changes its script (another revision, a make in
its discussion, an offer of it are refused); a revoked approval stops every copy's schedule and tells its
member, a withdrawal stops none; the owner sees who took it and on which revision, never their runs or
outputs; a newer revision, offered and approved, is said on the copy and moved to, the member's values kept
when they fit its form. The data, the connectors and the people are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient

from .agent_scopes_kit import add_member, as_user
from .kits.ask_sources import SUPPLIER
from .kits.assistant_launches import set_groups
from .kits.conversations import ME
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY
from .kits.make_jobs import PAGE, QUESTION, _deliver, _job, _makes, _read_in_discussion, checker, store  # noqa: F401
from .kits.recipe_tools import READ
from .kits.task_inputs import _actions
from .kits.task_inputs import _call as propose
from .kits.user_exchange import EMAIL, idp, source  # noqa: F401
from .kits.write_batches import CAROL, TOOLS, ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = f"{API}/orgs/northwind"
OFFERED = f"{API}/me/tool-offers"
DAVE = "dave@northwind.dev"
SCRIPT_1 = "open('out/totals.html', 'w').write('<h1>Totals by team</h1>')\n"
SCRIPT_2 = "open('out/totals.html', 'w').write('<h1>Totals by team, the second way</h1>')\n"
SCRIPT_3 = "open('out/totals.html', 'w').write('<h1>Totals by team and region</h1>')\n"
FORM: dict[str, Any] = {
    "type": "object",
    "properties": {"team": {"type": "string", "title": "Team", "maxLength": 50}},
    "required": ["team"],
}
#: The same form with one more optional field: a member's values still fit it.
FORM_2: dict[str, Any] = {
    "type": "object",
    "properties": {
        "team": {"type": "string", "title": "Team", "maxLength": 50},
        "label": {"type": "string", "title": "Label", "maxLength": 50},
    },
    "required": ["team"],
}
#: A form that asks for a value a member never gave: their values no longer fit it.
FORM_3: dict[str, Any] = {
    "type": "object",
    "properties": {
        "team": {"type": "string", "title": "Team", "maxLength": 50},
        "region": {"type": "string", "title": "Region", "maxLength": 50},
    },
    "required": ["team", "region"],
}


async def _made(
    client: AsyncClient,
    conversation: str,
    script: str,
    form: dict[str, Any],
    values: dict[str, Any] | None = None,
) -> str:
    """The owner's automation (`EMAIL`): the house assistant read the supplier, proposed a make of `script`
    naming its read and its write with `form`, the owner confirmed it and it was delivered. Its id."""
    before = {i.id for i in await _makes()}
    await _read_in_discussion(conversation, READ)
    inputs = {
        "question": QUESTION,
        "script": script,
        "tools": TOOLS,
        "parameters": form,
        "params": values or {"team": "north"},
    }
    told = await propose(conversation, {"task": "make", "inputs": inputs})
    assert "NOTHING was started" in told, told
    (action,) = [a for a in await _actions(conversation) if a.status == "proposed"]
    assert (await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")).status_code == 200
    (item,) = [i for i in await _makes() if i.id not in before]
    await _job(item.id, {"totals.html": ("html", PAGE.replace(b"120", str(len(before) + 120).encode()))})
    await _deliver()
    await _deliver()
    return await _head_of(conversation)


async def _head_of(conversation: str) -> str:
    from .kits.make_jobs import _revisions

    (artifact,) = {str(r.head_id) for r in (await _revisions(conversation)).values()}
    return artifact


async def _offer(client: AsyncClient, artifact: str, groups: list[str], **extra: Any) -> dict[str, Any]:
    await as_user(client, EMAIL)
    offered = await client.post(
        f"{API}/artifacts/{artifact}/offers",
        json={"groups": groups, "description": "Totals of a team, each week", **extra},
    )
    assert offered.status_code == 201, offered.text
    return dict(offered.json())


async def _approve(client: AsyncClient, offer: dict[str, Any]) -> dict[str, Any]:
    await as_user(client, EMAIL)
    approved = await client.post(
        f"{ORG}/tool-offers/{offer['id']}/approve", json={"script_digest": offer["script_digest"]}
    )
    assert approved.status_code == 200, approved.text
    return dict(approved.json())


async def _members() -> None:
    """Carol is in `finance`, Dave in `sales`."""
    await set_groups(CAROL, ["finance"])
    await set_groups(DAVE, ["sales"])


async def _people(client: AsyncClient) -> None:
    await add_member(client, CAROL, "contributor")
    await add_member(client, DAVE, "contributor")
    await _members()


async def _take(client: AsyncClient, who: str, offer_id: str) -> Any:
    await as_user(client, who)
    return await client.post(f"{OFFERED}/{offer_id}/take")


async def _taken(client: AsyncClient, who: str, offer_id: str) -> str:
    taken = await _take(client, who, offer_id)
    assert taken.status_code == 201, taken.text
    return str(taken.json()["artifact_id"])


async def _offered_to(client: AsyncClient, who: str) -> list[dict[str, Any]]:
    await as_user(client, who)
    listed = await client.get(OFFERED)
    assert listed.status_code == 200, listed.text
    return list(listed.json()["items"])


async def _again(client: AsyncClient, artifact: str, **body: Any) -> Any:
    made = await client.post(f"{API}/artifacts/{artifact}/again", json=body or None)
    if made.status_code != 201:
        return made
    (item,) = [i for i in await _makes() if i.id == made.json()["work_item_id"]]
    return item


async def _recipe(client: AsyncClient, artifact: str) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}/recipe")
    assert read.status_code == 200, read.text
    return dict(read.json())


async def _params(client: AsyncClient, artifact: str) -> dict[str, Any]:
    read = await client.get(f"{API}/artifacts/{artifact}/recipe/params")
    assert read.status_code == 200, read.text
    return dict(read.json()["params"])


async def test_only_the_owner_offers_and_only_an_administrator_approves_the_digest_they_read(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    await as_user(client, CAROL)
    stolen = await client.post(
        f"{API}/artifacts/{artifact}/offers", json={"groups": ["finance"], "description": "mine now"}
    )
    assert stolen.status_code == 404, "only the owner offers their automation"

    offer = await _offer(client, artifact, ["finance"])
    assert offer["state"] == "pending" and offer["version"] == 1 and offer["script"] == SCRIPT_1
    assert offer["params"] == {"team": "north"} and offer["tools"] == TOOLS
    again = await client.post(
        f"{API}/artifacts/{artifact}/offers", json={"groups": ["finance"], "description": "x"}
    )
    assert again.status_code == 409 and again.json()["code"] == "already_offered", again.text

    await as_user(client, CAROL)
    assert (await client.get(f"{ORG}/tool-offers")).status_code == 403
    approve = f"{ORG}/tool-offers/{offer['id']}/approve"
    refused = await client.post(approve, json={"script_digest": offer["script_digest"]})
    assert refused.status_code == 403, "only an administrator approves"

    await as_user(client, EMAIL)
    (listed,) = (await client.get(f"{ORG}/tool-offers")).json()["items"]
    assert listed["script"] == SCRIPT_1 and listed["state"] == "pending", "the administrator reads the script"
    wrong = await client.post(approve, json={"script_digest": "sha256:" + "f" * 64})
    assert wrong.status_code == 409 and wrong.json()["code"] == "digest_mismatch", wrong.text
    approved = await _approve(client, offer)
    assert approved["state"] == "approved" and approved["decided_by"] == EMAIL
    late = await client.post(f"{ORG}/tool-offers/{offer['id']}/refuse", json={"reason": "too late"})
    assert late.status_code == 409 and late.json()["code"] == "not_pending"


async def test_only_a_member_of_a_named_group_sees_and_takes_an_approved_offer_and_it_runs_as_them(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    offer = await _offer(client, artifact, ["finance"], params={"team": "anyone"})
    assert await _offered_to(client, CAROL) == [], "a pending offer is offered to nobody"
    assert (await _take(client, CAROL, offer["id"])).status_code == 404

    await _approve(client, offer)
    assert await _offered_to(client, DAVE) == [], "Dave is in no group the offer names"
    assert (await _take(client, DAVE, offer["id"])).status_code == 404
    (seen,) = await _offered_to(client, CAROL)
    assert seen["id"] == offer["id"] and seen["taken_artifact_id"] is None and seen["script"] == SCRIPT_1

    copy = await _taken(client, CAROL, offer["id"])
    twice = await _take(client, CAROL, offer["id"])
    assert twice.status_code == 409 and twice.json()["artifact_id"] == copy, twice.text
    assert (await _offered_to(client, CAROL))[0]["taken_artifact_id"] == copy
    recipe = await _recipe(client, copy)
    assert recipe["revisions"][0]["script_digest"] == offer["script_digest"]
    assert await _params(client, copy) == {"team": "anyone"}, "the copy starts from the offer's values"
    assert (await client.get(f"{API}/artifacts/{copy}/schedule")).status_code == 404, "taken with no schedule"

    item = await _again(client, copy)
    assert item.initiated_by == f"person:{CAROL}", "a copy runs as its member"
    assert item.fields["script"] == SCRIPT_1 and item.fields["params"] == {"team": "anyone"}
    async with session_scope(orgs="*") as session:
        space = await session.get(Project, item.project_id)
        assert space is not None and space.kind == "personal" and space.owner_user_id != (await _owner_id())


async def _owner_id() -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        return str((await session.execute(select(User.id).where(User.email == EMAIL))).scalar_one())


async def test_a_take_is_refused_naming_the_connectors_the_member_does_not_reach(
    client: AsyncClient, ready: str
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    offer = await _offer(client, artifact, ["finance", "sales"])
    await _approve(client, offer)
    async with session_scope(orgs="*") as session:
        supplier = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))
        ).scalar_one()
        supplier.user_groups = ["finance"]  # Dave sees the offer, and does not reach its connector

    refused = await _take(client, DAVE, offer["id"])
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "offer_out_of_reach" and refused.json()["connectors"] == [SUPPLIER]
    assert {e["loc"][-1] for e in refused.json()["errors"]} == {
        f"{SUPPLIER}__{op}" for op in TOOLS[0]["operations"]
    }
    assert (await _offered_to(client, DAVE))[0]["taken_artifact_id"] is None, "nothing was taken"
    assert (await _take(client, CAROL, offer["id"])).status_code == 201


async def test_a_copy_never_changes_its_script_and_is_never_offered_again(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.db.models import ArtifactHead
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    offer = await _offer(client, artifact, ["finance"])
    await _approve(client, offer)
    copy = await _taken(client, CAROL, offer["id"])
    async with session_scope(orgs="*") as session:
        head = await session.get(ArtifactHead, copy)
        assert head is not None
        discussion = head.origin

    started = await client.post(
        f"{ME}/{discussion}/jobs", json={"task": "make", "question": QUESTION, "script": SCRIPT_2}
    )
    assert started.status_code == 409 and started.json()["code"] == "taken_tool", started.text
    told = await propose(discussion, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT_2}})
    assert told.startswith("task not proposed") and "took from an offer" in told, told
    reoffered = await client.post(
        f"{API}/artifacts/{copy}/offers", json={"groups": ["finance"], "description": "mine now"}
    )
    assert reoffered.status_code == 409 and reoffered.json()["code"] == "taken_tool", reoffered.text


async def test_the_owner_sees_who_took_it_and_on_which_revision_never_their_runs_or_outputs(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    offer = await _offer(client, artifact, ["finance"])
    await _approve(client, offer)
    copy = await _taken(client, CAROL, offer["id"])
    item = await _again(client, copy)
    await _job(item.id, {"totals.html": ("html", PAGE.replace(b"120", b"77"))})
    await _deliver()
    await _deliver()

    await as_user(client, EMAIL)
    offers = (await client.get(f"{API}/artifacts/{artifact}/offers")).json()
    (mine,) = offers["items"]
    assert [(t["member"], t["version"]) for t in mine["takers"]] == [("carol", 1)], mine
    for path in ("", "/runs", "/recipe", "/versions/2", "/versions/2/content", "/offers", "/recipe/params"):
        assert (await client.get(f"{API}/artifacts/{copy}{path}")).status_code == 404, path
    assert (await client.get(f"{API}/artifacts/{copy}/runs/{item.id}")).status_code == 404


async def test_a_revoked_approval_stops_every_copy_s_schedule_tells_its_member_and_refuses_its_runs(
    client: AsyncClient, ready: str
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import PersonalNotice
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    offer = await _offer(client, artifact, ["finance"])
    await _approve(client, offer)
    copy = await _taken(client, CAROL, offer["id"])
    assert (await client.put(f"{API}/artifacts/{copy}/schedule", json={"cron": DAILY})).status_code == 200
    await as_user(client, EMAIL)
    assert (await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})).status_code == 200

    revoked = await client.post(f"{ORG}/tool-offers/{offer['id']}/revoke", json={"reason": "reads too much"})
    assert revoked.status_code == 200 and revoked.json()["state"] == "revoked", revoked.text
    assert (await client.get(f"{API}/artifacts/{artifact}/schedule")).json()["enabled"] is True, (
        "the owner's own schedule is not a copy's"
    )
    await as_user(client, CAROL)
    stopped = (await client.get(f"{API}/artifacts/{copy}/schedule")).json()
    assert stopped["enabled"] is False and "revoked" in stopped["stopped"], stopped
    async with session_scope(orgs="*") as session:
        told = list(
            (
                await session.execute(
                    select(PersonalNotice).where(PersonalNotice.kind == "automation_stopped")
                )
            ).scalars()
        )
        assert [n.payload["refs"]["artifact_id"] for n in told] == [copy], "its member is told in person"
    refused = await client.post(f"{API}/artifacts/{copy}/again")
    assert refused.status_code == 409 and refused.json()["code"] == "offer_revoked", refused.text
    page = (await client.get(f"{API}/artifacts/{copy}/offers")).json()
    assert page["taken"]["revoked"] is True
    assert await _offered_to(client, CAROL) == [], "a revoked offer is taken by nobody"


async def test_a_withdrawn_offer_stops_no_copy_and_is_taken_by_nobody_more(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    await set_groups(DAVE, ["finance"])
    offer = await _offer(client, artifact, ["finance"])
    await _approve(client, offer)
    copy = await _taken(client, CAROL, offer["id"])

    await as_user(client, CAROL)
    assert (await client.post(f"{API}/artifacts/{artifact}/offers/{offer['id']}/withdraw")).status_code == 404
    await as_user(client, EMAIL)
    withdrawn = await client.post(f"{API}/artifacts/{artifact}/offers/{offer['id']}/withdraw")
    assert withdrawn.status_code == 200 and withdrawn.json()["state"] == "withdrawn", withdrawn.text
    assert (await _take(client, DAVE, offer["id"])).status_code == 404
    await as_user(client, CAROL)
    item = await _again(client, copy)
    assert item.fields["script"] == SCRIPT_1, "a withdrawal stops nobody's copy"


async def test_a_newer_revision_approved_is_said_on_the_copy_and_moved_to_keeping_values_that_fit(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_1, FORM)
    await _people(client)
    first = await _offer(client, artifact, ["finance"])
    await _approve(client, first)
    copy = await _taken(client, CAROL, first["id"])
    put = await client.put(f"{API}/artifacts/{copy}/recipe/params", json={"params": {"team": "south"}})
    assert put.status_code == 200, put.text
    assert (await client.get(f"{API}/artifacts/{copy}/offers")).json()["taken"]["newer"] is None

    await as_user(client, EMAIL)
    assert await _made(client, ready, SCRIPT_2, FORM_2) == artifact
    second = await _offer(client, artifact, ["finance"])
    assert second["version"] == 2 and second["script_digest"] != first["script_digest"]
    await as_user(client, CAROL)
    assert (await client.get(f"{API}/artifacts/{copy}/offers")).json()["taken"]["newer"] is None, (
        "a revision not yet approved is not said"
    )
    await _approve(client, second)
    await as_user(client, CAROL)
    page = (await client.get(f"{API}/artifacts/{copy}/offers")).json()
    assert page["taken"]["offer"]["id"] == first["id"] and page["taken"]["newer"]["id"] == second["id"]
    assert (await _again(client, copy)).fields["script"] == SCRIPT_1, "nothing moves without the member"

    moved = await client.post(f"{API}/artifacts/{copy}/follow", json={"offer_id": second["id"]})
    assert moved.status_code == 200, moved.text
    assert moved.json()["params_kept"] is True and moved.json()["params_problem"] is None
    assert (await _recipe(client, copy))["revisions"][0]["script_digest"] == second["script_digest"]
    assert await _params(client, copy) == {"team": "south"}, "the member's values fit the newer form"
    item = await _again(client, copy)
    assert item.fields["script"] == SCRIPT_2 and item.fields["params"] == {"team": "south"}
    older = await _again(client, copy, version=1)
    assert older.status_code == 409 and older.json()["code"] == "taken_tool", "never back to another script"

    await as_user(client, EMAIL)
    assert await _made(client, ready, SCRIPT_3, FORM_3, {"team": "north", "region": "west"}) == artifact
    await _approve(client, await _offer(client, artifact, ["finance"]))
    await as_user(client, CAROL)
    third = (await client.get(f"{API}/artifacts/{copy}/offers")).json()["taken"]["newer"]
    moved = await client.post(f"{API}/artifacts/{copy}/follow", json={"offer_id": third["id"]})
    assert moved.status_code == 200 and moved.json()["params_kept"] is False, moved.text
    assert "region" in moved.json()["params_problem"], "the answer says what to fix"
    assert await _params(client, copy) == {"team": "north", "region": "west"}, (
        "the offer's values run meanwhile"
    )
