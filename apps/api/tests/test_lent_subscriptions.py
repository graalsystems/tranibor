"""A person lends their own model subscription from their account (ADR 0297, S89-91).

`GET /me/lent-subscriptions`, `PUT` and `DELETE /me/lent-subscriptions/{provider}`: off unless the operator
turned it on; the person's own gesture, freshly authenticated; a whole token of that provider and nothing
else; sealed under the person's own name; never returned, logged or repeated by a refusal; never listed nor
withdrawn by anyone else. `put` goes on refusing the same value, under any name. Each guard removed once
turns a case below red.

This is the account's side only: no run uses the token here (S89-92).
"""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
import structlog
from httpx import AsyncClient
from sqlalchemy import select

from .agent_scopes_kit import add_member, as_user
from .kits import lent_subscriptions as kit
from .kits.lent_subscriptions import (
    ADMIN,
    CAROL,
    CAROLS,
    ME,
    NORTHWIND,
    NOTHING_USED,
    SECOND,
    TOKEN,
    choose,
    ids_of,
    keyring,
    lend,
    mine,
    switch_lending,
    withdraw,
)
from .test_agent_release_channels import token_client

sealed_store = kit.sealed_store
lending = kit.lending

REFRESH = "sk-ant-ort01-" + "Rf5" * 30  # gitleaks:allow
API_KEY = "sk-ant-api03-" + "Kp9" * 30  # gitleaks:allow
#: What the list says of a provider nothing is lent of, and of an organisation that made no choice.
NOT_LENT = {
    "provider": "anthropic",
    "lent": False,
    "updated_at": None,
    "choice": None,
    "stopped": None,
    "usage": None,
    "check": None,
}
NOTHING_IN_PROJECTS: dict[str, Any] = {"in_projects": None, "projects": []}
GOOGLE = "ya29." + "a0AfB_" * 10  # gitleaks:allow


async def _rows() -> list[Any]:
    from tranibor_api.db.models import OrgSecret
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        return list((await session.execute(select(OrgSecret).order_by(OrgSecret.name))).scalars())


async def _audit() -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        return list(
            (
                await session.execute(
                    select(AuditLog).where(AuditLog.action.like("subscription.%")).order_by(AuditLog.ts)
                )
            ).scalars()
        )


# ───────────────────────────── the deployment's switch ─────────────────────────────


