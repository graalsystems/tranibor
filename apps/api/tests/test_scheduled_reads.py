# SPDX-License-Identifier: Apache-2.0
"""A scheduled run stays within the organisation's policy (S108-02, ADR 0356 points 1 to 3).

The same read, forbidden by the organisation or of a connector kept off schedules, answers a run its owner
starts by hand and is refused to the schedule: at the agreement (the identity provider's callback included),
at the schedule, at the window and at the call of a run already started. A granted read of a connector in its
own identity and a write are not concerned. The connector and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
import respx
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider

from .agent_scopes_kit import add_member, as_user
from .kits.ask_sources import ASK_CONNECTORS, SUPPLIER
from .kits.automation_delegations import (  # noqa: F401
    KC_SUBJECT,
    SCRIPT_A,
    _agree,
    _delegations,
    _made,
    _notices,
    _scheduled,
    _scheduled_item,
    _state,
    _the_run,
    keycloak,
)
from .kits.automation_grants import LEDGER, _granted_run
from .kits.automation_grants import READ as LEDGER_READ
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _next_seven, _pass, _schedule
from .kits.make_jobs import _makes, checker, store  # noqa: F401
from .kits.recipe_tools import INTERNAL, READ
from .kits.user_exchange import EMAIL, _calls, idp, source  # noqa: F401
from .kits.write_batches import CAROL, ORG, WRITE, ready  # noqa: F401
from .space_policy_kit import put_policy
from .test_agent_sessions import Upstream, upstream  # noqa: F401

#: A project policy that sends every call to a person first.
ASKS_FIRST = """apiVersion: tranibor/v1
kind: Policy
metadata: { name: asks-first, version: 1 }
permissions:
  default: ask
