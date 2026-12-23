"""An administrator grants a service connector's reads to named members' automations (ADR 0334 §10, S102-09).

A connector that answers under its own identity only is never offered to Ask. An organisation administrator
grants chosen read operations of it to members or groups, with optional argument constraints (ADR 0128) and an
expiry of at most a year; a write is never granted, and nobody else grants. A granted member's recipe names
those operations, each call is checked against the grant before it leaves and made in the connector's own
identity, by hand and on the schedule; a revoked or expired grant refuses the next call. Each guard removed
once turns a case below red. The connectors and the data are invented (the broker tests' supplier).
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
from tranibor_core import utcnow

from .agent_scopes_kit import add_member, as_user
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_jobs import QUESTION, SCRIPT, _makes, checker, store  # noqa: F401
from .kits.recipe_tools import CLAIMED, INTERNAL, _ready, _recipe_run
from .kits.task_inputs import _actions, _call
from .kits.user_exchange import EMAIL, _calls, idp, source  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"
GRANTS = f"{ORG}/automation-grants"
LEDGER = "ledger"
READ = f"{LEDGER}__suivi_commande"
TOOLS = [{"connector": LEDGER, "operations": ["suivi_commande"]}]
#: One order only: the grant's argument constraint (ADR 0128), on the argument the fake supplier declares.
ONE_ORDER = {"properties": {"numero": {"const": "42"}}, "required": ["numero"]}
CAROL = "carol@northwind.dev"


async def _ledger(client: AsyncClient) -> None:
    """A connector that answers under its own identity only (one organisation key), discovered: Ask never
    offers it."""
    body = {"name": LEDGER, "type": "mcp",
            "config": {"url": "https://ledger.test/mcp", "identity_modes": ["service"]},
            "secret_refs": {"token": "env:CONNECTOR_TEST_SUPPLIER_KEY"}}  # fmt: skip
    created = await client.post(f"{ORG}/connectors", json=body)
    assert created.status_code == 201, created.text
    assert (await client.post(f"{ORG}/connectors/{LEDGER}/discover")).status_code == 200


def _body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "connector": LEDGER,
        "operations": [{"name": "suivi_commande", "arguments": ONE_ORDER}],
        "members": [EMAIL],
        "expires_at": (utcnow() + timedelta(days=30)).isoformat(),
        "reason": "the weekly reconciliation",
    }
    return {**body, **changes}


async def _granted(client: AsyncClient, **changes: Any) -> dict[str, Any]:
    made = await client.post(GRANTS, json=_body(**changes))
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _granted_run(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, *, initiated_by: str | None = None
) -> tuple[str, dict[str, str], dict[str, Any]]:
    """The ledger granted to the person's automations (one order), and a recipe's run that names it."""
    conversation = await _ready(client, monkeypatch)
    await _ledger(client)
    grant = await _granted(client)
    run_id, auth = await _recipe_run(client, conversation, initiated_by=initiated_by, tools=TOOLS)
    return run_id, auth, grant


async def _read(client: AsyncClient, run_id: str, auth: dict[str, str], number: str) -> dict[str, Any]:
    called = await client.post(
        f"{INTERNAL}/{run_id}/tools/{READ}", json={"numero": number}, headers={**auth, **CLAIMED}
    )
    assert called.status_code == 200, called.text
    return dict(called.json())


# ───────────────────────── granting ─────────────────────────


async def test_only_reads_of_a_connector_in_its_own_identity_are_granted_and_only_by_an_administrator(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, AutomationGrant
    from tranibor_api.db.session import session_scope

    await _ready(client, monkeypatch)  # `fournisseur` is opened to Ask, called as the person
    await _ledger(client)
    listed = await client.get(GRANTS)
    assert listed.status_code == 200, listed.text
    (grantable,) = listed.json()["grantable"]
    assert grantable["name"] == LEDGER, "a connector called as the person is reached through Ask, not granted"
    assert {o["name"] for o in grantable["operations"]} == {"suivi_commande", "stock"}, "its reads only"

    refusals = {
        "write_not_grantable": _body(operations=[{"name": "commander_poste"}]),
        "not_grantable": _body(connector="fournisseur", operations=[{"name": "suivi_commande"}]),
        "unknown_operation": _body(operations=[{"name": "absent"}]),
        "grant_constraint_invalid": _body(
            operations=[{"name": "suivi_commande", "arguments": {"properties": {"card": {"const": "1"}}}}]
        ),
        "unknown_member": _body(members=["nobody@elsewhere.dev"]),
        "nobody_granted": _body(members=[], groups=[]),
        "grant_expiry": _body(expires_at=(utcnow() + timedelta(days=366)).isoformat()),
    }
    for code, body in refusals.items():
        refused = await client.post(GRANTS, json=body)
        assert refused.status_code == 422 and refused.json()["code"] == code, (code, refused.text)
    past = await client.post(GRANTS, json=_body(expires_at=(utcnow() - timedelta(minutes=1)).isoformat()))
    assert past.json()["code"] == "grant_expiry"
    without_expiry = {k: v for k, v in _body().items() if k != "expires_at"}
    assert (await client.post(GRANTS, json=without_expiry)).status_code == 422, "an expiry is required"

    grant = await _granted(client)
    assert grant["state"] == "live" and grant["members"] == [EMAIL] and grant["granted_by"] == EMAIL

    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    assert (await client.post(GRANTS, json=_body())).status_code == 403, "a member does not grant"
    assert (await client.get(GRANTS)).status_code == 403
    assert (await client.delete(f"{GRANTS}/{grant['id']}")).status_code == 403, "nor revokes"
    async with session_scope(orgs="*") as session:
        rows = (await session.execute(select(AutomationGrant))).scalars().all()
        assert [r.id for r in rows] == [grant["id"]], "nothing refused was kept"
        assert rows[0].revoked_at is None
        actions = (
            await session.execute(select(AuditLog.action).where(AuditLog.action.like("automation_grant.%")))
        ).scalars()
        assert list(actions) == ["automation_grant.granted"], "journaled"


# ───────────────────────── a granted member's recipe ─────────────────────────


async def test_a_granted_recipe_reads_in_the_connector_s_identity_within_the_constraint(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id, auth, _ = await _granted_run(client, monkeypatch)
    listed = await client.get(f"{INTERNAL}/{run_id}/tools", headers=auth)
    assert [t["name"] for t in listed.json()["tools"]] == [READ], "exactly the granted read"
    source.received.clear()

    allowed = await _read(client, run_id, auth, "42")
    assert allowed["status_code"] == 200, allowed
    (headers,) = _calls(source)
    assert headers["authorization"] == "Bearer supplier-key", "in the connector's own identity"

    outside = await _read(client, run_id, auth, "43")
    assert outside["status_code"] == 403 and outside["result"]["type"] == "grant_constraint", outside
    assert "/numero" in outside["result"]["error"]
    assert len(_calls(source)) == 1, "a call outside the grant never left"


async def test_the_rule_the_form_writes_refuses_an_argument_left_out(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """S108-08: the console types its fields from the connector's page, and writes each limited argument as
    required, so that a call that leaves it out does not escape the limit."""
    conversation = await _ready(client, monkeypatch)
    # An argument the operation may go without: only the grant's `required` then refuses leaving it out.
    lookup = next(t for t in source.tools if t["name"] == "suivi_commande")
    lookup["inputSchema"] = {"type": "object", "properties": {"numero": {"type": "string"}}}
    await _ledger(client)
    typed = {
        o["name"]: o["input_schema"]
        for o in (await client.get(f"{ORG}/connectors/{LEDGER}")).json()["operations"]
    }
    assert typed["suivi_commande"]["properties"] == {"numero": {"type": "string"}}
    written = {"properties": {"numero": {"enum": ["42", "44"]}}, "required": ["numero"]}
    await _granted(client, operations=[{"name": "suivi_commande", "arguments": written}])
    run_id, auth = await _recipe_run(client, conversation, tools=TOOLS)
    source.received.clear()

    assert (await _read(client, run_id, auth, "44"))["status_code"] == 200
    for arguments in ({"numero": "43"}, {}):
        called = await client.post(
            f"{INTERNAL}/{run_id}/tools/{READ}", json=arguments, headers={**auth, **CLAIMED}
        )
        result = called.json()
        assert result["status_code"] == 403 and result["result"]["type"] == "grant_constraint", (
            arguments,
            result,
        )
    assert len(_calls(source)) == 1, "neither left"


async def test_a_scheduled_run_reaches_a_granted_operation(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Nobody stands behind a scheduled run: the grant is the standing permission ADR 0334 §3 asks for.
    run_id, auth, _ = await _granted_run(client, monkeypatch, initiated_by=f"subscriber:{EMAIL}")
    source.received.clear()

    called = await _read(client, run_id, auth, "42")

    assert called["status_code"] == 200, called
    (headers,) = _calls(source)
    assert headers["authorization"] == "Bearer supplier-key"
    outside = await _read(client, run_id, auth, "7")
    assert outside["result"]["type"] == "grant_constraint", "the constraint binds a scheduled run too"


async def test_a_revoked_or_expired_grant_refuses_the_next_call(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    idp: FakeIdentityProvider,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog, AutomationGrant
    from tranibor_api.db.session import session_scope

    run_id, auth, grant = await _granted_run(client, monkeypatch)
    assert (await _read(client, run_id, auth, "42"))["status_code"] == 200

    assert (await client.delete(f"{GRANTS}/{grant['id']}")).status_code == 204
    assert (await client.delete(f"{GRANTS}/{grant['id']}")).status_code == 204, "idempotent"
    source.received.clear()
    revoked = await _read(client, run_id, auth, "42")
    assert revoked["status_code"] == 403 and revoked["result"]["type"] == "not_granted", revoked
    assert _calls(source) == []
    (shown,) = (await client.get(GRANTS)).json()["items"]
    assert shown["state"] == "revoked" and shown["revoked_by"] == EMAIL

    again = await _granted(client)
    assert (await _read(client, run_id, auth, "42"))["status_code"] == 200, "granted again, read again"
    async with session_scope(orgs="*") as session:
        row = await session.get(AutomationGrant, again["id"])
        assert row is not None
        row.expires_at = utcnow() - timedelta(seconds=1)
    source.received.clear()
    expired = await _read(client, run_id, auth, "42")
    assert expired["status_code"] == 403 and expired["result"]["type"] == "grant_expired", expired
    assert _calls(source) == []
    async with session_scope(orgs="*") as session:
        actions = list(
            (
                await session.execute(
                    select(AuditLog.action).where(AuditLog.action == "automation_grant.revoked")
                )
            ).scalars()
        )
    assert actions == ["automation_grant.revoked"], "revoked once, journaled once"


async def test_a_recipe_names_an_operation_of_a_connector_in_its_own_identity_only_under_a_live_grant(
    client: AsyncClient,
    org: str,
    plugins: Path,
    upstream: Upstream,
    source: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conversation = await _ready(client, monkeypatch)
    await _ledger(client)
    proposal = {"task": "make", "inputs": {"question": QUESTION, "script": SCRIPT, "tools": TOOLS}}

    told = await _call(conversation, proposal)
    assert told.startswith("task not proposed") and READ in told, "no grant: Ask never offers the ledger"

    grant = await _granted(client, members=[], groups=["finance"])
    told = await _call(conversation, proposal)
    assert told.startswith("task not proposed"), "granted to a group the member is not in"

    await client.delete(f"{GRANTS}/{grant['id']}")
    await _granted(client)
    told = await _call(conversation, proposal)
    assert "NOTHING was started" in told, told
    assert [a.status for a in await _actions(conversation)] == ["proposed"]
    assert await _makes() == []
