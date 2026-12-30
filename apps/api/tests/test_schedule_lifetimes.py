# SPDX-License-Identifier: Apache-2.0
"""A live schedule holds its discussion, and an agreement says when it really ends (S108-06, ADR 0356 §7-8).

Each guard has its test. The retention pass leaves a discussion whose artifact has a schedule that is on or
paused, suspended or not, without letting held ones fill its batch; a stopped or removed schedule gives it
back, as does its owner's departure, and an erasure somebody asks for takes it anyway; a scheduled run moves
the discussion's clock, once per window, and so does a resume.
An agreement that holds an offline token ends at the sooner of the days agreed and of the identity provider's
bound, for a row granted before the bound too; its owner is told once, in person, before it ends, and renews
it while it holds, which leaves the schedule as it is. The connector and the data are invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.identity_provider import FakeIdentityProvider
from tranibor_adapters.fakes.notify import FakeNotifier

from .kits.automation_delegations import (  # noqa: F401
    SCRIPT_A,
    _agree,
    _delegations,
    _made,
    _notices,
    _read,
    _scheduled,
    _scheduled_item,
    _sealed,
    _state,
    _the_run,
    keycloak,
)
from .kits.conversations import ME
from .kits.discussion_offers import plugins  # noqa: F401
from .kits.make_again import API, DAILY, _made_once, _next_seven, _pass, _schedule
from .kits.make_jobs import _conversation, checker, store  # noqa: F401
from .kits.user_exchange import EMAIL, idp, source  # noqa: F401
from .kits.write_batches import ready  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"


# ───────────────────────── the discussion's retention ─────────────────────────


async def _record(conversation: str) -> Any:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, conversation)
        if row is not None:
            session.expunge(row)
        return row


async def _due(conversation: str, days_ago: int = 1) -> None:
    """Its retention passed."""
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_core import utcnow

    async with session_scope(orgs="*") as session:
        row = await session.get(AgentSessionRecord, conversation)
        assert row is not None
        row.retention_until = utcnow() - timedelta(days=days_ago)


async def _purge(**kwargs: Any) -> int:
    from tranibor_api.db.session import ALL_ORGS, session_scope
    from tranibor_api.services.assistant_retention import purge_conversations
    from tranibor_core import utcnow

    async with session_scope(orgs=ALL_ORGS) as session:
        return await purge_conversations(session, utcnow(), **kwargs)


async def _set_schedule(artifact: str, **values: Any) -> None:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.make_again import schedule_of

    async with session_scope(orgs="*") as session:
        found = await schedule_of(session, artifact)
        assert found is not None
        for name, value in values.items():
            setattr(found, name, value)


async def _put(client: AsyncClient, artifact: str, **extra: Any) -> None:
    put = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY, **extra})
    assert put.status_code == 200, put.text


async def test_the_retention_holds_a_discussion_while_its_schedule_is_on_and_gives_it_back_after(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any
) -> None:
    conversation, _, artifact = await _made_once(client)
    await _put(client, artifact)
    await _due(conversation)

    assert await _purge() == 0, "a schedule that is on reads this discussion's files"
    await _set_schedule(artifact, suspended_at=datetime.now(UTC), suspended_reason="too often")
    assert await _purge() == 0, "a suspended one may be resumed"
    assert await _record(conversation) is not None
    await _set_schedule(artifact, suspended_at=None, suspended_reason=None)

    assert (await client.delete(f"{API}/artifacts/{artifact}/schedule")).status_code == 204
    assert await _purge() == 1
    assert await _record(conversation) is None


@pytest.mark.parametrize("before", ["suspended", "paused", "on"])
async def test_one_whose_owner_left_no_longer_holds_their_discussion(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any, before: str
) -> None:
    """Suspended or paused, it meets no window, so nothing but the departure ends it; a departure turns a
    schedule off as a pause does (`spaces.freeze`, ADR 0348 §10), and what they leave is not kept for it. The
    suspension stays, and holds whoever comes back."""
    from sqlalchemy import delete
    from tranibor_api.db.models import Membership, Organization, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import spaces

    conversation, _, artifact = await _made_once(client)
    await _put(client, artifact, enabled=before != "paused")
    if before == "suspended":
        await _set_schedule(artifact, suspended_at=datetime.now(UTC), suspended_reason="too often")
    await _due(conversation)
    assert await _purge() == 0

    async with session_scope(orgs="*") as session:
        owner = await session.get(User, (await _schedule(artifact)).owner_user_id)
        northwind = await session.scalar(select(Organization).where(Organization.slug == "northwind"))
        assert owner is not None and northwind is not None
        await session.execute(delete(Membership).where(Membership.user_id == owner.id))
        await spaces.freeze(session, northwind, owner)

    left = await _schedule(artifact)
    assert left.enabled is False and left.stopped is None
    assert (left.suspended_at is not None) is (before == "suspended")
    await _purge()
    assert await _record(conversation) is None


async def test_a_paused_one_holds_its_discussion_and_one_that_stopped_by_itself_gives_it_back(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any
) -> None:
    conversation, _, artifact = await _made_once(client)
    await _put(client, artifact)
    paused = await client.post(f"{ORG}/me/space/automations/recipe:{artifact}/pause")
    assert paused.status_code == 200 and paused.json()["state"] == "paused", paused.text
    await _due(conversation, days_ago=400)

    assert await _purge() == 0, "whoever paused it may resume it, however late"
    assert await _record(conversation) is not None

    await _set_schedule(artifact, stopped="an input is gone")
    assert await _purge() == 1
    assert await _record(conversation) is None


@pytest.mark.parametrize("where", ["My space", "the artifact's page"])
async def test_turning_it_on_again_moves_the_discussion_s_clock(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any, where: str
) -> None:
    """The clock passed during the pause: one that stops at its first window would lose its discussion at
    once, before its owner could settle why."""
    from tranibor_core.domain import aware

    conversation, _, artifact = await _made_once(client)
    await _put(client, artifact, enabled=False)
    await _due(conversation, days_ago=400)

    if where == "My space":
        resumed = await client.post(f"{ORG}/me/space/automations/recipe:{artifact}/resume")
        assert resumed.status_code == 200 and resumed.json()["state"] == "active", resumed.text
    else:
        await _put(client, artifact)
    await _set_schedule(artifact, enabled=False, stopped="agree to the reads on its page")

    assert await _purge() == 0
    assert aware((await _record(conversation)).retention_until) > datetime.now(UTC) + timedelta(days=1)


async def test_held_discussions_do_not_fill_the_batch_and_starve_the_others(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any
) -> None:
    held, _, artifact = await _made_once(client)
    await _put(client, artifact)
    other = await _conversation(client)
    await _due(held, days_ago=10)  # the older of the two: first in line
    await _due(other)

    assert await _purge(batch=1) == 1
    assert await _record(other) is None and await _record(held) is not None


@pytest.mark.parametrize("gesture", ["the discussion", "everything of the person"])
async def test_an_erasure_somebody_asks_for_takes_a_discussion_its_schedule_holds(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any, gesture: str
) -> None:
    from tranibor_api.db.models import AssistantInstallation, Organization
    from tranibor_api.db.session import session_scope

    conversation, _, artifact = await _made_once(client)
    await _put(client, artifact)
    record = await _record(conversation)
    async with session_scope(orgs="*") as session:
        installation = await session.get(AssistantInstallation, record.installation_id)
        organisation = await session.get(Organization, record.org_id)
        assert installation is not None and organisation is not None
        path = f"/api/v1/me/assistants/{organisation.slug}/{installation.slug}"

    erased = await client.delete(f"{ME}/{conversation}" if gesture == "the discussion" else path)

    assert erased.status_code in (200, 204), erased.text
    assert await _record(conversation) is None


async def test_a_scheduled_run_moves_the_discussion_s_clock_once_per_window(
    client: AsyncClient, org: str, plugins: Any, upstream: Upstream, checker: Any
) -> None:
    from tranibor_core.domain import aware

    conversation, _, artifact = await _made_once(client)
    await _put(client, artifact)
    await _due(conversation)
    window = _next_seven()

    assert list(await _pass(window)) == [artifact]
    moved = await _record(conversation)
    assert aware(moved.retention_until) == window + timedelta(days=moved.retention_days or 30)

    assert await _pass(window + timedelta(minutes=1)) == {}, "the window was taken"
    assert (await _record(conversation)).retention_until == moved.retention_until


# ───────────────────────── when an agreement ends ─────────────────────────


@pytest.fixture
def bound(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """Sets `TRANIBOR_OFFLINE_SESSION_MAX_DAYS` for the rest of the test."""
    from tranibor_api.config import reset_settings_cache

    def set_(days: int) -> None:
        monkeypatch.setenv("TRANIBOR_OFFLINE_SESSION_MAX_DAYS", str(days))
        reset_settings_cache()

    yield set_
    monkeypatch.delenv("TRANIBOR_OFFLINE_SESSION_MAX_DAYS", raising=False)
    reset_settings_cache()


def _days(shown: dict[str, Any]) -> float:
    ends = datetime.fromisoformat(shown["expires_at"])
    granted = datetime.fromisoformat(shown["delegation"]["granted_at"])
    ends, granted = (m if m.tzinfo else m.replace(tzinfo=UTC) for m in (ends, granted))
    return (ends - granted) / timedelta(days=1)


@pytest.mark.parametrize(
    ("maximum", "days", "by"),
    [(30, 30, "identity_provider"), (400, 90, "agreement"), (None, 90, "agreement")],
)
async def test_an_agreement_ends_at_the_sooner_of_its_bounds_and_says_which(
    client: AsyncClient, ready: str, bound: Any, maximum: int | None, days: int, by: str
) -> None:
    if maximum is not None:
        bound(maximum)
    artifact = await _made(client, ready, SCRIPT_A)

    agreed = await _agree(client, artifact)

    assert agreed.status_code == 201, agreed.text
    shown = agreed.json()
    assert (round(_days(shown)), shown["bounded_by"]) == (days, by), shown
    assert shown["delegation"]["expires_at"] == shown["expires_at"]
    (row,) = await _delegations()
    assert round((row.expires_at - row.granted_at) / timedelta(days=1)) == days, "kept as it ends"


async def test_an_agreement_granted_before_the_bound_ends_at_it_and_then_starts_nothing(
    client: AsyncClient, ready: str, bound: Any
) -> None:
    from tranibor_api.db.models import Delegation
    from tranibor_api.db.session import session_scope

    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    bound(30)

    shown = await _state(client, artifact)
    assert (round(_days(shown)), shown["bounded_by"], shown["state"]) == (30, "identity_provider", "active")
    (row,) = await _delegations()
    assert round((row.expires_at - row.granted_at) / timedelta(days=1)) == 90, "no row was rewritten"

    async with session_scope(orgs="*") as session:
        stored = (await session.execute(select(Delegation))).scalar_one()
        stored.granted_at = stored.granted_at - timedelta(days=40)
        stored.expires_at = stored.expires_at - timedelta(days=40)
    shown = await _state(client, artifact)
    assert shown["state"] == "expired" and "identity provider" in shown["reason"], shown
    assert await _scheduled(client, artifact) == {}
    assert (await _schedule(artifact)).enabled is False


async def test_the_owners_list_says_the_same_end_as_the_automations_page(
    client: AsyncClient, ready: str, bound: Any
) -> None:
    """`ArtifactHead.schedule` (S108-04) reads the provider's bound too, for an agreement given before it."""
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    set_ = await client.put(f"{API}/artifacts/{artifact}/schedule", json={"cron": DAILY})
    assert set_.status_code == 200, set_.text

    async def listed() -> dict[str, Any]:
        read = await client.get(f"{API}/me/artifacts", params={"scheduled": "true"})
        (one,) = read.json()["items"]
        return dict(one["schedule"])

    assert (await listed())["attention"] is None
    bound(5)
    shown = await listed()
    assert shown["agreement_ends_at"] == (await _state(client, artifact))["expires_at"]
    assert shown["attention"] == "agreement_ends", shown


