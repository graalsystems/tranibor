"""`/tranibor pause|resume|stop` on every forge whose comments reach the platform, for a VERIFIED link only.

Owner decision, 2026-12-10 (ADR 0161, amendment): a linked account on GitHub Enterprise Server or GitLab
counts as a github.com one does, and only when the member proved it by their own sign-in at the forge. The
comment's author is matched by the instance the comment was written on AND their numeric id there, never by
login: the same id on another instance of the same forge is another person. A link an administrator only
declared (by login or by numeric id, #2868) is refused, said on the ticket and audited
`tracker.command.refused`. A GitLab note runs a command only in a delivery carrying GitLab's own token
(`TRANIBOR_GITLAB_WEBHOOK_SECRET`), never under the shared secret every unsigned sender holds.

github.com: `test_tracker_controls.py`. Forgejo comments do not reach the platform (a tracker plugin's
`tracker_parse_event` hands over a kind and a key, never a comment), so there is nothing to test there.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Iterator
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.forge_accounts import FakeForge
from tranibor_adapters.fakes.tracker import FakeTracker

from .test_tracker_assignee_responsible import ORG, _instance, _member, _prove
from .test_tracker_controls import _audit, _controls, _paused

KEY = "northwind/billing-api#7"
GITHUB_SECRET = "s3cr3t"
SHARED = "shared-secret"
GITLAB_TOKEN = "gitlab-own-token"
GHES = "https://ghes.northwind.example"
OTHER_GHES = "https://ghes.globex.example"
GITLAB = "https://tools.northwind.example/gitlab"
OTHER_GITLAB = "https://gitlab.globex.example"


@pytest.fixture
def forge() -> Iterator[FakeForge]:
    from tranibor_api.services.linked_accounts import set_forge_transport

    fake = FakeForge()
    set_forge_transport(fake.transport())
    yield fake
    set_forge_transport(None)


@pytest.fixture
def secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "github_webhook_secret", GITHUB_SECRET)
    monkeypatch.setattr(get_settings(), "generic_webhook_secret", SHARED)
    monkeypatch.setattr(get_settings(), "gitlab_webhook_secret", GITLAB_TOKEN)


@pytest.fixture
def tracker(monkeypatch: pytest.MonkeyPatch) -> FakeTracker:
    """Whatever the project's tracker, the replies land on this fake's issue."""
    from tranibor_api.services import tickets

    fake = FakeTracker("billing-api")
    seeded = fake.seed("Credit notes fail")
    fake.items[KEY] = fake.items.pop(seeded).model_copy(update={"key": KEY})

    async def the_fake(session: Any, project: Any) -> Any:
        return None, fake

    monkeypatch.setattr(tickets, "project_tracker", the_fake)
    return fake


def _replies(tracker: FakeTracker) -> list[str]:
    return [c.body for c in tracker.items[KEY].comments if "tranibor:command" in c.body]


# ── GitHub Enterprise Server: the GitHub endpoint, the App's HMAC ──


async def _github(client: AsyncClient, event: str, delivery: str, payload: dict[str, Any]) -> None:
    body = json.dumps({"sender": {"login": "someone"}, **payload}).encode()
    digest = hmac.new(GITHUB_SECRET.encode(), body, hashlib.sha256).hexdigest()
    sent = await client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": event,
            "X-GitHub-Delivery": delivery,
            "X-Hub-Signature-256": f"sha256={digest}",
            "content-type": "application/json",
        },
    )
    assert sent.status_code == 202, sent.text


def _repository(instance: str) -> dict[str, Any]:
    return {"full_name": "northwind/billing-api", "html_url": f"{instance}/northwind/billing-api"}


async def _ghes_item(client: AsyncClient, project: dict[str, Any]) -> None:
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker",
        json={"type": "github-issues", "config": {"repo": "northwind/billing-api"}},
    )
    assert put.status_code == 200, put.text
    issue = {"number": 7, "title": "Credit notes fail", "labels": [{"name": "agent-ready"}]}
    await _github(
        client, "issues", "o-1", {"action": "opened", "repository": _repository(GHES), "issue": issue}
    )


async def _ghes_comment(client: AsyncClient, delivery: str, user_id: int, instance: str = GHES) -> None:
    user = {"login": "devon", "id": user_id}
    await _github(
        client,
        "issue_comment",
        delivery,
        {
            "action": "created",
            "repository": _repository(instance),
            "issue": {"number": 7, "title": "Credit notes fail"},
            "comment": {"body": "/tranibor pause", "user": user},
            "sender": user,
        },
    )


async def test_a_verified_ghes_link_pauses_from_a_signed_comment(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    forge: FakeForge,
    tracker: FakeTracker,
    secrets: None,
) -> None:
    await _instance(client, forge, "ghes", "github", base_url=GHES)
    await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 77, instance="ghes", provider="github")
    await _ghes_item(client, project)

    await _ghes_comment(client, "c-1", 77)

    assert [c[2]["by"] for c in _controls()] == ["dev@northwind.dev"]
    assert await _paused() is True
    [audited] = await _audit("workitem.pause")
    assert audited.payload["channel"] == "tracker"
    assert any("Done: pause by dev@northwind.dev" in reply for reply in _replies(tracker))


async def test_a_declared_ghes_link_is_refused_and_audited(
    client: AsyncClient, admin: str, project: dict[str, Any], tracker: FakeTracker, secrets: None
) -> None:
    """Declared by numeric id (#2868): the forge is not asked, and the link never runs a command."""
    member = await _member(client, "dev@northwind.dev")
    declared = await client.post(
        f"{ORG}/members/{member}/linked-accounts",
        json={"provider": "github", "base_url": GHES, "external_id": "77", "login": "devon"},
    )
    assert declared.status_code == 201, declared.text
    await _ghes_item(client, project)

    await _ghes_comment(client, "c-2", 77)

    assert not _controls()
    assert await _paused() is False
    assert any("declared by an administrator and is not verified" in r for r in _replies(tracker))
    [audited] = await _audit("tracker.command.refused")
    assert audited.payload["reason"] == "link_not_verified"
    assert (audited.payload["base_url"], audited.payload["external_id"]) == (GHES, "77")


async def test_a_verified_link_on_another_ghes_or_on_github_com_names_nobody(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    forge: FakeForge,
    tracker: FakeTracker,
    secrets: None,
) -> None:
    """The member proved id 77 on globex's GitHub Enterprise and id 88 on github.com: a comment by 77 on
    northwind's instance, or by 88 there, is somebody else's."""
    await _instance(client, forge, "globex-ghes", "github", base_url=OTHER_GHES)
    await _instance(client, forge, "github", "github")
    await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 77, instance="globex-ghes", provider="github")
    await _prove(client, forge, "dev@northwind.dev", "devon-com", 88, instance="github", provider="github")
    await _ghes_item(client, project)

    await _ghes_comment(client, "c-3", 77)
    await _ghes_comment(client, "c-4", 88)

    assert not _controls()
    assert await _paused() is False
    assert not await _audit("tracker.command.refused")
    redirected = await _audit("tracker.command.redirected")
    assert [(r.payload["reason"], r.payload["base_url"]) for r in redirected] == [
        ("not_linked", GHES),
        ("not_linked", GHES),
    ]


