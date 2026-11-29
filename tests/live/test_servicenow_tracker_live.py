"""The core's built-in ServiceNow tracker (`tracker/servicenow`, ADR 0228) against a REAL instance.

What the fake (`FakeServiceNowInstance`) cannot prove: that the adapter the platform now builds from a
project's connector (the registry's `tracker/servicenow`, its configuration checked as the console saves
it) carries a work item on a real instance by the Table API and the Change Management API, without the
plugin's server in between. The suite runs as the integration user of the procedure
(`docs/procedures/connector.tracker.servicenow.md`), by basic authentication:

    TRANIBOR_LIVE_SERVICENOW_URL=https://<instance>.service-now.com \\
    TRANIBOR_LIVE_SERVICENOW_USERNAME=<integration user> TRANIBOR_LIVE_SERVICENOW_PASSWORD=… \\
    TRANIBOR_LIVE_SERVICENOW_GROUP="Tranibor CI" \\
      uv run pytest tests/live/test_servicenow_tracker_live.py -m live

Every record it files carries `[tranibor-live <run>]` in its title; its incidents are left resolved and its
change canceled, so a run leaves nothing in the queue. It files in `TRANIBOR_LIVE_SERVICENOW_GROUP`
(`Service Desk` by default): on an instance a deployment also watches, a group it does not, or that
deployment's triage project opens the suite's incidents and moves them while the suite does (the agents
repository's #66). The nightly's `servicenow-live` job runs it (`docs/runbooks/servicenow-nightly.md`).
"""

from __future__ import annotations

import json
import os
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from tranibor_adapters import registry
from tranibor_adapters.errors import ConfigurationError, UpstreamError
from tranibor_adapters.tracker.fields import COST
from tranibor_adapters.tracker.servicenow import ServiceNowTracker
from tranibor_contracts import InboundEventType, ProjectConfig
from tranibor_contracts.delivery import ProjectDelivery, RepoConfig
from tranibor_core.domain import NewItem, TrackerStateMapping

from .conftest import require

pytestmark = pytest.mark.live

RUN = uuid4().hex[:8]
TAG = f"[tranibor-live {RUN}]"
GROUP = os.environ.get("TRANIBOR_LIVE_SERVICENOW_GROUP") or "Service Desk"
SECRET = secrets.token_hex(24)
CONFIG = ProjectConfig(
    slug="itsm", org="acme", delivery=ProjectDelivery(repo=RepoConfig(url="https://example.invalid/x/y.git"))
)
#: The change model's `Canceled` (ServiceNow's default value), reached from any open state.
CANCELED = "4"


@pytest.fixture
async def tracker() -> AsyncIterator[ServiceNowTracker]:
    env = require(*(f"TRANIBOR_LIVE_SERVICENOW_{name}" for name in ("URL", "USERNAME", "PASSWORD")))
    # The connector's configuration as the console saves it: the registry checks it, as it does a project's.
    built = registry.build(
        "tracker",
        "servicenow",
        {
            "instance_url": env["TRANIBOR_LIVE_SERVICENOW_URL"],
            "auth": "basic",
            "username": env["TRANIBOR_LIVE_SERVICENOW_USERNAME"],
            "password": env["TRANIBOR_LIVE_SERVICENOW_PASSWORD"],
            "assignment_groups": [GROUP],
            "webhook_secret": SECRET,
        },
    )
    assert isinstance(built, ServiceNowTracker), "the built-in adapter, not a fake"
    try:
        yield built
    finally:
        await built.client.aclose()


async def group_id(tracker: ServiceNowTracker) -> str:
    """The sys_id of the suite's group: a filed record names it, or the poll never sees it."""
    found = await tracker.client.request(
        "GET",
        "/api/now/table/sys_user_group",
        params={"sysparm_query": f"name={GROUP}", "sysparm_fields": "sys_id", "sysparm_limit": "1"},
    )
    rows = (found or {}).get("result") or []
    assert rows, f"no group {GROUP!r} on the instance: create it as the instance's admin (runbook)"
    return str(rows[0]["sys_id"])


def recent(moment: datetime | None) -> bool:
    assert moment is not None
    return abs(datetime.now(UTC) - moment) < timedelta(minutes=10)


async def test_the_connectors_test_reads_the_instance(tracker: ServiceNowTracker) -> None:
    answer = await tracker.test()
    assert answer["ok"] is True, answer
    assert {"New", "In Progress", "Resolved"} <= set(answer["states"]), answer


