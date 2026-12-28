# SPDX-License-Identifier: Apache-2.0
"""An action calls a connector that answers a person only as whoever approves it (ADR 0385, S100-13).

X and LinkedIn publish for a person and hold no credential of the organisation. Before this, a workflow's
action called them with nobody's token, so no workflow could publish there. The connector is the consent
tests' invented supplier, declared `user_consent` and nothing else; the source records every token it gets.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

import pytest
from httpx import ASGITransport, AsyncClient
from tranibor_adapters.fakes.oauth_provider import FakeOAuthProvider

from .conftest import login
from .kits.connected_accounts import (  # noqa: F401 - fixtures imported for their use here
    _consent,
    _consent_config,
    _declare,
    provider,
    sealed_store,
)
from .kits.user_exchange import _calls, source  # noqa: F401
from .test_agent_sessions import ORG

CALL = {"connector": "fournisseur", "operation": "suivi_commande", "arguments": {"numero": "42"}}
DEV, OWNER = "dev@northwind.dev", "po@northwind.dev"


async def _member(client: AsyncClient, email: str, role: str) -> None:
    response = await client.post(f"{ORG}/members", json={"email": email, "role": role})
    assert response.status_code in {200, 201}, response.text


async def _open_session(app: Any, email: str) -> AsyncClient:
    other = AsyncClient(transport=ASGITransport(app=app), base_url="http://test")
    await login(other, email)
    return other


async def _declared(client: AsyncClient, provider: FakeOAuthProvider) -> None:
    """The connector, discovered with the administrator's own account, which is then disconnected."""
    config = _consent_config() | {"identity_modes": ["user_consent"]}
    created = await client.post(
        f"{ORG}/connectors", json={"name": "fournisseur", "type": "mcp", "config": config}
    )
    assert created.status_code == 201, created.text
    await _consent(client, provider, [])
    assert (await client.post(f"{ORG}/connectors/fournisseur/discover")).status_code == 200
    opened = await client.patch(
        f"{ORG}/connectors/fournisseur/operations/suivi_commande", json={"policy": "allowed"}
    )
    assert opened.status_code == 200, opened.text
    gone = await client.delete("/api/v1/me/connected-accounts/fournisseur", params={"org": "northwind"})
    assert gone.status_code in {200, 204}, gone.text


async def _proposed(client: AsyncClient, app: Any, pid: str, **extra: Any) -> dict[str, Any]:
    await _member(client, DEV, "contributor")
    dev = await _open_session(app, DEV)
    try:
        body = {"kind": "post", "title": "Post", "effects": [{"effect": "connector.call", "with": CALL}]}
        response = await dev.post(f"/api/v1/projects/{pid}/actions", json=body | extra)
        assert response.status_code == 201, response.text
        return dict(response.json())
    finally:
        await dev.aclose()


async def _play(action_id: str) -> dict[str, Any]:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectContext, effect

    async with session_scope() as session:
        action = await session.get(Action, action_id)
        assert action is not None
        project = await session.get(Project, action.project_id)
        assert project is not None
        ctx = EffectContext(session, action, project)
        return await effect("connector.call")(ctx, dict(action.effects[0]["with"]))