# ── GitLab: the GitLab endpoint, GitLab's own token ──


async def _gitlab(client: AsyncClient, kind: str, delivery: str, payload: dict[str, Any], token: str) -> None:
    sent = await client.post(
        "/api/v1/webhooks/gitlab",
        json=payload,
        headers={"X-Gitlab-Token": token, "X-Gitlab-Event": kind, "X-Gitlab-Event-UUID": delivery},
    )
    assert sent.status_code == 202, sent.text


def _project(instance: str) -> dict[str, Any]:
    return {"path_with_namespace": "northwind/billing-api", "web_url": f"{instance}/northwind/billing-api"}


async def _gitlab_item(client: AsyncClient) -> None:
    payload = {
        "object_kind": "issue",
        "user": {"username": "reporter", "id": 1},
        "project": _project(GITLAB),
        "object_attributes": {"iid": 7, "title": "Credit notes fail", "action": "open", "state": "opened"},
        "labels": [{"title": "agent-ready"}],
    }
    await _gitlab(client, "Issue Hook", "g-0", payload, SHARED)


async def _note(
    client: AsyncClient, delivery: str, user_id: int, *, token: str = GITLAB_TOKEN, instance: str = GITLAB
) -> None:
    payload = {
        "object_kind": "note",
        "user": {"username": "devon", "id": user_id},
        "project": _project(instance),
        "issue": {"iid": 7, "title": "Credit notes fail"},
        "object_attributes": {"note": "/tranibor pause", "noteable_type": "Issue"},
    }
    await _gitlab(client, "Note Hook", delivery, payload, token)


