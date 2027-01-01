"""Pause, resume and stop are honoured from a signed GitHub comment by a linked numeric id (S47-14).

Never from a login, a Jira display name, an unsigned delivery, an unlinked id or a link an administrator only
declared (ADR 0161, amendment of 2026-12-10). A decision is never taken from a comment (ADR 0102). GitHub
Enterprise Server and GitLab: `test_comment_commands_all_forges.py`."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.tracker import FakeTracker
from tranibor_core import utcnow

KEY = "northwind/billing-api#7"
REPO = {"full_name": "northwind/billing-api", "html_url": "https://github.com/northwind/billing-api"}
SECRET = "s3cr3t"


@pytest.fixture
def tracker(monkeypatch: pytest.MonkeyPatch) -> FakeTracker:
    from tranibor_api.services import tickets

    fake = FakeTracker("billing-api")
    seeded = fake.seed("Credit notes fail")
    fake.items[KEY] = fake.items.pop(seeded).model_copy(update={"key": KEY})
    real = tickets.project_tracker

    async def with_the_fake(session: Any, project: Any) -> Any:
        row, _ = await real(session, project)
        return row, (fake if row is not None and row.type not in {"internal", "fake"} else None)

    monkeypatch.setattr(tickets, "project_tracker", with_the_fake)
    return fake


@pytest.fixture
def signed(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "github_webhook_secret", SECRET)


async def _deliver(
    client: AsyncClient, event: str, delivery: str, payload: dict[str, Any], secret: str | None
) -> Any:
    body = json.dumps({"sender": {"login": "someone"}, **payload}).encode()
    headers = {"X-GitHub-Event": event, "X-GitHub-Delivery": delivery, "content-type": "application/json"}
    if secret:
        digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        headers["X-Hub-Signature-256"] = f"sha256={digest}"
    return await client.post("/api/v1/webhooks/github", content=body, headers=headers)


async def _routed_item(client: AsyncClient, project: dict[str, Any], secret: str | None = SECRET) -> None:
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker",
        json={"type": "github-issues", "config": {"repo": "northwind/billing-api"}},
    )
    assert put.status_code == 200, put.text
    issue = {"number": 7, "title": "Credit notes fail", "labels": [{"name": "agent-ready"}]}
    opened = await _deliver(
        client, "issues", "d0", {"action": "opened", "repository": REPO, "issue": issue}, secret
    )
    assert opened.status_code == 202, opened.text


async def _comment(
    client: AsyncClient, delivery: str, text: str, user: dict[str, Any], *, secret: str | None = SECRET
) -> Any:
    payload = {
        "action": "created",
        "repository": REPO,
        "issue": {"number": 7, "title": "Credit notes fail"},
        "comment": {"body": text, "user": user},
        "sender": user,
    }
    return await _deliver(client, "issue_comment", delivery, payload, secret)


async def _link(
    client: AsyncClient, email: str, role: str, external_id: str, login_name: str, *, verified: bool = True
) -> str:
    """A member and their github.com link: verified as a member's own sign-in leaves it (ADR 0161 §3, the
    flow itself is `test_linked_accounts.py`'s), or declared as an administrator's typing leaves it."""
    from tranibor_api.db.models import LinkedAccount, Organization
    from tranibor_api.db.session import session_scope

    added = await client.post("/api/v1/orgs/northwind/members", json={"email": email, "role": role})
    assert added.status_code == 201, added.text
    user_id = str(added.json()["user_id"])
    async with session_scope() as session:
        org_id = (await session.execute(select(Organization.id))).scalar_one()
        session.add(
            LinkedAccount(
                org_id=org_id,
                user_id=user_id,
                provider="github",
                base_url="https://github.com",
                external_id=external_id,
                login=login_name,
                verified=verified,
                verified_at=utcnow() if verified else None,
                connector="github-oauth" if verified else None,
                created_by=email if verified else "admin@northwind.dev",
            )
        )
    return user_id


def _controls() -> list[tuple[str, str, Any]]:
    from tranibor_api.temporal import get_temporal

    return [s for s in get_temporal().signals if s[1] == "control"]  # type: ignore[attr-defined]


def _decisions() -> list[Any]:
    from tranibor_api.temporal import get_temporal

    return [
        s
        for s in get_temporal().signals  # type: ignore[attr-defined]
        if s[1] == "inbound" and s[2].get("type") == "human.decision"
    ]


async def _audit(action: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action == action))).scalars().all()
    return list(rows)


def _replies(tracker: FakeTracker) -> list[str]:
    return [c.body for c in tracker.items[KEY].comments if "tranibor:command" in c.body]


async def _paused() -> bool:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return bool((await session.execute(select(WorkItem.paused))).scalar_one())


async def test_a_linked_developer_pauses_from_a_signed_comment(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker, signed: None
) -> None:
    await _routed_item(client, project)
    await _link(client, "dev@northwind.dev", "contributor", "1001", "devon")

    answered = await _comment(client, "c1", "/tranibor pause", {"login": "devon", "id": 1001})
    assert answered.status_code == 202, answered.text

    controls = _controls()
    assert len(controls) == 1
    assert controls[0][2]["action"] == "pause" and controls[0][2]["by"] == "dev@northwind.dev"
    assert await _paused() is True
    audited = await _audit("workitem.pause")
    assert len(audited) == 1 and audited[0].payload["channel"] == "tracker"
    assert any("Done" in reply and "dev@northwind.dev" in reply for reply in _replies(tracker))
    assert not _decisions()


async def test_a_renamed_github_login_does_not_inherit_the_link(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker, signed: None
) -> None:
    await _routed_item(client, project)
    await _link(client, "dev@northwind.dev", "contributor", "1001", "mallory")

    await _comment(client, "c2", "/tranibor pause", {"login": "mallory", "id": 2002})

    assert not _controls()
    assert await _paused() is False
    assert any("link your forge account" in reply for reply in _replies(tracker))


async def test_an_unsigned_delivery_honours_nothing(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker
) -> None:
    from tranibor_api.config import get_settings

    assert not get_settings().github_webhook_secret
    await _routed_item(client, project, secret=None)
    await _link(client, "dev@northwind.dev", "contributor", "1001", "devon")

    answered = await _comment(client, "c3", "/tranibor pause", {"login": "devon", "id": 1001}, secret=None)
    assert answered.status_code == 202, answered.text

    assert not _controls()
    assert await _paused() is False


async def test_a_jira_display_name_is_not_an_identity(
    client: AsyncClient,
    project: dict[str, Any],
    tracker: FakeTracker,
    signed: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "generic_webhook_secret", "generic")
    monkeypatch.setenv("CONNECTOR_JIRA_TEST_TOKEN", "t")
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker",
        json={
            "type": "jira",
            "config": {
                "base_url": "https://acme.atlassian.net",
                "email": "bot@acme.test",
                "project_key": "BILL",
            },
            "secret_refs": {"api_token": "env:CONNECTOR_JIRA_TEST_TOKEN"},
        },
    )
    assert put.status_code == 200, put.text
    await _link(client, "dev@northwind.dev", "contributor", "1001", "devon")
    tracker.items["BILL-7"] = tracker.items[KEY].model_copy(update={"key": "BILL-7"})
    issue = {
        "key": "BILL-7",
        "self": "https://acme.atlassian.net/rest/api/3/issue/1",
        "fields": {"summary": "Refunds", "labels": ["agent-ready"]},
    }
    headers = {"X-Tranibor-Secret": "generic"}
    born = await client.post(
        "/api/v1/webhooks/jira",
        json={
            "webhookEvent": "jira:issue_updated",
            "user": {"displayName": "devon"},
            "issue": issue,
            "changelog": {"items": [{"field": "labels", "fromString": "", "toString": "agent-ready"}]},
        },
        headers={**headers, "X-Atlassian-Webhook-Identifier": "j1"},
    )
    assert born.status_code == 202, born.text

    said = await client.post(
        "/api/v1/webhooks/jira",
        json={
            "webhookEvent": "comment_created",
            "issue": issue,
            "comment": {"body": "/tranibor pause", "author": {"displayName": "devon", "accountId": "1001"}},
        },
        headers={**headers, "X-Atlassian-Webhook-Identifier": "j2"},
    )
    assert said.status_code == 202, said.text

    assert not _controls()
    assert await _paused() is False


async def test_an_unlinked_id_or_a_viewer_changes_nothing(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker, signed: None
) -> None:
    await _routed_item(client, project)
    await _link(client, "viewer@northwind.dev", "viewer", "3003", "viola")

    await _comment(client, "c4", "/tranibor pause", {"login": "stranger", "id": 4004})
    assert not _controls()
    assert any("link your forge account" in reply for reply in _replies(tracker))

    await _comment(client, "c5", "/tranibor pause", {"login": "viola", "id": 3003})
    assert not _controls()
    assert await _paused() is False
    assert any("at least the developer role" in reply for reply in _replies(tracker))
    assert not await _audit("workitem.pause")


async def test_a_decision_is_never_taken_from_a_comment(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker, signed: None
) -> None:
    await _routed_item(client, project)
    await _link(client, "boss@northwind.dev", "org_admin", "5005", "boss")

    await _comment(client, "c6", "/tranibor approve", {"login": "boss", "id": 5005})

    assert not _decisions() and not _controls()
    assert any("/inbox" in reply for reply in _replies(tracker))


async def test_two_commands_in_one_delivery_keep_their_own_members(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker, signed: None
) -> None:
    from tranibor_api.db.models import AuditLog, User
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers import webhooks
    from tranibor_contracts import InboundEvent, InboundEventType

    await _routed_item(client, project)
    await _link(client, "alice@northwind.dev", "contributor", "1001", "alice")
    await _link(client, "bob@northwind.dev", "contributor", "1002", "bob")

    def command(delivery: str, verb: str, by_id: str) -> InboundEvent:
        return InboundEvent(
            type=InboundEventType.HUMAN_DECISION,
            source="github",
            delivery_id=delivery,
            project_slug="billing-api",
            work_item_key=KEY,
            payload={
                "verb": verb,
                "argument": "",
                "channel": "tracker",
                "by": "x",
                "by_id": by_id,
                "by_forge": {"provider": "github", "base_url": "https://github.com"},
            },
        )

    async with session_scope() as session:
        await webhooks.dispatch(
            session, [command("e1", "pause", "1001"), command("e2", "resume", "1002")], signed_by="github"
        )
        await session.flush()
        rows = (
            (
                await session.execute(
                    select(AuditLog)
                    .where(
                        AuditLog.action.like("workitem.%"),
                        # The platform's own naming of a responsible person (ADR 0403) is no command.
                        AuditLog.action.not_like("workitem.responsible.%"),
                    )
                    .order_by(AuditLog.ts)
                )
            )
            .scalars()
            .all()
        )
        emails = {u.id: u.email for u in (await session.execute(select(User))).scalars().all()}
    assert [(r.action, emails[r.actor_id]) for r in rows] == [
        ("workitem.pause", "alice@northwind.dev"),
        ("workitem.resume", "bob@northwind.dev"),
    ]
    assert [c[2]["by"] for c in _controls()] == ["alice@northwind.dev", "bob@northwind.dev"]


async def test_a_principal_for_a_webhook_leaves_the_session_unnarrowed(
    client: AsyncClient, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api import deps
    from tranibor_api.db.models import User
    from tranibor_api.db.session import session_scope

    await _link(client, "alice@northwind.dev", "contributor", "1001", "alice")
    scopes: list[Any] = []
    named: list[str] = []

    async def limit(session: Any, orgs: Any) -> None:
        scopes.append(orgs)

    async def name(session: Any, user_id: str) -> None:
        named.append(user_id)

    monkeypatch.setattr(deps, "limit_to_organisations", limit)
    monkeypatch.setattr(deps, "name_the_user", name)
    async with session_scope() as session:
        user = (await session.execute(select(User).where(User.email == "alice@northwind.dev"))).scalar_one()
        await deps.principal_for_user(session, user, narrow=False)
        assert scopes == [deps.ALL_ORGS] and not named, "no narrowing and no attribution to this member"
        await deps.principal_for_user(session, user)
        assert scopes[-1] == ["northwind"] and named == [user.id]


async def test_a_declared_github_com_link_no_longer_runs_a_command(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker, signed: None
) -> None:
    """Owner decision, 2026-12-10 (ADR 0161, amendment): a link an administrator declared, or one the S66-41
    migration copied from `tracker_identities` (`github` at `https://github.com`, NOT verified), never runs
    a command. The refusal is said on the ticket, naming the way out, and audited."""
    await _routed_item(client, project)
    member = await _link(client, "dev@northwind.dev", "contributor", "1001", "devon", verified=False)

    answered = await _comment(client, "c7", "/tranibor pause", {"login": "devon", "id": 1001})
    assert answered.status_code == 202, answered.text

    assert not _controls()
    assert await _paused() is False
    assert not await _audit("workitem.pause")
    [refusal] = [r for r in _replies(tracker) if "not applied" in r]
    assert "declared by an administrator and is not verified" in refusal and "My account" in refusal
    assert "dev@northwind.dev" not in refusal, "the ticket never names the member"
    [audited] = await _audit("tracker.command.refused")
    assert audited.payload["reason"] == "link_not_verified"
    assert audited.payload["linked_user_id"] == member
    assert (audited.payload["provider"], audited.payload["base_url"], audited.payload["external_id"]) == (
        "github",
        "https://github.com",
        "1001",
    )
    assert not await _audit("tracker.command.redirected")


async def test_a_link_on_another_forge_instance_is_not_a_github_com_identity(
    client: AsyncClient, project: dict[str, Any], tracker: FakeTracker, signed: None
) -> None:
    """The same numeric id on a GitLab or a GitHub Enterprise instance is another person's account."""
    await _routed_item(client, project)
    added = await client.post(
        "/api/v1/orgs/northwind/members", json={"email": "dev@northwind.dev", "role": "contributor"}
    )
    for provider, base_url in (("gitlab", None), ("github", "https://ghe.corp.example")):
        declared = await client.post(
            f"/api/v1/orgs/northwind/members/{added.json()['user_id']}/linked-accounts",
            json={"provider": provider, "base_url": base_url, "external_id": "1001", "login": "devon"},
        )
        assert declared.status_code == 201, declared.text

    await _comment(client, "c8", "/tranibor pause", {"login": "devon", "id": 1001})

    assert not _controls()
    assert await _paused() is False
