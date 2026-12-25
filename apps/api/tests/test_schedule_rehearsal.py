# SPDX-License-Identifier: Apache-2.0
"""The owner tests their automation's schedule now (S102-27, ADR 0338 §2).

`POST /artifacts/{id}/schedule/rehearse` starts the run the schedule would start at its next window, by the
same path: the revision the schedule runs, `for_scheduled_start` first, its initiator `subscriber:`, its work
item naming the delegation, so that its reads in the owner's name are made under the delegation (its sealed
offline token) and never through their session. Each guard has its test: a rehearsal reads under the
delegation while the owner is away and the run list says it was a test; it never claims the window, nor counts
as the schedule's last run; refused before it starts, it answers the refusal's code and leaves the schedule as
it was; a call of it refused under the delegation is said on the run and stops nothing; another member is
answered 404; an artifact with no schedule is refused. The connector and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from tranibor_adapters.token_exchange import claims_of

from .kits.automation_delegations import SCRIPT_A, _agree, _forget_sign_in, _made, _the_run
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _next_seven, _pass, _schedule
from .kits.make_jobs import _makes, checker, store  # noqa: F401
from .kits.recipe_tools import INTERNAL, READ
from .kits.user_exchange import SUBJECT, _calls, idp, source  # noqa: F401
from .kits.write_batches import ready  # noqa: F401
from .test_agent_sessions import upstream  # noqa: F401


async def _set(client: AsyncClient, artifact: str) -> dict[str, Any]:
    """The schedule set, its first window still to come."""
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert set_.status_code == 200, set_.text
    return dict(set_.json())


async def _rehearse(client: AsyncClient, artifact: str) -> Any:
    return await client.post(f"{API}/artifacts/{artifact}/schedule/rehearse")


async def _item(work_item_id: str) -> Any:
    (item,) = [i for i in await _makes() if i.id == work_item_id]
    return item


async def _runs(client: AsyncClient, artifact: str) -> list[dict[str, Any]]:
    listed = await client.get(f"{API}/artifacts/{artifact}/runs")
    assert listed.status_code == 200, listed.text
    return list(listed.json()["items"])


def _as_it_was(schedule: Any, before: Any) -> None:
    """Nothing of the schedule moved: on, not stopped, no window claimed, no last run, no refusal."""
    assert schedule.enabled is True and schedule.stopped is None, schedule.stopped
    assert schedule.last_refusal is None, schedule.last_refusal
    assert schedule.last_work_item_id is None and schedule.last_run_at is None
    assert schedule.last_window == before.last_window and schedule.version == before.version


async def test_a_rehearsal_reads_under_the_delegation_and_leaves_the_schedule_to_its_window(
    client: AsyncClient, ready: str, source: Any
) -> None:
    from tranibor_api.services.make_jobs import ON_SCHEDULE, again_of

    artifact = await _made(client, ready, SCRIPT_A)
    agreed = (await _agree(client, artifact)).json()
    await _set(client, artifact)
    before = await _schedule(artifact)

    started = await _rehearse(client, artifact)

    assert started.status_code == 201, started.text
    item = await _item(started.json()["work_item_id"])
    again = again_of(item)
    assert again is not None and again.by == ON_SCHEDULE and again.rehearsal, again
    assert again.delegation == agreed["delegation"]["id"], "it starts under the delegation, as a window"
    assert again.version == before.version
    assert str(item.initiated_by).startswith("subscriber:"), "nobody's session stands behind it"
    _as_it_was(await _schedule(artifact), before)

    # While the owner is away, its read is made in their name from the delegation's sealed offline token.
    run_id, auth = await _the_run(item.id)
    await _forget_sign_in()
    source.received.clear()
    called = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "42"}, headers=auth)
    assert called.status_code == 200 and called.json()["status_code"] == 200, called.text
    (headers,) = _calls(source)
    assert claims_of(headers["authorization"].removeprefix("Bearer "))["sub"] == SUBJECT
    (run,) = [r for r in await _runs(client, artifact) if r["work_item_id"] == item.id]
    assert run["started"] == "rehearsal", run

    # The window it rehearsed still runs, once, as its own run.
    assert list(await _pass(_next_seven())) == [artifact]
    after = await _schedule(artifact)
    assert after.last_work_item_id not in (None, item.id) and after.enabled is True


async def test_a_rehearsal_refused_before_it_starts_answers_the_code_and_stops_nothing(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    await _set(client, artifact)
    before = await _schedule(artifact)
    opened = {i.id for i in await _makes()}

    refused = await _rehearse(client, artifact)

    assert refused.status_code == 409 and refused.json()["code"] == "delegation_required", refused.text
    assert "agree to the reads on its page" in refused.json()["detail"]
    assert {i.id for i in await _makes()} == opened, "nothing was started"
    _as_it_was(await _schedule(artifact), before)


async def test_a_call_of_a_rehearsal_refused_under_the_delegation_is_said_on_the_run_not_by_the_schedule(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    await _set(client, artifact)
    before = await _schedule(artifact)
    started = await _rehearse(client, artifact)
    assert started.status_code == 201, started.text
    item_id = started.json()["work_item_id"]
    run_id, auth = await _the_run(item_id)
    # The agreement is withdrawn while the rehearsal runs: its read has nobody behind it any more.
    assert (await client.delete(f"{API}/artifacts/{artifact}/delegation")).status_code == 204
    source.received.clear()

    called = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "42"}, headers=auth)

    answer = called.json()
    assert answer["status_code"] == 422 and answer["result"]["type"] == "identity_unavailable", answer
    assert _calls(source) == [], "nothing left, under no identity"
    _as_it_was(await _schedule(artifact), before)
    (run,) = [r for r in await _runs(client, artifact) if r["work_item_id"] == item_id]
    assert "The scheduled run would be refused" in str(run["failure"]), run
    assert "Its schedule was left as it was" in str(run["failure"]), run


async def test_a_rehearsal_is_its_owner_s_alone_and_needs_a_schedule(client: AsyncClient, ready: str) -> None:
    from .agent_scopes_kit import add_member, as_user
    from .kits.user_exchange import EMAIL
    from .kits.write_batches import CAROL

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201

    unscheduled = await _rehearse(client, artifact)
    assert unscheduled.status_code == 409 and unscheduled.json()["code"] == "not_scheduled", unscheduled.text

    await _set(client, artifact)
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await _rehearse(client, artifact)).status_code == 404
    await as_user(client, EMAIL)
    assert (await _schedule(artifact)).last_work_item_id is None


async def test_a_suspended_schedule_is_not_rehearsed(client: AsyncClient, ready: str) -> None:
    """S108-03: a rehearsal runs as the schedule an administrator holds; a run by hand stays the owner's."""
    from .kits.write_batches import ORG

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    await _set(client, artifact)
    held = await client.post(f"{ORG}/automations/{artifact}/suspend", json={"reason": "it reads too much"})
    assert held.status_code == 200, held.text
    opened = {i.id for i in await _makes()}

    refused = await _rehearse(client, artifact)

    assert refused.status_code == 409 and refused.json()["code"] == "automation_suspended", refused.text
    assert {i.id for i in await _makes()} == opened, "nothing was started"
    assert (await client.post(f"{API}/artifacts/{artifact}/again")).status_code == 201


async def test_a_read_kept_off_schedules_refuses_the_rehearsal_and_leaves_the_schedule(
    client: AsyncClient, ready: str
) -> None:
    """S108-02: what the window would be refused, the rehearsal is refused, and the schedule stays on."""
    from .kits.automation_delegations import _keep_off

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    await _set(client, artifact)
    before = await _schedule(artifact)
    await _keep_off(client)

    refused = await _rehearse(client, artifact)

    assert refused.status_code == 409 and refused.json()["code"] == "not_on_schedule", refused.text
    _as_it_was(await _schedule(artifact), before)