async def test_a_verified_gitlab_link_pauses_from_a_note_under_gitlab_s_own_token(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    forge: FakeForge,
    tracker: FakeTracker,
    secrets: None,
) -> None:
    await _instance(client, forge, "gitlab-corp", "gitlab", base_url=GITLAB)
    await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 42, instance="gitlab-corp", provider="gitlab")
    await _gitlab_item(client)

    await _note(client, "g-1", 42)

    assert [c[2]["by"] for c in _controls()] == ["dev@northwind.dev"]
    assert await _paused() is True
    assert any("Done: pause by dev@northwind.dev" in reply for reply in _replies(tracker))


async def test_a_gitlab_note_under_the_shared_secret_runs_no_command(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    forge: FakeForge,
    tracker: FakeTracker,
    secrets: None,
) -> None:
    """The shared secret is every unsigned sender's (Alertmanager, Jira, Azure, ServiceNow): whoever holds
    it could write any GitLab user id, so it delivers the note and never its command."""
    await _instance(client, forge, "gitlab-corp", "gitlab", base_url=GITLAB)
    await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 42, instance="gitlab-corp", provider="gitlab")
    await _gitlab_item(client)

    await _note(client, "g-2", 42, token=SHARED)

    assert not _controls()
    assert await _paused() is False
    [redirected] = await _audit("tracker.command.redirected")
    assert redirected.payload["reason"] == "not_signed" and redirected.payload["source"] == "gitlab"


async def test_a_declared_gitlab_link_is_refused_and_audited(
    client: AsyncClient, admin: str, project: dict[str, Any], tracker: FakeTracker, secrets: None
) -> None:
    member = await _member(client, "dev@northwind.dev")
    declared = await client.post(
        f"{ORG}/members/{member}/linked-accounts",
        json={"provider": "gitlab", "base_url": GITLAB, "external_id": "42", "login": "devon"},
    )
    assert declared.status_code == 201, declared.text
    await _gitlab_item(client)

    await _note(client, "g-3", 42)

    assert not _controls()
    assert await _paused() is False
    [refusal] = [r for r in _replies(tracker) if "not applied" in r]
    assert "GitLab account" in refusal and "declared by an administrator" in refusal
    [audited] = await _audit("tracker.command.refused")
    assert audited.payload["linked_user_id"] == member
    assert (audited.payload["provider"], audited.payload["base_url"]) == ("gitlab", GITLAB)


async def test_a_verified_link_on_another_gitlab_instance_names_nobody(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    forge: FakeForge,
    tracker: FakeTracker,
    secrets: None,
) -> None:
    """Id 42 proved on globex's GitLab is not id 42 on northwind's, nor on gitlab.com."""
    await _instance(client, forge, "globex-gitlab", "gitlab", base_url=OTHER_GITLAB)
    await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 42, instance="globex-gitlab", provider="gitlab")
    await _gitlab_item(client)

    await _note(client, "g-4", 42)
    await _note(client, "g-5", 42, instance="https://gitlab.com")

    assert not _controls()
    assert await _paused() is False
    assert not await _audit("tracker.command.refused")


async def test_a_command_is_honoured_only_for_the_forge_that_signed_the_delivery(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    forge: FakeForge,
    tracker: FakeTracker,
    secrets: None,
) -> None:
    """A GitLab event handed to `dispatch` under GitHub's signature runs nothing: each forge's secret vouches
    for its own deliveries only."""
    from tranibor_api.db.session import session_scope
    from tranibor_api.routers import webhooks
    from tranibor_contracts import InboundEvent, InboundEventType

    await _instance(client, forge, "gitlab-corp", "gitlab", base_url=GITLAB)
    await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 42, instance="gitlab-corp", provider="gitlab")
    await _gitlab_item(client)
    event = InboundEvent(
        type=InboundEventType.HUMAN_DECISION,
        source="gitlab",
        delivery_id="x-1",
        project_slug="billing-api",
        work_item_key=KEY,
        payload={
            "verb": "pause",
            "channel": "tracker",
            "by": "devon",
            "by_id": "42",
            "by_forge": {"provider": "gitlab", "base_url": GITLAB},
        },
    )

    async with session_scope() as session:
        await webhooks.dispatch(session, [event], signed_by="github")

    assert not _controls()
    [redirected] = await _audit("tracker.command.redirected")
    assert redirected.payload["reason"] == "not_signed"