async def test_a_deployment_that_did_not_turn_it_on_serves_none_of_the_three_routes(
    client: AsyncClient, admin: str, sealed_store: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.config import get_settings

    assert get_settings().lent_subscriptions is False, "off unless the operator turns it on (ADR 0297 §4)"
    for answer in (await mine(client), await lend(client), await withdraw(client)):
        assert answer.status_code == 404, answer.text
        assert "TRANIBOR_LENT_SUBSCRIPTIONS" in answer.json()["detail"], "the refusal names the switch"
        assert TOKEN not in answer.text
    # Whatever is sent: a body that is not the contract's is not read, so no 422 says the route is there.
    malformed = await client.put(f"{ME}/anthropic", params=NORTHWIND, json={"token": TOKEN})
    assert malformed.status_code == 404, malformed.text
    assert TOKEN not in malformed.text
    assert await _rows() == [], "nothing was sealed"


async def test_turned_off_again_a_person_still_sees_and_withdraws_what_they_lent_and_lends_nothing(
    client: AsyncClient, admin: str, sealed_store: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0297 §4: the switch stops what the platform does with a token, never what its owner may do."""
    switch_lending(monkeypatch, True)
    await add_member(client, CAROL, "contributor")
    lent = await lend(client)
    assert lent.status_code == 200
    switch_lending(monkeypatch, False)

    listed = await mine(client)
    assert listed.status_code == 200, listed.text
    assert listed.json() == {**NOTHING_IN_PROJECTS, "open": False, "items": [lent.json()]}
    assert TOKEN not in listed.text
    replaced = await lend(client, SECOND)
    assert replaced.status_code == 404 and "TRANIBOR_LENT_SUBSCRIPTIONS" in replaced.json()["detail"]
    assert [row.version for row in await _rows()] == [1], "nothing is replaced while it is off"

    await as_user(client, CAROL)
    assert (await mine(client)).status_code == 404, "a teammate who lent nothing is told nothing"
    assert (await withdraw(client)).status_code == 404, "and withdraws nobody's"
    assert len(await _rows()) == 1

    await as_user(client, ADMIN)
    assert (await withdraw(client)).status_code == 204
    assert await _rows() == [], "nothing is kept"
    assert [e.action for e in await _audit()] == ["subscription.lent", "subscription.withdrawn"]
    for gone in (await mine(client), await withdraw(client)):
        assert gone.status_code == 404 and TOKEN not in gone.text


# ───────────────────────────── the person's own gestures ─────────────────────────────


async def test_a_person_lends_replaces_and_withdraws_their_token_and_it_is_never_returned(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    before = await mine(client)
    assert before.status_code == 200, before.text
    assert before.json() == {**NOTHING_IN_PROJECTS, "open": True, "items": [NOT_LENT]}

    with structlog.testing.capture_logs() as logs:
        lent = await lend(client)
    assert lent.status_code == 200, lent.text
    body = lent.json()
    assert set(body) == set(NOT_LENT), "the one item, and no value"
    assert body["choice"] == {
        "serves": "personal",
        "projects": [],
        "on_stop": "ask",
        "reserve_percent": 0,
        "ask": False,
    }, "the narrowest choice"
    assert body["usage"] == NOTHING_USED, "nothing is known of the plan before a run"
    assert (body["provider"], body["lent"]) == ("anthropic", True) and body["updated_at"]
    assert TOKEN not in lent.text
    assert TOKEN not in json.dumps(logs, default=str), "no log holds the value"

    listed = await mine(client)
    assert TOKEN not in listed.text
    assert listed.json() == {**NOTHING_IN_PROJECTS, "open": True, "items": [body]}, "lent, and since when"

    _, user_id = await ids_of(ADMIN)
    (row,) = await _rows()
    assert row.name == f"user/{user_id}/subscription/anthropic", "under the person's own name (ADR 0297 §5)"
    assert row.version == 1
    for column in (row.ciphertext, row.nonce, row.wrapped_dek, row.dek_nonce):
        assert TOKEN.encode() not in bytes(column), "sealed at rest"

    replaced = await lend(client, SECOND)
    assert replaced.status_code == 200 and SECOND not in replaced.text
    (row,) = await _rows()
    assert row.version == 2, "replaced, not duplicated"

    assert (await withdraw(client)).status_code == 204
    assert (await mine(client)).json()["items"] == [NOT_LENT]
    assert await _rows() == [], "withdrawn: nothing is kept"
    assert (await withdraw(client)).status_code == 404, "nothing left to withdraw"

    entries = await _audit()
    assert [(e.action, e.payload) for e in entries] == [
        ("subscription.lent", {"provider": "anthropic", "version": 1}),
        ("subscription.lent", {"provider": "anthropic", "version": 2}),
        ("subscription.withdrawn", {"provider": "anthropic"}),
    ], "audited by provider and version, never by value"
    assert all((e.target_type, e.target_id, e.actor_id) == ("user", user_id, user_id) for e in entries)
    dumped = json.dumps([[e.action, e.payload, e.target_id] for e in entries])
    assert TOKEN not in dumped and SECOND not in dumped


@pytest.mark.parametrize(
    ("value", "quoted"),
    [
        (API_KEY, API_KEY),  # a provider API key is not a subscription
        (REFRESH, REFRESH),  # a refresh token is not what the sign-in tells the person to paste
        (GOOGLE, GOOGLE),  # another provider's token
        (f" {TOKEN}", TOKEN),
        (f"{TOKEN} ", TOKEN),
        (f"{TOKEN}\n", TOKEN),
        (f"{TOKEN}\r\n", TOKEN),
        (f"export CLAUDE_CODE_OAUTH_TOKEN={TOKEN}", TOKEN),
        (f"{TOKEN}{SECOND}"[:60] + " " + SECOND, SECOND),
        (json.dumps({"claudeAiOauth": {"accessToken": TOKEN}}), TOKEN),
        ("", ""),
        ("x" * 5000, "x" * 64),
        ("sk-ant-oat01-" + "Lq4" * 1700, "Lq4" * 20),  # gitleaks:allow
    ],
    ids=[
        "api-key",
        "refresh-token",
        "another-provider",
        "space-before",
        "space-after",
        "newline-after",
        "crlf-after",
        "shell-line",
        "two-tokens",
        "credentials-file",
        "empty",
        "5000-characters",
        "token-shaped-and-too-long",
    ],
)
async def test_a_value_that_is_not_a_token_of_that_provider_is_refused_and_never_repeated(
    client: AsyncClient, admin: str, sealed_store: None, lending: None, value: str, quoted: str
) -> None:
    with structlog.testing.capture_logs() as logs:
        refused = await lend(client, value)
    assert refused.status_code == 422, refused.text
    if quoted:
        assert quoted not in refused.text, "the refusal does not repeat what was pasted"
        assert quoted not in json.dumps(logs, default=str)
    assert (await mine(client)).json()["items"][0]["lent"] is False
    assert await _rows() == [], "nothing was sealed"
    assert await _audit() == []


async def test_a_body_that_is_not_the_contracts_is_refused_without_repeating_it(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    for sent in (
        {"json": {"token": TOKEN}},
        {"json": {"value": TOKEN, "note": SECOND}},
        {"json": {"value": [TOKEN]}},
        {"content": TOKEN.encode(), "headers": {"content-type": "application/json"}},
    ):
        refused = await client.put(f"{ME}/anthropic", params=NORTHWIND, **sent)  # type: ignore[arg-type]
        assert refused.status_code == 422, refused.text
        assert TOKEN not in refused.text and SECOND not in refused.text
    assert await _rows() == []


async def test_only_a_provider_whose_token_can_be_lent_and_only_in_the_persons_own_organisations(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import lent_subscriptions as service

    assert service.PROVIDERS == ("anthropic",)
    for provider in ("google", "openai", "gemini"):
        assert (await lend(client, provider=provider)).status_code == 404, provider
        assert (await lend(client, GOOGLE, provider=provider)).status_code == 404, provider
        assert (await withdraw(client, provider)).status_code == 404, provider

    async with session_scope(orgs=ALL_ORGS) as session:
        session.add(Organization(slug="umbrella", name="Umbrella"))
    elsewhere = {"org": "umbrella"}
    for org in (elsewhere, {"org": "nowhere"}):
        assert (await client.get(ME, params=org)).status_code == 404
        put = await client.put(f"{ME}/anthropic", params=org, json={"value": TOKEN})
        assert put.status_code == 404 and TOKEN not in put.text, "an organisation the caller is not in"
        assert (await client.delete(f"{ME}/anthropic", params=org)).status_code == 404
    assert (await client.get(ME)).status_code == 422, "the organisation is asked for"
    assert await _rows() == []


async def test_a_person_has_their_own_token_and_no_one_elses(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    await add_member(client, CAROL, "contributor")
    assert (await lend(client)).status_code == 200
    await as_user(client, CAROL)
    assert (await mine(client)).json()["items"][0]["lent"] is False, "Carol is told of her own only"
    assert (await withdraw(client)).status_code == 404, "and withdraws her own only"
    assert (await lend(client, CAROLS)).status_code == 200
    assert len(await _rows()) == 2, "one each"
    assert (await withdraw(client)).status_code == 204
    await as_user(client, ADMIN)
    assert (await mine(client)).json()["items"][0]["lent"] is True, "the administrator's is untouched"
    _, admin_id = await ids_of(ADMIN)
    assert [row.name for row in await _rows()] == [f"user/{admin_id}/subscription/anthropic"]


async def test_a_member_removed_from_the_organisation_has_what_they_lent_withdrawn(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    """Out of the organisation, Carol could no longer withdraw her token (`DELETE` answers 404 for an
    organisation she is not in), and nobody else could: her removal withdraws it, with its choice (#3174)."""
    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import ALL_ORGS, session_scope

    await _project(client, "ledger")
    await add_member(client, CAROL, "contributor")
    await add_member(client, CAROL, "contributor", project="ledger")
    await as_user(client, CAROL)
    lent = await client.put(
        f"{ME}/anthropic", params=NORTHWIND, json={"value": CAROLS, "choice": {"serves": "all"}}
    )
    assert lent.status_code == 200, lent.text
    await as_user(client, ADMIN)
    assert (await lend(client)).status_code == 200
    org_id, carol_id = await ids_of(CAROL)
    _, admin_id = await ids_of(ADMIN)

    # Leaving one project is not leaving the organisation: she can still withdraw it herself.
    members = f"/api/v1/orgs/northwind/members/{carol_id}"
    assert (await client.delete(members, params={"project": "ledger"})).status_code == 204
    assert len(await _rows()) == 2

    assert (await client.delete(members)).status_code == 204
    assert [row.name for row in await _rows()] == [f"user/{admin_id}/subscription/anthropic"], (
        "hers is gone, the administrator's is untouched"
    )
    async with session_scope(orgs=ALL_ORGS) as session:
        choices = (await session.execute(select(LentAccount.user_id))).scalars().all()
    assert carol_id not in choices, "her choice goes with it"
    [entry] = [e for e in await _audit() if e.action == "subscription.withdrawn"]
    assert (entry.org_id, entry.target_id, entry.actor_id) == (org_id, carol_id, admin_id)
    assert entry.payload["reason"] == "member_removed" and entry.payload["provider"] == "anthropic"


async def test_lending_is_a_persons_own_gesture_not_a_tokens(
    app: Any, client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    assert (await lend(client)).status_code == 200
    async with await token_client(app, client) as scripted:
        refused = await lend(scripted, SECOND)
        assert refused.status_code == 403 and refused.json()["code"] == "decision_requires_session"
        assert SECOND not in refused.text
        chosen = await scripted.patch(
            f"{ME}/anthropic", params=NORTHWIND, json={"serves": "all", "on_stop": "organisation"}
        )
        assert chosen.status_code == 403 and chosen.json()["code"] == "decision_requires_session"
        withdrawn = await withdraw(scripted)
        assert withdrawn.status_code == 403 and withdrawn.json()["code"] == "decision_requires_session"
        assert (await mine(scripted)).status_code == 200, "reading whether one is lent is not refused"
    (row,) = await _rows()
    assert row.version == 1, "neither replaced nor withdrawn"


async def test_a_machine_account_lends_nothing(
    client: AsyncClient, project: dict[str, Any], sealed_store: None, lending: None
) -> None:
    from tranibor_api.errors import ApiError
    from tranibor_api.rbac import Principal
    from tranibor_api.routers import lent_subscriptions as routes
    from tranibor_api.schemas.lent_subscriptions import LentSubscriptionValue

    base = f"/api/v1/projects/{project['id']}/machine-accounts"
    created = await client.post(base, json={"slug": "partner-app", "display_name": "Partner app"})
    assert created.status_code == 201, created.text
    token = (await client.post(f"{base}/partner-app/tokens", json={"name": "first"})).json()["token"]
    client.cookies.clear()
    bearer = {"Authorization": f"Bearer {token}"}
    for answer in (
        await client.get(ME, params=NORTHWIND, headers=bearer),
        await client.put(f"{ME}/anthropic", params=NORTHWIND, json={"value": TOKEN}, headers=bearer),
        await client.delete(f"{ME}/anthropic", params=NORTHWIND, headers=bearer),
    ):
        assert answer.status_code == 403, answer.text
        assert TOKEN not in answer.text
    assert await _rows() == []

    # The routes' own guard, whatever let the machine in: a machine account is never the person in a session.
    machine = Principal(
        user_id="m-1",
        email="partner-app.x@machines.tranibor.invalid",
        kind="machine",
        org_roles={"northwind": "contributor"},  # type: ignore[dict-item]
        authenticated_at=int(time.time()),
        credential="cookie",
    )
    body = LentSubscriptionValue(value=TOKEN)
    with pytest.raises(ApiError) as lend:
        await routes.lend_my_subscription("anthropic", "northwind", body, None, machine)  # type: ignore[arg-type]
    with pytest.raises(ApiError) as withdraw:
        await routes.withdraw_my_subscription("anthropic", "northwind", None, machine)  # type: ignore[arg-type]
    for refusal in (lend.value, withdraw.value):
        assert refusal.status_code == 403 and refusal.extra == {"code": "decision_requires_session"}
    assert TOKEN not in repr(body), "the body's representation leaves the value out"


async def test_lending_needs_a_recent_authentication_and_withdrawing_does_not(
    client: AsyncClient, admin: str, sealed_store: None, lending: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import freshness
    from tranibor_api.services import lent_subscriptions as service
    from tranibor_api.services import member_secrets

    assert service.FRESH_MINUTES == member_secrets.FRESH_MINUTES == 15
    assert (await lend(client)).status_code == 200
    later = time.time() + 16 * 60
    monkeypatch.setattr(freshness.time, "time", lambda: later)
    stale = await lend(client, SECOND)
    assert stale.status_code == 401 and stale.json()["errors"][0]["error"] == "step_up_required"
    assert SECOND not in stale.text
    (row,) = await _rows()
    assert row.version == 1, "not swapped from a workstation left open"
    assert (await withdraw(client)).status_code == 204, "withdrawing reveals nothing: no step-up"


async def test_without_a_secrets_key_nothing_is_sealed(
    client: AsyncClient, admin: str, lending: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.secret_store import FakeSecretStore, SealedDbSecretStore, set_secret_store

    class PluginStore(FakeSecretStore):
        """A store an extension set, written before a subscription could be lent."""

        put_lent_subscription = None  # type: ignore[assignment]

    monkeypatch.delenv("TRANIBOR_SECRETS_KEKS", raising=False)
    try:
        for store in (SealedDbSecretStore(), FakeSecretStore(available=False), PluginStore()):
            set_secret_store(store)
            refused = await lend(client)
            assert refused.status_code == 409, refused.text
            assert TOKEN not in refused.text
            assert (await mine(client)).json()["items"][0]["lent"] is False
    finally:
        set_secret_store(None)
    assert await _audit() == []


# ───────────────────────────── the store: one write takes it, `put` never ─────────────────────────────


async def test_put_still_refuses_the_same_token_under_any_name_in_both_stores(
    client: AsyncClient, admin: str
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.secret_store import (
        FakeSecretStore,
        NotALentSubscription,
        SealedDbSecretStore,
        lent_subscription_name,
    )
    from tranibor_core.subscription_credentials import SubscriptionCredentialRefusedError

    org_id, user_id = await ids_of(ADMIN)
    lent_name = lent_subscription_name(user_id, "anthropic")
    assert lent_name == f"user/{user_id}/subscription/anthropic"
    for store in (SealedDbSecretStore(keyring()), FakeSecretStore()):
        async with session_scope(orgs=ALL_ORGS) as session:
            for name in (lent_name, "connector/x/api_key", f"user/{user_id}/member/boond/user_token"):
                for value in (TOKEN, f"  {TOKEN}\n", REFRESH):
                    with pytest.raises(SubscriptionCredentialRefusedError) as refused:
                        await store.put(session, org_id, name, value, user_id)
                    assert TOKEN not in str(refused.value) and REFRESH not in str(refused.value)
            for provider, value in (
                ("anthropic", API_KEY),
                ("anthropic", REFRESH),
                ("anthropic", f"{TOKEN}\n"),
                ("anthropic", f" {TOKEN}"),
                ("anthropic", ""),
                ("google", GOOGLE),
                ("google", TOKEN),
            ):
                with pytest.raises(NotALentSubscription) as not_one:
                    await store.put_lent_subscription(session, org_id, user_id, provider, value)
                assert not value or value.strip() not in str(not_one.value), "a refusal never holds the value"
            assert await store.meta(session, org_id, [lent_name, "connector/x/api_key"]) == {}
            meta = await store.put_lent_subscription(session, org_id, user_id, "anthropic", TOKEN)
            assert (meta.name, meta.version, meta.rotated_by) == (lent_name, 1, user_id)
            assert await store.get_many(session, org_id, [lent_name]) == {lent_name: TOKEN}
            await session.rollback()


# ───────────────────────────── the two readers on the workers' side ─────────────────────────────


async def test_the_token_is_opened_for_its_owner_and_provider_only_and_never_with_the_switch_off(
    client: AsyncClient, admin: str, sealed_store: None, lending: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import lent_subscriptions as service

    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)  # her first sign-in creates her account
    await as_user(client, ADMIN)
    assert (await lend(client)).status_code == 200
    org_id, admin_id = await ids_of(ADMIN)
    _, carol_id = await ids_of(CAROL)

    async with session_scope(orgs=ALL_ORGS) as session:
        assert await service.token_for(session, org_id, admin_id, "anthropic") == TOKEN
        assert await service.token_for(session, org_id, carol_id, "anthropic") is None, "never a teammate's"
        assert await service.token_for(session, org_id, None, "anthropic") is None, "a run with no owner"
        assert await service.token_for(session, org_id, "", "anthropic") is None
        assert await service.token_for(session, org_id, admin_id, "google") is None
        assert await service.token_for(session, org_id, admin_id, None) is None
        assert await service.token_for(session, "another-organisation", admin_id, "anthropic") is None
        assert set(await service.lent_choices(session, org_id, admin_id)) == {"anthropic"}
        assert await service.lent_choices(session, org_id, carol_id) == {}
        assert await service.lent_choices(session, org_id, None) == {}
        assert await service.lent_choices(session, "another-organisation", admin_id) == {}

    switch_lending(monkeypatch, False)
    async with session_scope(orgs=ALL_ORGS) as session:
        assert service.served() is False
        assert await service.token_for(session, org_id, admin_id, "anthropic") is None, (
            "off: the sealed row is still there and nothing opens it (ADR 0297 §4)"
        )
        assert await service.lent_choices(session, org_id, admin_id) == {}
    assert len(await _rows()) == 1

    switch_lending(monkeypatch, True)
    assert (await withdraw(client)).status_code == 204
    async with session_scope(orgs=ALL_ORGS) as session:
        assert await service.token_for(session, org_id, admin_id, "anthropic") is None, "withdrawn"
        assert await service.lent_choices(session, org_id, admin_id) == {}


# ───────────────────────────── the person's choice (S89-93, ADR 0303) ─────────────────────────────


async def _switch_projects(client: AsyncClient, value: str | None) -> Any:
    return await client.patch("/api/v1/orgs/northwind", json={"project_subscriptions": value})


async def _project(client: AsyncClient, slug: str) -> None:
    made = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": slug, "name": slug.title(), "config": {"slug": slug, "org": "northwind"}},
    )
    assert made.status_code == 201, made.text


async def _policy(slug: str, *, masks: bool, pii: str = "off") -> None:
    """The project's active policy, its masking of secrets and its guard of personal data set."""
    from tranibor_api.db.models import PolicyDef, Project
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.definitions import policy_model

    async with session_scope(orgs=ALL_ORGS) as session:
        row = (
            await session.execute(
                select(PolicyDef)
                .join(Project, Project.id == PolicyDef.project_id)
                .where(Project.slug == slug, PolicyDef.is_active.is_(True))
            )
        ).scalar_one()
        document = policy_model(row).model_dump(mode="json", exclude_none=True)
        row.json_doc = {
            **document,
            "sandbox": {**document["sandbox"], "llm_security_analyzer": masks},
            "content": {**document.get("content", {}), "pii": {"mode": pii}},
        }


async def test_only_the_organisation_s_administrator_lets_subscriptions_into_projects(
    client: AsyncClient, admin: str
) -> None:
    """Off until it is chosen, read by every member, and taken back by `null` (ADR 0303 §3)."""

    async def read() -> Any:
        return (await client.get("/api/v1/orgs")).json()["items"][0]["project_subscriptions"]

    assert await read() is None
    for value in ("unmasked_projects", "every_project", None):
        changed = await _switch_projects(client, value)
        assert changed.status_code == 200 and changed.json()["project_subscriptions"] == value, changed.text
        assert await read() == value
    for value in ("yes", "", "true"):
        assert (await _switch_projects(client, value)).status_code == 422
    await _switch_projects(client, "every_project")
    await add_member(client, CAROL, "contributor")
    await as_user(client, CAROL)
    refused = await _switch_projects(client, None)
    assert refused.status_code == 403
    assert "its org_admin's choice" in refused.text, "refused a platform administrator who is not one too"
    assert await read() == "every_project", "a member reads what was decided"


async def test_the_projects_a_person_may_choose_say_why_masking_keeps_one_out(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    for slug, masks, pii in (
        ("open-one", False, "off"),
        ("masked-one", True, "off"),
        ("pii-one", False, "mask"),
    ):
        await _project(client, slug)
        await _policy(slug, masks=masks, pii=pii)

    async def refused() -> dict[str, Any]:
        listed = (await mine(client)).json()
        return {p["slug"]: p["refused"] for p in listed["projects"] if p["slug"].endswith("-one")}

    assert (await mine(client)).json()["projects"] == [], "nothing to choose while it is off"
    await _switch_projects(client, "unmasked_projects")
    assert await refused() == {"masked-one": "masked", "pii-one": "masked", "open-one": None}
    await _switch_projects(client, "every_project")
    assert await refused() == {"masked-one": None, "pii-one": None, "open-one": None}

    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import ALL_ORGS, session_scope

    for ceiling in ({"guardrails": {"secret_masking": "required"}}, {"content": {"pii": {"mode": "mask"}}}):
        async with session_scope(orgs=ALL_ORGS) as session:
            org = (
                await session.execute(select(Organization).where(Organization.slug == "northwind"))
            ).scalar_one()
            org.settings = {**(org.settings or {}), "policy_ceiling": {"ceiling": ceiling}}
        assert set((await refused()).values()) == {"masking_required"}, "no switch lifts the ceiling"


async def test_a_person_chooses_where_their_subscription_serves_and_keeps_it_when_replacing_the_token(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    await _project(client, "ledger")
    assert (await choose(client, serves="all")).status_code == 404, "nothing is lent"
    lent = await client.put(
        f"{ME}/anthropic",
        params=NORTHWIND,
        json={"value": TOKEN, "choice": {"serves": "projects", "projects": ["ledger"]}},
    )
    assert lent.status_code == 200, lent.text
    assert lent.json()["choice"] == {
        "serves": "projects",
        "projects": ["ledger"],
        "on_stop": "ask",
        "reserve_percent": 0,
        "ask": False,
    }

    chosen = await choose(client, serves="all", on_stop="organisation")
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["choice"] == {
        "serves": "all",
        "projects": [],
        "on_stop": "organisation",
        "reserve_percent": 0,
        "ask": False,
    }
    assert (await mine(client)).json()["items"][0] == chosen.json()

    # A stop the workers wrote is shown, and forgotten once the token is replaced; the choice is kept.
    org_id, user_id = await ids_of(ADMIN)
    await _stopped(user_id, "subscription_limit")
    assert (await mine(client)).json()["items"][0]["stopped"]["reason"] == "subscription_limit"
    replaced = await lend(client, SECOND)
    assert replaced.json()["stopped"] is None
    assert replaced.json()["choice"] == {
        "serves": "all",
        "projects": [],
        "on_stop": "organisation",
        "reserve_percent": 0,
        "ask": False,
    }

    # Withdrawn and lent again, it starts from the narrowest choice.
    assert (await withdraw(client)).status_code == 204
    assert (await lend(client)).json()["choice"]["serves"] == "personal"

    [entry] = [e for e in await _audit() if e.action == "subscription.chosen"]
    assert entry.payload["before"]["projects"] == ["ledger"] and entry.payload["after"]["serves"] == "all"
    assert (entry.org_id, entry.actor_id) == (org_id, user_id)


async def _stopped(user_id: str, reason: str) -> None:
    from datetime import UTC, datetime

    from tranibor_api.db.models import LentAccount
    from tranibor_api.db.session import ALL_ORGS, session_scope

    async with session_scope(orgs=ALL_ORGS) as session:
        row = (await session.execute(select(LentAccount).where(LentAccount.user_id == user_id))).scalar_one()
        row.stopped_reason, row.stopped_at = reason, datetime.now(UTC)


async def test_a_choice_that_cannot_be_kept_is_refused_and_seals_nothing(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    await _project(client, "ledger")
    wrong: list[dict[str, Any]] = [
        {"serves": "projects"},
        {"serves": "projects", "projects": ["nowhere"]},
        {"serves": "all", "projects": ["ledger"]},
        {"serves": "everybody"},
        {"serves": "all", "on_stop": "retry"},
        {"on_stop": "ask"},
        {"serves": "all", "reserve_percent": -1},
        {"serves": "all", "reserve_percent": 91},
        {"serves": "all", "reserve_percent": 12.5},
    ]
    for choice in wrong:
        refused = await client.put(
            f"{ME}/anthropic", params=NORTHWIND, json={"value": TOKEN, "choice": choice}
        )
        assert refused.status_code == 422, (choice, refused.text)
        assert TOKEN not in refused.text
    assert await _rows() == []
    assert (await lend(client)).status_code == 200
    for choice in wrong:
        assert (await choose(client, **choice)).status_code == 422, choice
    assert (await mine(client)).json()["items"][0]["choice"]["serves"] == "personal"


async def test_a_member_chooses_only_projects_they_read_and_only_for_themselves(
    client: AsyncClient, admin: str, sealed_store: None, lending: None
) -> None:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services import lent_subscriptions as service

    await _switch_projects(client, "every_project")
    await add_member(client, CAROL, "contributor")
    assert (await lend(client)).status_code == 200
    await as_user(client, CAROL)
    assert (await choose(client, serves="all")).status_code == 404, "the administrator's is not hers"
    assert (await lend(client, CAROLS)).status_code == 200
    assert (await choose(client, serves="all")).status_code == 200
    org_id, admin_id = await ids_of(ADMIN)
    _, carol_id = await ids_of(CAROL)
    async with session_scope(orgs=ALL_ORGS) as session:
        mine = await service.lent_choices(session, org_id, admin_id)
        hers = await service.lent_choices(session, org_id, carol_id)
    assert (mine["anthropic"].serves, hers["anthropic"].serves) == ("personal", "all")