async def test_an_incident_carried_on_a_real_instance(tracker: ServiceNowTracker) -> None:
    group = await group_id(tracker)
    new = NewItem(
        title=f"{TAG} carried by the built-in tracker",
        body=f"Filed by the core's live suite, run {RUN}.",
        fields={"assignment_group": group},
    )
    key = await tracker.create_item(new)
    try:
        assert key.startswith("INC")
        assert await tracker.create_item(new) == key  # a replayed activity files nothing more

        item = await tracker.fetch_item(key)
        # #66 of the agents repository: a write ACL the integration user lacks drops the title and the body.
        assert (item.title, item.body) == (new.title, new.body), "the instance did not keep them"
        assert (item.state, item.item_type) == ("New", "incident")
        assert recent(item.created_at)  # stored values are UTC; the labels are the reader's local time
        assert item.fields["tracker"]["kind"] == "servicenow"
        assert key in await tracker.list_candidates(CONFIG)

        await tracker.set_state(key, TrackerStateMapping(status="in progress"))  # labels match case-blind
        await tracker.set_state(key, TrackerStateMapping(status="In Progress"))  # a replay writes nothing
        with pytest.raises(ConfigurationError, match="close step"):
            await tracker.set_state(key, TrackerStateMapping(status="Resolved"))
        with pytest.raises(ConfigurationError, match="priority is never written"):
            await tracker.set_fields(key, {"priority": "1"})
        await tracker.set_fields(key, {"impact": "2", "urgency": "2", COST: "1.2"})  # COST: skipped

        status = "### Tranibor\n\n| Stage | Status |\n| --- | --- |\n| triage | ✅ |"
        for _ in range(2):
            await tracker.upsert_status_comment(key, status, "<!-- tranibor:status -->")
        # An accent, an emoji and a caret: the encoding is the point.
        text = f"Run {RUN}: the triage started — é, ✅, ^ORactive=false."  # lang: fr-ok
        first = await tracker.comment(key, text)
        assert await tracker.comment(key, text) == first

        item = await tracker.fetch_item(key)
        assert item.state == "In Progress"
        notes = [c for c in item.comments if RUN in c.body or "[tranibor:status]" in c.body]
        assert len(notes) == 2, [c.body for c in item.comments]  # neither written twice
        assert {c.marker for c in notes} == {"[tranibor:status]", first}, notes
        assert all(c.ts is not None and recent(c.ts) for c in notes)
    finally:
        await tracker.close_item(key)
    closed = await tracker.fetch_item(key)
    assert closed.state == "Resolved"
    await tracker.close_item(key)  # closing a closed item does nothing
    assert key not in await tracker.list_candidates(CONFIG)


async def test_a_change_moves_only_where_its_model_goes(tracker: ServiceNowTracker) -> None:
    """The tracker files no change: one is filed by the Table API, as a person would, then carried."""
    values = {
        "short_description": f"{TAG} change",
        "description": f"Run {RUN}.",
        # The change model refuses New -> Assess while the group is empty (an Australia PDI, 2026-11-24).
        "assignment_group": await group_id(tracker),
    }
    record = await tracker.client.create("change_request", values)
    sys_id, key = str(record["fields"]["sys_id"]), str(record["fields"]["number"])
    try:
        assert (await tracker.fetch_item(key)).state == "New"
        with pytest.raises(ConfigurationError, match="not reachable"):
            await tracker.set_state(key, TrackerStateMapping(status="Implement"))
        await tracker.set_state(key, TrackerStateMapping(status="Assess"))
        assert (await tracker.fetch_item(key)).state == "Assess"
        # Closed is reached from Review only, after the change's approvals: no close walks past them.
        with pytest.raises(ConfigurationError, match="not reachable"):
            await tracker.close_item(key)
    finally:
        state = str((await tracker.client.get("change_request", sys_id))["fields"]["state"])
        if CANCELED in await tracker.client.change_next_states(sys_id, state):
            await tracker.client.update_change(sys_id, {"state": CANCELED})
    assert key not in await tracker.list_candidates(CONFIG)


async def test_a_request_item_takes_tasks_states_and_closes_complete(tracker: ServiceNowTracker) -> None:
    """A request item holds no state list of its own on a real instance: it takes `task`'s. Filed by the
    Table API as the integration user, as a catalog order would leave it, then carried and closed."""
    values = {
        "short_description": f"{TAG} request item",
        "description": f"Run {RUN}.",
        "assignment_group": await group_id(tracker),
    }
    record = await tracker.client.create("sc_req_item", values)
    key = str(record["fields"]["number"])
    try:
        assert key.startswith("RITM"), record
        item = await tracker.fetch_item(key)
        assert (item.title, item.item_type) == (values["short_description"], "sc_req_item")
        assert key in await tracker.list_candidates(CONFIG)
        await tracker.set_state(key, TrackerStateMapping(status="Work in Progress"))
        await tracker.comment(key, f"Run {RUN}: the request is being fulfilled.")
        item = await tracker.fetch_item(key)
        assert item.state == "Work in Progress"
        assert any(RUN in c.body for c in item.comments), [c.body for c in item.comments]
    finally:
        await tracker.close_item(key)
    assert (await tracker.fetch_item(key)).state == "Closed Complete"
    assert key not in await tracker.list_candidates(CONFIG)


async def test_a_delivery_shaped_as_the_business_rule_sends_it(tracker: ServiceNowTracker) -> None:
    """The procedure's rule posts `{table, sys_id, number, sys_mod_count, operation, state}`: the secret is
    verified, and the event names the record the instance holds."""
    group = await group_id(tracker)
    key = await tracker.create_item(
        NewItem(title=f"{TAG} a delivery", body=f"Run {RUN}.", fields={"assignment_group": group})
    )
    try:
        item = await tracker.fetch_item(key)
        sys_id = str(item.fields["servicenow"]["sys_id"])
        record = await tracker.client.get("incident", sys_id)
        delivery = {
            "table": "incident",
            "sys_id": sys_id,
            "number": key,
            "sys_mod_count": int(record["fields"]["sys_mod_count"]),
            "operation": "insert",
            "state": record["fields"]["state"],
        }
        body = json.dumps(delivery, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json", "X-Tranibor-Secret": SECRET}
        assert tracker.verify_webhook(headers, body)
        assert not tracker.verify_webhook({**headers, "X-Tranibor-Secret": "x" * 48}, body)
        (event,) = tracker.parse_webhook(headers, body)
        assert (event.type, event.work_item_key) == (InboundEventType.ITEM_CREATED, key)
        assert event.source == "servicenow"
        assert event.delivery_id == f"{sys_id}:{record['fields']['sys_mod_count']}"
    finally:
        await tracker.close_item(key)


async def test_a_missing_item_is_a_404(tracker: ServiceNowTracker) -> None:
    # No wrong-password case here: a failed login a night could lock the CI's integration user out.
    with pytest.raises(UpstreamError) as raised:
        await tracker.fetch_item("INC9999999")
    assert raised.value.status_code == 404