async def test_the_call_goes_out_with_the_approver_s_token_once_their_account_is_connected(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    await _declared(client, provider)
    action = await _proposed(client, app, project["id"])
    assert action["called_as_approver"] == ["fournisseur"], "the page says whose account it goes out from"
    decision = f"/api/v1/projects/{project['id']}/actions/{action['id']}/decision"

    refused = await client.post(decision, json={"decision": "approve"})

    assert refused.status_code == 409, refused.text
    problem = refused.json()
    assert problem["code"] == "account_not_connected" and problem["connector"] == "fournisseur"
    assert problem["connect_url"].endswith(
        "/me/connected-accounts/fournisseur/connect?"
        + urlencode({"org": "northwind", "return": f"/p/{project['slug']}/actions/{action['id']}"})
    ), "the link comes back to the action (#3919)"
    assert problem["accounts"] == [{"connector": "fournisseur", "connect_url": problem["connect_url"]}]
    still = (await client.get(f"/api/v1/projects/{project['id']}/actions/{action['id']}")).json()
    assert still["status"] == "pending_approval" and still["decisions"] == [], "nothing was decided"

    await _consent(client, provider, [])
    source.received.clear()
    approved = await client.post(decision, json={"decision": "approve"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["called_as_approver"] == [], "said while it waits, not after"
    await _play(action["id"])

    (headers,) = _calls(source)
    assert headers["authorization"].removeprefix("Bearer ") in provider.access_tokens


async def test_an_account_whose_token_has_ended_is_asked_for_again_before_the_approval(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    """ADR 0388: a source that renews no token is connected until its end, and nobody approves past it."""
    from sqlalchemy import update
    from tranibor_api.db.models import ConnectedAccount
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_core import utcnow

    provider.refreshing, provider.access_ttl_s = False, 60 * 24 * 3600
    await _declared(client, provider)
    await _consent(client, provider, [])
    async with session_scope(orgs=ALL_ORGS) as session:
        await session.execute(update(ConnectedAccount).values(expires_at=utcnow()))
    action = await _proposed(client, app, project["id"])
    decision = f"/api/v1/projects/{project['id']}/actions/{action['id']}/decision"
    refused = await client.post(decision, json={"decision": "approve"})
    assert refused.status_code == 409 and refused.json()["code"] == "account_not_connected", refused.text

    await _consent(client, provider, [])
    approved = await client.post(decision, json={"decision": "approve"})
    assert approved.status_code == 200, approved.text


async def test_every_missing_account_is_named_at_once(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    """Two services to connect cost one refusal, not one each; a connected one is not asked again (#3919)."""
    from sqlalchemy import update
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope

    await _declared(client, provider)
    config = _consent_config() | {"identity_modes": ["user_consent"]}
    second = {"name": "transporteur", "type": "mcp", "config": config}
    assert (await client.post(f"{ORG}/connectors", json=second)).status_code == 201
    action = await _proposed(client, app, project["id"])
    async with session_scope() as session:
        both = [
            {"effect": "connector.call", "with": CALL | {"connector": n}}
            for n in ("fournisseur", "transporteur")
        ]
        await session.execute(update(Action).where(Action.id == action["id"]).values(effects=both))
    decision = f"/api/v1/projects/{project['id']}/actions/{action['id']}/decision"

    refused = (await client.post(decision, json={"decision": "approve"})).json()
    assert refused["code"] == "account_not_connected"
    assert [account["connector"] for account in refused["accounts"]] == ["fournisseur", "transporteur"]
    back = urlencode({"return": f"/p/{project['slug']}/actions/{action['id']}"})
    for account in refused["accounts"]:
        assert account["connect_url"].endswith(back) and account["connect_url"] in refused["detail"]
    assert refused["connector"] == "fournisseur", "the first, for a client that reads one"

    await _consent(client, provider, [])
    again = (await client.post(decision, json={"decision": "approve"})).json()
    assert [account["connector"] for account in again["accounts"]] == ["transporteur"]


async def test_a_rejection_and_a_first_approval_of_two_need_no_account(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    await _declared(client, provider)
    await _member(client, OWNER, "project_owner")
    two = {"approval": {"approvers": [{"role": "project_owner", "min": 2}]}}
    action = await _proposed(client, app, project["id"], **two)
    base = f"/api/v1/projects/{project['id']}/actions"
    first = await client.post(f"{base}/{action['id']}/decision", json={"decision": "approve"})
    assert first.status_code == 200 and first.json()["status"] == "pending_approval", first.text
    owner = await _open_session(app, OWNER)
    try:
        last = await owner.post(f"{base}/{action['id']}/decision", json={"decision": "approve"})
        assert last.status_code == 409, "the approval that releases it is whose account is used"
        no = await owner.post(f"{base}/{action['id']}/decision", json={"decision": "reject", "reason": "no"})
        assert no.status_code == 200, no.text
    finally:
        await owner.aclose()


async def test_the_policy_alone_never_approves_it_and_nobody_s_approval_sends_nothing(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    from tranibor_api.db.models import Action, Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services.actions import action_policy, approved_by_policy

    await _declared(client, provider)
    action = await _proposed(client, app, project["id"])
    source.received.clear()
    async with session_scope() as session:
        row = await session.get(Action, action["id"])
        owner = await session.get(Project, project["id"])
        assert row is not None and owner is not None
        worst, reasons = await action_policy(session, owner, row.effects, {})
        assert worst == "approval" and "called as the person who approves" in reasons[0]
        await approved_by_policy(session, owner, row)

    with pytest.raises(EffectRefused, match="answers a person only, and nobody approved it"):
        await _play(action["id"])
    assert _calls(source) == []


async def test_an_approver_who_left_the_organisation_is_replaced_by_nobody(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    from sqlalchemy import update
    from tranibor_api.db.models import Action
    from tranibor_api.db.session import session_scope
    from tranibor_api.effects import EffectRefused

    await _declared(client, provider)
    action = await _proposed(client, app, project["id"])
    async with session_scope() as session:
        left = [{"by": "gone@northwind.dev", "decision": "approve"}]
        values = {"status": "approved", "decisions": left}
        await session.execute(update(Action).where(Action.id == action["id"]).values(**values))
    source.received.clear()

    with pytest.raises(EffectRefused, match="no longer a member"):
        await _play(action["id"])
    assert _calls(source) == []


async def test_a_connector_with_its_own_identity_is_called_as_before(
    client: AsyncClient,
    project: dict[str, Any],
    app: Any,
    provider: FakeOAuthProvider,
    source: Any,
    sealed_store: None,
) -> None:
    await _declare(client)  # `service` and `user_consent`
    action = await _proposed(client, app, project["id"])
    assert action["called_as_approver"] == []
    approved = await client.post(
        f"/api/v1/projects/{project['id']}/actions/{action['id']}/decision", json={"decision": "approve"}
    )
    assert approved.status_code == 200, approved.text
    source.received.clear()
    await _play(action["id"])
    (headers,) = _calls(source)
    assert headers["authorization"] == "Bearer supplier-key"