async def test_the_bound_does_not_concern_a_delegation_without_an_offline_token(bound: Any) -> None:
    from tranibor_api.db.models import Delegation
    from tranibor_api.services.assistant_delegations import end_of

    bound(1)
    now = datetime.now(UTC)
    row = Delegation(granted_at=now, expires_at=now + timedelta(days=90), secret_ref=None)

    assert end_of(row) == (row.expires_at, "agreement")
    row.secret_ref = "user/u/delegation/d"
    assert end_of(row) == (now + timedelta(days=1), "identity_provider")


# ───────────────────────── the reminder ─────────────────────────


async def _remind(after_days: float = 0) -> int:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.assistant_delegations import remind_expiring

    async with session_scope(orgs="*") as session:
        return await remind_expiring(session, datetime.now(UTC) + timedelta(days=after_days))


async def _ending() -> list[Any]:
    return [n for n in await _notices() if n.kind == "automation_agreement_ending"]


@pytest.fixture
def mail() -> Iterator[FakeNotifier]:
    """The installation's `email` notifier."""
    from tranibor_api.services.task_delivery import set_notifier_factory

    notifier = FakeNotifier()
    set_notifier_factory(lambda row, channel: notifier if channel == "email" else None)
    yield notifier
    set_notifier_factory(None)