"""

SWITCH = f"{ASK_CONNECTORS}/{SUPPLIER}/scheduled-reads"


async def _forbid(client: AsyncClient) -> None:
    patched = await client.patch(
        f"{ORG}/connectors/{SUPPLIER}/operations/suivi_commande", json={"policy": "forbidden"}
    )
    assert patched.status_code == 200, patched.text


async def _keep_off(client: AsyncClient) -> None:
    turned = await client.put(SWITCH, json={"allowed": False})
    assert turned.status_code == 200, turned.text


RULES = [("forbidden_by_policy", _forbid), ("connector_off_schedule", _keep_off)]


def _is_refused(answer: Any, code: str) -> None:
    assert answer.status_code == 409 and answer.json()["code"] == "not_on_schedule", answer.text
    (one,) = answer.json()["refused_reads"]
    assert (one["connector"], one["operation"], one["code"]) == (SUPPLIER, "suivi_commande", code)
    assert "by hand" in one["sentence"] and "suivi_commande" in answer.json()["detail"]


async def _call(client: AsyncClient, run_id: str, auth: dict[str, str], tool: str = READ) -> dict[str, Any]:
    body = {"numero": "42"} if tool != WRITE else {"modele": "m", "key": "k"}
    called = await client.post(f"{INTERNAL}/{run_id}/tools/{tool}", json=body, headers=auth)
    assert called.status_code == 200, called.text
    return dict(called.json())


async def _listed(client: AsyncClient, run_id: str, auth: dict[str, str]) -> set[str]:
    listed = await client.get(f"{INTERNAL}/{run_id}/tools", headers=auth)
    assert listed.status_code == 200, listed.text
    return {t["name"] for t in listed.json()["tools"]}


async def _by_hand(client: AsyncClient, artifact: str) -> tuple[str, dict[str, str]]:
    made = await client.post(f"{API}/artifacts/{artifact}/again")
    assert made.status_code == 201, made.text
    return await _the_run(made.json()["work_item_id"])


@pytest.mark.parametrize(("code", "rule"), RULES)
async def test_the_agreement_and_the_schedule_are_refused_while_a_run_by_hand_still_reads(
    client: AsyncClient, ready: str, source: Any, code: str, rule: Any
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _state(client, artifact))["refused_reads"] == []
    await rule(client)

    (one,) = (await _state(client, artifact))["refused_reads"]
    assert one["code"] == code
    _is_refused(await _agree(client, artifact), code)
    assert await _delegations() == [], "nothing was agreed"
    _is_refused(await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY}), code)
    assert (await client.get(f"{API}/artifacts/{artifact}/schedule")).status_code == 404
    off = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, "enabled": False})
    assert off.status_code == 200, "a schedule that is off is never refused"
    assert (await client.delete(f"{API}/artifacts/{artifact}/schedule")).status_code == 204

    recipe = (await client.get(f"{API}/artifacts/{artifact}/recipe")).json()
    reach = {t["operation"]: t for t in recipe["revisions"][0]["tools"]}
    assert reach["suivi_commande"]["on_schedule"] == "not_on_schedule", reach
    assert reach["suivi_commande"]["sentence"] == one["sentence"]
    assert reach["commander_poste"]["on_schedule"] == "proposes"

    run_id, auth = await _by_hand(client, artifact)
    assert READ in await _listed(client, run_id, auth)
    source.received.clear()
    assert (await _call(client, run_id, auth))["status_code"] == 200
    assert len(_calls(source)) == 1, "a run by hand makes the read"


@pytest.mark.parametrize(("code", "rule"), RULES)
async def test_a_window_starts_nothing_and_the_schedule_stops_telling_its_owner(
    client: AsyncClient, ready: str, code: str, rule: Any
) -> None:
    from tranibor_api.services.personal_notices import AUTOMATION_STOPPED

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert set_.status_code == 200, set_.text
    await rule(client)
    before = {i.id for i in await _makes()}

    assert await _pass(_next_seven()) == {}
    assert {i.id for i in await _makes()} == before, "no run was started"
    stopped = await _schedule(artifact)
    assert stopped.enabled is False and "suivi_commande" in str(stopped.stopped), stopped.stopped
    assert "by hand" in str(stopped.stopped)
    assert [n for n in await _notices() if n.kind == AUTOMATION_STOPPED]


@pytest.mark.parametrize(("code", "rule"), RULES)
async def test_a_call_of_a_run_already_started_is_refused_and_a_write_is_not_concerned(
    client: AsyncClient, ready: str, source: Any, code: str, rule: Any
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    assert await _scheduled(client, artifact)
    run_id, auth = await _the_run((await _scheduled_item(artifact)).id)
    assert {READ, WRITE} <= await _listed(client, run_id, auth)
    await rule(client)
    source.received.clear()

    listed = await _listed(client, run_id, auth)
    assert READ not in listed and WRITE in listed, listed
    assert (await _call(client, run_id, auth, WRITE))["status_code"] == 202, "a write is still proposed"
    refused = await _call(client, run_id, auth)
    assert refused["status_code"] == 403 and refused["result"]["type"] == code, refused
    assert _calls(source) == [], "nothing left"
    stopped = await _schedule(artifact)
    assert stopped.enabled is False and "suivi_commande" in str(stopped.stopped), stopped.stopped


async def test_a_read_a_person_would_be_asked_about_first_is_refused_too_never_proposed(
    client: AsyncClient, ready: str, source: Any
) -> None:
    """A permission rule that asks a person first (ADR 0257) turns the call into a proposal: the schedule's
    rule comes before it."""
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    assert await _scheduled(client, artifact)
    item = await _scheduled_item(artifact)
    run_id, auth = await _the_run(item.id)
    await put_policy(client, item.project_id, ASKS_FIRST)
    assert (await _call(client, run_id, auth))["status_code"] == 202, "asked first, while nothing refuses it"
    await _keep_off(client)

    refused = await _call(client, run_id, auth)

    assert refused["status_code"] == 403, refused
    assert refused["result"]["type"] == "connector_off_schedule", refused
    assert (await _schedule(artifact)).enabled is False


@pytest.mark.parametrize("code", ["forbidden_by_policy", "connector_off_schedule"])
def test_a_run_that_met_a_refused_read_is_not_said_to_have_gone_well(code: str) -> None:
    """Its script may go on and write a file: it is no new version to announce, but one without that read."""
    from types import SimpleNamespace

    from tranibor_api.services.automations import _failure

    refused: Any = SimpleNamespace(payload={"tool": READ, "refusal": code})
    item: Any = SimpleNamespace(id="w", documents={})
    said = _failure(item, "success", {}, None, None, [refused])
    assert said is not None and "suivi_commande" in said and "not called" in said


async def test_the_consent_given_at_the_provider_is_refused_too(
    client: AsyncClient, ready: str, keycloak: FakeIdentityProvider
) -> None:
    import httpx
    from tranibor_adapters.fakes.identity_provider import ISSUER
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_A)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()
        user.oidc_sub, user.oidc_issuer = KC_SUBJECT, ISSUER
    url = (await _agree(client, artifact)).json()["consent_url"]
    start = await client.get(url)
    back = keycloak.respond(httpx.Request("GET", start.headers["location"]))
    answer = {k: v[0] for k, v in parse_qs(urlparse(back.headers["location"]).query).items()}
    await _forbid(client)  # while the person was away at the provider

    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="fake-idp.test").mock(side_effect=keycloak.respond)
        done = await client.get("/api/v1/auth/callback", params=answer)

    assert done.status_code == 307, done.text
    said = parse_qs(urlparse(done.headers["location"]).query)
    assert said["delegation"] == ["refused"], said
    assert await _delegations() == []


async def test_an_administrator_keeps_a_connector_off_schedules_and_closing_it_leaves_the_value(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async def shown() -> dict[str, Any]:
        items = (await client.get(ASK_CONNECTORS)).json()["items"]
        return next(c for c in items if c["name"] == SUPPLIER)

    assert (await shown())["scheduled_reads"] is True
    forbidden = (await shown())["forbidden_reads"]
    await _forbid(client)
    assert (await shown())["forbidden_reads"] == forbidden + 1

    await _keep_off(client)
    await _keep_off(client)
    assert (await shown())["scheduled_reads"] is False
    assert (await client.delete(f"{ASK_CONNECTORS}/{SUPPLIER}")).status_code == 204
    assert (await client.put(f"{ASK_CONNECTORS}/{SUPPLIER}")).status_code == 200
    assert (await shown())["scheduled_reads"] is False, "closing and opening it leave the value"
    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(select(AuditLog).where(AuditLog.action == "ask.connector.scheduled_reads"))
        ).scalars()
        assert len(list(rows)) == 1, "audited once"

    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await client.put(SWITCH, json={"allowed": True})).status_code == 403


async def test_a_connector_that_cannot_call_as_the_person_has_no_switch(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _granted_run(client, monkeypatch)
    refused = await client.put(f"{ASK_CONNECTORS}/{LEDGER}/scheduled-reads", json={"allowed": False})
    assert refused.status_code == 422 and refused.json()["code"] == "not_offerable", refused.text


async def test_a_granted_read_stands_whatever_the_policy_and_the_switch(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.db.models import ConnectorOperation, OrgConnector
    from tranibor_api.db.session import session_scope

    run_id, auth, _ = await _granted_run(client, monkeypatch, initiated_by=f"subscriber:{EMAIL}")
    async with session_scope(orgs="*") as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == LEDGER))
        ).scalar_one()
        # Flags that would refuse a read made in the person's name: a grant is not one.
        connector.offered_to_ask, connector.scheduled_reads = True, False
        for operation in (
            await session.execute(
                select(ConnectorOperation).where(ConnectorOperation.connector_id == connector.id)
            )
        ).scalars():
            operation.policy = "forbidden"
    await _scheduled_run_of(run_id)
    source.received.clear()

    assert LEDGER_READ in await _listed(client, run_id, auth)
    called = await client.post(
        f"{INTERNAL}/{run_id}/tools/{LEDGER_READ}", json={"numero": "42"}, headers=auth
    )
    assert called.json()["status_code"] == 200, called.text
    assert len(_calls(source)) == 1


async def _scheduled_run_of(run_id: str) -> None:
    """Marks the run's work item as one its schedule started."""
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        run = await session.get(Run, run_id)
        assert run is not None and run.work_item_id
        item = await session.get(WorkItem, run.work_item_id)
        assert item is not None
        item.documents = {
            **(item.documents or {}),
            "make": {"again": {"artifact": "none", "output": "totals.html", "by": "on_schedule"}},
        }


async def test_a_connector_restricted_to_selected_projects_is_not_taken_for_a_forbidden_one(
    client: AsyncClient, ready: str
) -> None:
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_A)
    async with session_scope(orgs="*") as session:
        connector = (
            await session.execute(select(OrgConnector).where(OrgConnector.name == SUPPLIER))
        ).scalar_one()
        connector.availability = "selected_projects"  # Ask lifts it for a person's own space

    assert (await _state(client, artifact))["refused_reads"] == []
