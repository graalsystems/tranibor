# SPDX-License-Identifier: Apache-2.0
"""The organisation setting `automations` (S102-10, ADR 0334 §8): whether a person's recipe may name tools.

`PATCH /orgs/{org}` with `automations`: `off` (the default) or `on`, `null` for the default. Its administrator
only, audited in `org.update`, shown to every member in `GET /orgs` and on an automation's page. Off, a recipe
that names tools is refused before anything starts (403 `automations_off`, a sentence that names the setting):
the house assistant's proposal (and it is told so beside `run_task`), a proposal confirmed once it was turned
off, a run again, a schedule set or due; a run started while it was on is offered nothing once it is off. A
make without tools is the same either way. Each guard has its test; the connectors and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.render_check import FakeRenderChecker
from tranibor_core.automations_setting import CHOICES, DEFAULT, ORG_SETTING

from .conftest import login
from .kits.automations import automations_turned
from .kits.conversations import ME
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _made_once, _next_seven, _pass, _schedule
from .kits.make_jobs import QUESTION, SCRIPT, _makes, _read_in_discussion, checker, store  # noqa: F401
from .kits.recipe_tools import INTERNAL, READ
from .kits.task_inputs import _actions
from .kits.task_inputs import _call as propose
from .kits.user_exchange import idp, source  # noqa: F401
from .kits.write_batches import TOOLS, _made_with_tools, _run, ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs"
OFF = "automations_off"


async def _stored() -> dict[str, Any]:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        organisation = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        return dict(organisation.settings or {})


async def _shown(client: AsyncClient) -> Any:
    (organisation,) = (await client.get(ORG)).json()["items"]
    return organisation["automations"]


# -- the setting --------------------------------------------------------------------------------------------


async def test_it_is_off_until_its_administrator_turns_it_on(client: AsyncClient, admin: str) -> None:
    assert (ORG_SETTING, CHOICES, DEFAULT) == ("automations", ("on", "off"), "off")
    assert await _shown(client) == "off" and ORG_SETTING not in await _stored()
    for value in ("on", "off", "on"):
        chosen = await client.patch(f"{ORG}/northwind", json={"automations": value})
        assert (chosen.status_code, chosen.json()["automations"]) == (200, value), chosen.text
        assert (await _stored())[ORG_SETTING] == value and await _shown(client) == value
    renamed = await client.patch(f"{ORG}/northwind", json={"name": "Northwind"})
    assert renamed.json()["automations"] == "on", "a request without the field leaves it"
    default = await client.patch(f"{ORG}/northwind", json={"automations": None})
    assert (default.status_code, default.json()["automations"]) == (200, "off")
    assert ORG_SETTING not in await _stored(), "`null` removes the choice"
    rows = [a for a in (await client.get("/api/v1/audit")).json()["items"] if a["action"] == "org.update"]
    changes = {(r["payload"]["before"]["automations"], r["payload"]["after"]["automations"]) for r in rows}
    assert changes == {("off", "on"), ("on", "off"), ("on", "on")}, "every change is audited"


async def test_another_value_is_refused_and_an_unreadable_one_is_off(client: AsyncClient, admin: str) -> None:
    for value in ("all", "ON", True, "yes", ""):
        refused = await client.patch(f"{ORG}/northwind", json={"automations": value})
        assert refused.status_code == 422, (value, refused.text)
    assert ORG_SETTING not in await _stored()
    await automations_turned("ON")  # written by another build, or by hand: never read as on
    assert await _shown(client) == "off"


async def test_a_project_owner_cannot_change_it_and_a_member_reads_it(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    assert (await client.patch(f"{ORG}/northwind", json={"automations": "on"})).status_code == 200
    member = {"email": "lead@northwind.dev", "role": "project_owner"}
    assert (await client.post(f"{ORG}/northwind/members", json=member)).status_code in {200, 201}
    await login(client, "lead@northwind.dev")
    for attempt in ("off", None):
        refused = await client.patch(f"{ORG}/northwind", json={"automations": attempt})
        assert refused.status_code == 403, refused.text
        assert "org_admin" in refused.text
    assert (await _stored())[ORG_SETTING] == "on" and await _shown(client) == "on"


# -- what it opens ------------------------------------------------------------------------------------------


async def _run_task_description(conversation: str) -> str:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import conversation_tasks

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        offered = await conversation_tasks.offered(session, record)
        return offered[conversation_tasks.TOOL].description


async def _proposed(conversation: str) -> list[Any]:
    return [a for a in await _actions(conversation) if a.status == "proposed"]


async def test_off_the_assistant_is_told_and_its_make_with_tools_is_refused_one_without_is_not(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.services.conversation_tasks import AUTOMATIONS_OFF_NOTE

    assert AUTOMATIONS_OFF_NOTE not in await _run_task_description(ready), "on: nothing to tell"
    await automations_turned(None)  # the organisation never chose: the default
    assert AUTOMATIONS_OFF_NOTE in await _run_task_description(ready)
    assert "`automations`" in AUTOMATIONS_OFF_NOTE and "administrator" in AUTOMATIONS_OFF_NOTE

    await _read_in_discussion(ready, READ)
    with_tools = {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": TOOLS}}
    told = await propose(ready, with_tools)
    assert told.startswith("task not proposed: automations are off in this organisation"), told
    assert "`automations`" in told, "the sentence names the setting"
    assert await _proposed(ready) == [], "no card is shown"

    plain = await propose(ready, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT}})
    assert "NOTHING was started" in plain, "a make without tools is the same either way"
    (action,) = await _proposed(ready)
    assert "tools" not in action.arguments["inputs"]

    await automations_turned("on")
    assert "NOTHING was started" in await propose(ready, with_tools)
    (replacing,) = await _proposed(ready)  # S63-153: the make proposed again replaces the one still waiting
    assert replacing.arguments["inputs"]["tools"] == TOOLS and replacing.id != action.id


async def test_a_proposal_confirmed_once_it_was_turned_off_starts_nothing(
    client: AsyncClient, ready: str
) -> None:
    await _read_in_discussion(ready, READ)
    told = await propose(
        ready, {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": TOOLS}}
    )
    assert "NOTHING was started" in told, told
    (action,) = await _proposed(ready)
    await automations_turned("off")
    refused = await client.post(f"{ME}/{ready}/actions/{action.id}/confirm")
    assert (refused.status_code, refused.json().get("code")) == (403, OFF), refused.text
    assert "`automations`" in refused.json()["detail"]
    assert await _makes() == [], "nothing started"


async def test_off_a_recipe_with_tools_is_neither_run_again_nor_scheduled_and_its_page_says_so(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made_with_tools(client, ready, SCRIPT)
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe")).json()["automations"] == "on"
    before = {i.id for i in await _makes()}
    await automations_turned(None)

    page = await client.get(f"{API}/artifacts/{artifact}/recipe")
    assert page.status_code == 200 and page.json()["automations"] == "off", page.text
    again = await client.post(f"{API}/artifacts/{artifact}/again")
    assert (again.status_code, again.json().get("code")) == (403, OFF), again.text
    scheduled = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert (scheduled.status_code, scheduled.json().get("code")) == (403, OFF), scheduled.text
    assert (await client.get(f"{API}/artifacts/{artifact}/schedule")).status_code == 404, "nothing stored"
    assert {i.id for i in await _makes()} == before, "nothing started"

    await automations_turned("on")
    assert (await client.post(f"{API}/artifacts/{artifact}/again")).status_code == 201
    assert (await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})).status_code == 200


async def test_a_schedule_set_while_on_stops_at_its_window_once_it_is_off(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _made_with_tools(client, ready, SCRIPT)
    assert (await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})).status_code == 200
    before = {i.id for i in await _makes()}
    await automations_turned("off")
    assert await _pass(_next_seven()) == {}
    assert {i.id for i in await _makes()} == before, "its window starts nothing"
    stopped = await _schedule(artifact)
    assert stopped.enabled is False and "automations are off" in (stopped.stopped or ""), stopped.stopped
    await automations_turned("on")
    assert await _pass(_next_seven()) == {}, "turned on again, it waits for its owner to set it again"


async def test_a_run_started_while_on_is_offered_nothing_once_it_is_off(
    client: AsyncClient, ready: str
) -> None:
    _, run_id, auth = await _run(client, ready)
    listed = await client.get(f"{INTERNAL}/{run_id}/tools", headers=auth)
    assert READ in [t["name"] for t in listed.json()["tools"]], listed.text
    await automations_turned("off")
    listed = await client.get(f"{INTERNAL}/{run_id}/tools", headers=auth)
    assert listed.status_code == 200 and listed.json()["tools"] == [], listed.text
    refused = await client.post(f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": "1"}, headers=auth)
    assert refused.status_code == 404, refused.text


async def test_off_a_make_without_tools_runs_again_and_on_its_schedule_as_before(
    client: AsyncClient, org: str, plugins: Path, upstream: Upstream, checker: FakeRenderChecker
) -> None:
    assert ORG_SETTING not in await _stored()
    _, _, artifact = await _made_once(client)
    assert (await client.get(f"{API}/artifacts/{artifact}/recipe")).json()["automations"] == "off"
    assert (await client.post(f"{API}/artifacts/{artifact}/again")).status_code == 201
    assert (await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})).status_code == 200
    before = {i.id for i in await _makes()}
    assert list(await _pass(_next_seven())) == [artifact]
    assert len({i.id for i in await _makes()} - before) == 1