async def _agreed_and_scheduled(client: AsyncClient, conversation: str, days: int = 10) -> str:
    artifact = await _made(client, conversation, SCRIPT_A)
    assert (await _agree(client, artifact, expires_in_days=days)).status_code == 201
    await _put(client, artifact)
    return artifact


async def test_an_automation_s_owner_is_told_once_in_person_before_the_end_without_any_notifier(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _agreed_and_scheduled(client, ready)

    assert await _remind() == 0, "ten days are left: more than the seven of the default"
    assert await _ending() == []
    assert await _remind(4) == 1
    (notice,) = await _ending()
    assert notice.payload["url"].endswith(f"/artifacts/{artifact}"), notice.payload
    assert notice.payload["refs"]["artifact_id"] == artifact
    assert await _remind(5) == 0, "told once"
    assert len(await _ending()) == 1
    (row,) = await _delegations()
    assert row.reminded_at is not None


async def test_an_agreement_is_not_reminded_of_while_nothing_is_scheduled(
    client: AsyncClient, ready: str, mail: FakeNotifier
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact, expires_in_days=5)).status_code == 201

    assert await _remind() == 0
    await _put(client, artifact, enabled=False)
    assert await _remind() == 0
    assert await _ending() == [] and mail.sent == []
    (row,) = await _delegations()
    assert row.reminded_at is None, "still to be told of once it is scheduled"
    await _put(client, artifact)
    assert await _remind() == 1


async def test_without_a_channel_that_carries_the_notice_the_installation_s_e_mail_goes_too(
    client: AsyncClient, ready: str, mail: FakeNotifier
) -> None:
    await _agreed_and_scheduled(client, ready, days=5)

    assert await _remind() == 1
    assert len(await _ending()) == 1
    ((to, message),) = mail.sent
    assert to == EMAIL and "Renew it" in message.body
    assert await _remind() == 0 and len(mail.sent) == 1


async def test_a_notice_a_connector_carries_to_the_person_is_not_e_mailed_a_second_time(
    client: AsyncClient, ready: str, mail: FakeNotifier
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    smtp = {"host": "smtp.northwind.example", "port": 465, "from_address": "t@northwind.example"}
    made = await client.post(
        f"{ORG}/connectors",
        json={"name": "mail", "kind": "notify", "type": "email", "config": smtp, "allow_egress": True},
    )
    assert made.status_code == 201, made.text
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        organisation.settings = {**(organisation.settings or {}), "notice_connectors": ["mail"]}
    await _agreed_and_scheduled(client, ready, days=5)

    assert await _remind() == 1
    assert len(await _ending()) == 1 and mail.sent == []


# ───────────────────────── renewing ─────────────────────────


async def test_renewing_while_it_holds_replaces_the_agreement_and_leaves_the_schedule_as_it_was(
    client: AsyncClient, ready: str
) -> None:
    artifact = await _agreed_and_scheduled(client, ready, days=5)
    before = await _schedule(artifact)
    assert (await _state(client, artifact))["state"] == "active"

    renewed = await _agree(client, artifact)

    assert renewed.status_code == 201, renewed.text
    assert (round(_days(renewed.json())), renewed.json()["state"]) == (90, "active")
    old, new = await _delegations()
    assert old.revoked_at is not None and new.revoked_at is None
    after = await _schedule(artifact)
    assert (after.enabled, after.cron, after.version, after.stopped, after.updated_at) == (
        True,
        before.cron,
        before.version,
        None,
        before.updated_at,
    )
    assert await _sealed(f"user/{new.user_id}/delegation/{new.id}") is not None


async def test_renewing_through_the_provider_s_consent_leaves_the_schedule_as_it_was(
    client: AsyncClient, ready: str, keycloak: FakeIdentityProvider
) -> None:
    from urllib.parse import parse_qs, urlparse

    import httpx
    import respx
    from tranibor_adapters.fakes.identity_provider import ISSUER
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    from .kits.automation_delegations import KC_SUBJECT

    artifact = await _made(client, ready, SCRIPT_A)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == EMAIL))).scalar_one()
        user.oidc_sub, user.oidc_issuer = KC_SUBJECT, ISSUER

    async def consent() -> None:
        refused = await _agree(client, artifact)
        assert refused.json()["code"] == "offline_consent_required", refused.text
        start = await client.get(refused.json()["consent_url"])
        back = keycloak.respond(httpx.Request("GET", start.headers["location"]))
        answer = {k: v[0] for k, v in parse_qs(urlparse(back.headers["location"]).query).items()}
        with respx.mock(assert_all_called=False) as mock:
            mock.route(host="fake-idp.test").mock(side_effect=keycloak.respond)
            done = await client.get("/api/v1/auth/callback", params=answer)
        assert parse_qs(urlparse(done.headers["location"]).query)["delegation"] == ["agreed"], done.text

    await consent()
    await _put(client, artifact)
    before = await _schedule(artifact)

    await consent()

    old, new = await _delegations()
    assert old.revoked_at is not None and new.revoked_at is None
    after = await _schedule(artifact)
    assert (after.enabled, after.stopped, after.updated_at) == (True, None, before.updated_at)
    assert (await _state(client, artifact))["state"] == "active"


async def test_renewing_during_a_scheduled_run_does_not_stop_the_schedule(
    client: AsyncClient, ready: str, source: Any
) -> None:
    artifact = await _made(client, ready, SCRIPT_A)
    assert (await _agree(client, artifact)).status_code == 201
    assert list(await _scheduled(client, artifact)) == [artifact]
    run_id, auth = await _the_run((await _scheduled_item(artifact)).id)
    assert (await _agree(client, artifact)).status_code == 201, "renewed while the run is going"

    answer = await _read(client, run_id, auth)

    assert answer["status_code"] == 200, answer
    assert (await _schedule(artifact)).enabled is True
