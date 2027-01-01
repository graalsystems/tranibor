"""A forge assignee with a proven link is offered the work item (S89-78, ADR 0247 §8, ADR 0161).

The tracker's assignee is a proposal, never an acceptance: when an assignee's stable id on the forge (GitHub's
or GitLab's numeric user id, a Forgejo tracker plugin's) is named by a VERIFIED linked account of a member, of
the same provider and instance, that member is OFFERED the work item (source `tracker`), the first such
assignee in the tracker's order who may hold it. A login is never compared, and a link an administrator
declared offers nothing until its member proves it. A later change of assignee is followed while the item is
held by an offer the tracker made, or by nobody; once someone has accepted it, or an offer came from
elsewhere, the change is journaled in the project's received events (`responsible_not_applied`) and not
applied. Jira and Azure Boards are not mapped: they have no linked provider.

No gesture accepts yet (S89-76): an acceptance is written on the columns as that gesture will write it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_adapters.fakes.forge_accounts import FakeForge
from tranibor_adapters.fakes.kubernetes import FakeKubernetesApi
from tranibor_contracts import EventType

from .conftest import login
from .kits.spaces import make_space
from .test_plugin_tracker import HOOK, _ready, kube  # noqa: F401 - `kube` is a fixture used by name
from .test_plugin_tracker import SECRET as DESK_SECRET

ORG = "/api/v1/orgs/northwind"
ADMIN = "admin@northwind.dev"
KEY = "northwind/billing-api#7"
REPO = {"full_name": "northwind/billing-api", "html_url": "https://github.com/northwind/billing-api"}
SECRET = "s3cr3t"


@pytest.fixture
def forge() -> Iterator[FakeForge]:
    from tranibor_api.services.linked_accounts import set_forge_transport

    fake = FakeForge()
    set_forge_transport(fake.transport())
    yield fake
    set_forge_transport(None)


@pytest.fixture
def signed(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_api.config import get_settings

    monkeypatch.setattr(get_settings(), "github_webhook_secret", SECRET)
    monkeypatch.setattr(get_settings(), "generic_webhook_secret", SECRET)


async def _member(client: AsyncClient, email: str, role: str = "contributor") -> str:
    added = await client.post(f"{ORG}/members", json={"email": email, "role": role})
    assert added.status_code == 201, added.text
    return str(added.json()["user_id"])


async def _instance(client: AsyncClient, forge: FakeForge, name: str, provider: str, **config: Any) -> None:
    """The administrator's gesture: the forge's OAuth application, as an organisation connector."""
    created = await client.post(
        f"{ORG}/connectors",
        json={
            "name": name,
            "kind": "forge_account",
            "type": f"{provider}-oauth",
            "config": {"client_id": forge.client_id, **config},
            "secret_values": {"client_secret": forge.client_secret},
            "allow_egress": True,
        },
    )
    assert created.status_code == 201, created.text


async def _prove(
    client: AsyncClient,
    forge: FakeForge,
    email: str,
    forge_login: str,
    forge_id: int,
    *,
    instance: str = "github",
    provider: str = "github",
) -> None:
    """The member signs in at the forge (ADR 0161 §3): their link is VERIFIED. The administrator signs in
    again."""
    forge.user(forge_login, forge_id)
    await login(client, email)
    started = await client.post(
        f"/api/v1/me/linked-accounts/{provider}/start", params={"org": "northwind", "instance": instance}
    )
    assert started.status_code == 200, started.text
    redirect = urlparse(forge.authorize(str(started.json()["authorization_url"]), forge_login))
    done = await client.get(f"{redirect.path}?{redirect.query}")
    assert done.status_code == 303 and "linked=" in done.headers["location"], done.headers["location"]
    await login(client, ADMIN)


async def _github(client: AsyncClient, project: dict[str, Any]) -> None:
    put = await client.put(
        f"/api/v1/projects/{project['id']}/connectors/tracker",
        json={"type": "github-issues", "config": {"repo": "northwind/billing-api"}},
    )
    assert put.status_code == 200, put.text


async def _deliver(
    client: AsyncClient, action: str, delivery: str, assignees: list[dict[str, Any]], *, number: int = 7
) -> None:
    """A signed GitHub `issues` delivery for issue #7 (or `number`), labelled `agent-ready`, with its
    current assignees."""
    issue = {
        "number": number,
        "title": "Credit notes fail",
        "html_url": f"https://github.com/northwind/billing-api/issues/{number}",
        "labels": [{"name": "agent-ready"}],
        "assignees": assignees,
        "user": {"login": "reporter", "id": 1},
    }
    body = json.dumps(
        {"action": action, "repository": REPO, "issue": issue, "sender": {"login": "someone"}}
    ).encode()
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    sent = await client.post(
        "/api/v1/webhooks/github",
        content=body,
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": delivery,
            "X-Hub-Signature-256": f"sha256={digest}",
            "content-type": "application/json",
        },
    )
    assert sent.status_code == 202, sent.text


async def _item(client: AsyncClient, project: dict[str, Any], key: str = KEY) -> dict[str, Any]:
    listed = await client.get(f"/api/v1/projects/{project['id']}/work-items")
    assert listed.status_code == 200, listed.text
    [found] = [i for i in listed.json()["items"] if i["tracker_key"] == key]
    detail = await client.get(f"/api/v1/work-items/{found['id']}")
    assert detail.status_code == 200, detail.text
    return dict(detail.json())


def _holder(item: dict[str, Any]) -> tuple[str, str, str] | None:
    held = item["responsible"]
    return None if held is None else (held["user_id"], held["state"], held["source"])


async def _history(item_id: str) -> list[tuple[Any, ...]]:
    from tranibor_api.db.models import WorkItemResponsibility
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(
                select(WorkItemResponsibility)
                .where(WorkItemResponsibility.work_item_id == item_id)
                .order_by(WorkItemResponsibility.at, WorkItemResponsibility.id)
            )
        ).scalars()
        return [
            (r.from_user_id, r.to_user_id, r.state, r.gesture, r.source, r.via, r.by_user_id) for r in rows
        ]


async def _audit(prefix: str) -> list[Any]:
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (await session.execute(select(AuditLog).where(AuditLog.action.startswith(prefix)))).scalars()
        return list(rows)


async def _events(item_id: str) -> list[dict[str, Any]]:
    from tranibor_api.db.models import Event
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        rows = (
            await session.execute(
                select(Event).where(
                    Event.work_item_id == item_id, Event.type == EventType.WORKITEM_RESPONSIBLE_CHANGED
                )
            )
        ).scalars()
        return [dict(r.payload) for r in rows]


async def _accept(item_id: str) -> None:
    """What the person's acceptance of S89-76 writes: the offered person, `accepted`, from their session."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None and row.responsible_state == "offered"
        row.responsible_state = "accepted"


async def _outcomes(client: AsyncClient, project: dict[str, Any]) -> list[str]:
    received = await client.get(f"/api/v1/projects/{project['id']}/received-events", params={"limit": 50})
    assert received.status_code == 200, received.text
    return [e["outcome"] for e in reversed(received.json()["items"])]


async def test_a_github_assignee_with_a_proven_link_is_offered_the_item(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    await _github(client, project)
    await _instance(client, forge, "github", "github")
    dev = await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 583231)

    # The first assignee wears the member's login under another id: a login is never compared. The second
    # is the member's numeric id, whatever login the tracker shows for it.
    await _deliver(
        client, "opened", "d-1", [{"login": "devon", "id": 999}, {"login": "devon-renamed", "id": 583231}]
    )

    item = await _item(client, project)
    assert _holder(item) == (dev, "offered", "tracker"), "the proven assignee is offered, never accepted"
    assert item["responsible"]["email"] == "dev@northwind.dev"
    assert item["initiated_by"] == "tracker:github", "the initiator stays the door's"
    assert await _history(item["id"]) == [(None, dev, "offered", "birth", "tracker", "system", None)]
    [audited] = await _audit("workitem.responsible.")
    assert audited.action == "workitem.responsible.birth" and audited.actor_kind == "system"
    assert audited.target_id == item["id"]
    assert audited.payload["after"] == {"user_id": dev, "state": "offered", "source": "tracker"}
    assert audited.payload["before"] is None and audited.payload["via"] == "system"
    [event] = await _events(item["id"])
    assert (event["to_user_id"], event["state"], event["gesture"]) == (dev, "offered", "birth")
    assert "reason" not in event, "the event never carries the reason (ADR 0247 §5)"


async def test_a_declared_link_offers_nothing(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """A link an administrator declared is not proven (ADR 0161 §5): it offers nothing until its member
    signs in at the forge. Nor does a proven account of another instance with the same numeric id."""
    from tranibor_api.db.models import LinkedAccount
    from tranibor_api.db.session import session_scope

    await _github(client, project)
    dev = await _member(client, "dev@northwind.dev")
    ops = await _member(client, "ops@northwind.dev")
    declared = await client.post(
        f"{ORG}/members/{dev}/linked-accounts",
        json={"provider": "github", "external_id": "583231", "login": "devon"},
    )
    assert declared.status_code == 201 and declared.json()["verified"] is False, declared.text
    async with session_scope() as session:
        org_id = (await session.execute(select(LinkedAccount.org_id))).scalar_one()
        session.add(
            LinkedAccount(
                org_id=org_id,
                user_id=ops,
                provider="github",
                base_url="https://ghes.northwind.example",
                external_id="4242",
                login="ops",
                verified=True,
                connector="ghes",
            )
        )

    await _deliver(client, "opened", "d-1", [{"login": "devon", "id": 583231}, {"login": "ops", "id": 4242}])

    item = await _item(client, project)
    assert item["responsible"]["source"] == "default", (
        "a declared link, or another instance's account, offers nothing: the project's rule names someone"
    )
    assert [row[4] for row in await _history(item["id"])] == ["default"]


async def test_a_tracker_change_after_an_acceptance_is_journaled_not_applied(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    await _github(client, project)
    await _instance(client, forge, "github", "github")
    dev = await _member(client, "dev@northwind.dev")
    ops = await _member(client, "ops@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 583231)
    await _prove(client, forge, "ops@northwind.dev", "opsy", 777)
    await _deliver(client, "opened", "d-1", [{"login": "devon", "id": 583231}])
    item_id = (await _item(client, project))["id"]

    # Held by the tracker's own offer: a change of assignee is followed.
    await _deliver(client, "assigned", "d-2", [{"login": "opsy", "id": 777}])
    assert _holder(await _item(client, project)) == (ops, "offered", "tracker")

    await _accept(item_id)
    await _deliver(client, "assigned", "d-3", [{"login": "devon", "id": 583231}])
    await _deliver(client, "unassigned", "d-4", [])

    item = await _item(client, project)
    assert _holder(item) == (ops, "accepted", "tracker"), "the tracker never undoes an acceptance"
    assert await _history(item_id) == [
        (None, dev, "offered", "birth", "tracker", "system", None),
        (dev, ops, "offered", "assign", "tracker", "system", None),
    ], "a change not applied writes no history: nobody's holding changed"
    outcomes = await _outcomes(client, project)
    assert outcomes.count("responsible_not_applied") == 2, outcomes
    assert [a.action for a in await _audit("workitem.responsible.")] == [
        "workitem.responsible.birth",
        "workitem.responsible.assign",
    ]


async def test_an_offer_from_elsewhere_is_not_moved_and_an_unassignment_withdraws_the_tracker_s_offer(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _github(client, project)
    await _instance(client, forge, "github", "github")
    dev = await _member(client, "dev@northwind.dev")
    ops = await _member(client, "ops@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 583231)
    await _prove(client, forge, "ops@northwind.dev", "opsy", 777)
    await _deliver(client, "opened", "d-1", [{"login": "devon", "id": 583231}])
    item_id = (await _item(client, project))["id"]

    await _deliver(client, "unassigned", "d-2", [])
    lead = (await _item(client, project))["responsible"]
    assert (lead["email"], lead["source"]) == (ADMIN, "default"), "the tracker withdraws its own offer"
    assert (await _history(item_id))[-2:] == [
        (dev, None, None, "release", None, "system", None),
        (None, lead["user_id"], "offered", "default", "default", "system", None),
    ]

    # An administrator's assignment (S89-76) is an offer from elsewhere: the tracker does not move it.
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.responsible_user_id, row.responsible_state, row.responsible_source = dev, "offered", "assign"
        row.responsible_since = row.created_at
    await _deliver(client, "assigned", "d-3", [{"login": "opsy", "id": 777}])
    assert _holder(await _item(client, project)) == (dev, "offered", "assign")
    assert (await _outcomes(client, project)).count("responsible_not_applied") == 1
    assert ops not in {row[1] for row in await _history(item_id)}


async def test_an_assignee_who_may_not_hold_the_item_is_passed_over(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """ADR 0247 §3: a viewer holds no `item:control`, so the next proven assignee is offered."""
    await _github(client, project)
    await _instance(client, forge, "github", "github")
    await _member(client, "viewer@northwind.dev", role="viewer")
    dev = await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "viewer@northwind.dev", "vic", 11)
    await _prove(client, forge, "dev@northwind.dev", "devon", 583231)

    await _deliver(client, "opened", "d-1", [{"login": "vic", "id": 11}, {"login": "devon", "id": 583231}])

    assert _holder(await _item(client, project)) == (dev, "offered", "tracker")


async def test_a_gitlab_assignee_with_a_proven_link_is_offered_the_item(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """The instance is the project's, under its relative URL root: the same id on gitlab.com is not it."""
    await _instance(client, forge, "gitlab-corp", "gitlab", base_url="https://tools.northwind.example/gitlab")
    dev = await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 42, instance="gitlab-corp", provider="gitlab")
    payload = {
        "object_kind": "issue",
        "user": {"username": "reporter"},
        "project": {
            "path_with_namespace": "northwind/billing-api",
            "web_url": "https://tools.northwind.example/gitlab/northwind/billing-api",
        },
        "object_attributes": {"iid": 7, "title": "Credit notes fail", "action": "open", "state": "opened"},
        "labels": [{"title": "agent-ready"}],
        "assignees": [{"id": 42, "username": "devon"}],
    }
    sent = await client.post(
        "/api/v1/webhooks/gitlab",
        json=payload,
        headers={"X-Gitlab-Token": SECRET, "X-Gitlab-Event": "Issue Hook", "X-Gitlab-Event-UUID": "g-1"},
    )
    assert sent.status_code == 202, sent.text

    assert _holder(await _item(client, project)) == (dev, "offered", "tracker")


async def test_a_forgejo_assignee_from_a_tracker_plugin_is_offered_the_item(
    client: AsyncClient,
    admin: str,
    forge: FakeForge,
    kube: FakeKubernetesApi,  # noqa: F811 - the plugin tracker's fixture
) -> None:
    """A tracker plugin's item names its forge and its assignees' ids (`assignee_forge`, `assignee_ids`):
    the item is re-read from the server, and its Forgejo assignee with a proven link is offered it."""
    await _instance(client, forge, "forge", "forgejo", base_url="https://forge.northwind.example")
    dev = await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 5, instance="forge", provider="forgejo")
    server = await _ready(client, kube)
    server.add("INC0000001", "VPN drops")
    answer = server._call("tracker_fetch_item", {"key": "INC0000001"})["structuredContent"]
    answer |= {
        "labels": ["agent-ready"],
        "assignees": ["devon"],
        "assignee_ids": ["5"],
        "assignee_forge": {"provider": "forgejo", "base_url": "https://forge.northwind.example/"},
    }
    server.answers["tracker_fetch_item"] = {"structuredContent": answer}

    delivery = server.delivery("INC0000001", "insert")
    sent = await client.post(HOOK, content=delivery, headers={"X-Tranibor-Secret": DESK_SECRET})
    assert sent.status_code == 202, sent.text

    projects = (await client.get(f"{ORG}/projects")).json()["items"]
    [desked] = [p for p in projects if p["slug"] == "desked"]
    item = await _item(client, desked, "INC0000001")
    assert _holder(item) == (dev, "offered", "tracker")


async def _two_proven(client: AsyncClient, forge: FakeForge) -> tuple[str, str]:
    """Two contributors with proven links: `dev` is GitHub user 20, `ops` is GitHub user 100."""
    await _instance(client, forge, "github", "github")
    dev = await _member(client, "dev@northwind.dev")
    ops = await _member(client, "ops@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 20)
    await _prove(client, forge, "ops@northwind.dev", "opsy", 100)
    return dev, ops


async def test_the_first_assignee_in_the_trackers_order_holds_it(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """The order is the tracker's, not the ids': 100 before 20 and 20 before 100 (as text, "100" sorts
    first) each offer the first one named, so neither an ascending nor a descending sort passes."""
    await _github(client, project)
    dev, ops = await _two_proven(client, forge)

    await _deliver(client, "opened", "d-1", [{"login": "opsy", "id": 100}, {"login": "devon", "id": 20}])
    await _deliver(
        client,
        "opened",
        "d-2",
        [{"login": "devon", "id": 20}, {"login": "opsy", "id": 100}],
        number=8,
    )

    assert _holder(await _item(client, project)) == (ops, "offered", "tracker")
    assert _holder(await _item(client, project, "northwind/billing-api#8")) == (dev, "offered", "tracker")


async def test_a_link_of_another_provider_or_another_organisation_offers_nothing(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """The match is on the organisation, the provider and the instance: a verified GitLab link with the
    same id, and a verified GitHub link of the same instance and id in another organisation, offer
    nothing, though their members are contributors here."""
    from tranibor_api.db.models import LinkedAccount, Organization
    from tranibor_api.db.session import session_scope

    await _github(client, project)
    dev = await _member(client, "dev@northwind.dev")
    ops = await _member(client, "ops@northwind.dev")
    async with session_scope() as session:
        org_id = (
            await session.execute(select(Organization.id).where(Organization.slug == "northwind"))
        ).scalar_one()
        elsewhere = Organization(slug="elsewhere", name="Elsewhere")
        session.add(elsewhere)
        await session.flush()
        session.add_all(
            [
                LinkedAccount(
                    org_id=org_id,
                    user_id=dev,
                    provider="gitlab",
                    base_url="https://github.com",
                    external_id="583231",
                    login="devon",
                    verified=True,
                    connector="gitlab",
                ),
                LinkedAccount(
                    org_id=elsewhere.id,
                    user_id=ops,
                    provider="github",
                    base_url="https://github.com",
                    external_id="777",
                    login="opsy",
                    verified=True,
                    connector="github",
                ),
            ]
        )

    await _deliver(client, "opened", "d-1", [{"login": "devon", "id": 583231}, {"login": "opsy", "id": 777}])

    item = await _item(client, project)
    assert item["responsible"]["source"] == "default"
    assert len(await _history(item["id"])) == 1


async def test_who_may_hold_the_item_is_checked_beyond_item_control(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """ADR 0247 §3: a machine account, a member who cannot read a marked item, a personal space and a closed
    item each keep the tracker from offering it, for a member whose link is proven and who holds
    `item:control`."""
    from tranibor_api.db.models import Project, User, WorkItem
    from tranibor_api.db.session import session_scope

    await _github(client, project)
    await _instance(client, forge, "github", "github")
    dev = await _member(client, "dev@northwind.dev")
    await _prove(client, forge, "dev@northwind.dev", "devon", 20)
    mine = [{"login": "devon", "id": 20}]

    # A machine account, though it holds the role and the link.
    async with session_scope() as session:
        user = await session.get(User, dev)
        assert user is not None
        user.is_service = True
    await _deliver(client, "opened", "d-1", mine)
    held = (await _item(client, project))["responsible"]
    assert held["source"] == "default", "a service account holds nothing"
    async with session_scope() as session:
        user = await session.get(User, dev)
        assert user is not None
        user.is_service = False

    # The same person, offered at the next change once nothing else stands in the way: the control.
    await _deliver(client, "assigned", "d-2", mine)
    assert _holder(await _item(client, project)) == (dev, "offered", "tracker")
    item_id = (await _item(client, project))["id"]

    async def hold_nothing() -> None:
        async with session_scope() as session:
            row = await session.get(WorkItem, item_id)
            assert row is not None
            row.responsible_user_id = row.responsible_state = row.responsible_source = None
            row.responsible_since = None

    # A marked item the contributor does not read.
    await hold_nothing()
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.restricted_knowledge = ["secret-base"]
    await _deliver(client, "assigned", "d-3", mine)
    assert (await _item(client, project))["responsible"] is None, "a member who cannot read it is passed over"
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.restricted_knowledge = []

    # A closed item keeps its holder (none), whatever the tracker says.
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.closed_at = row.created_at
    await _deliver(client, "assigned", "d-4", mine)
    assert (await _item(client, project))["responsible"] is None, "a closed item is not offered"
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.closed_at = None

    # A personal space: only its owner's own gesture names a holder there.
    async with session_scope(orgs="*") as session:
        space = await session.get(Project, project["id"])
        assert space is not None
        await make_space(session, space, dev)
    await _deliver(client, "assigned", "d-5", mine)
    # Row-level security shows a personal space to its owner only (PostgreSQL): read it as the owner.
    await login(client, "dev@northwind.dev")
    assert (await _item(client, project))["responsible"] is None, (
        "nobody is offered an item of a personal space"
    )
    await login(client, ADMIN)
    async with session_scope(orgs="*") as session:
        space = await session.get(Project, project["id"])
        assert space is not None
        space.kind, space.owner_user_id = "team", None

    # Control: with every gate open again, the same event offers it.
    await _deliver(client, "assigned", "d-6", mine)
    assert _holder(await _item(client, project)) == (dev, "offered", "tracker")


async def test_only_an_event_that_changed_the_assignees_is_followed(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """An edit of the title carries the current assignees but changed none: nothing moves. The same
    assignees delivered again as `assigned` name the holder already: no second history row."""
    await _github(client, project)
    dev, _ops = await _two_proven(client, forge)
    await _deliver(client, "opened", "d-1", [])
    item_id = (await _item(client, project))["id"]

    await _deliver(client, "edited", "d-2", [{"login": "devon", "id": 20}])
    lead = (await _item(client, project))["responsible"]
    assert lead["source"] == "default", "an edit is not a change of assignee"
    assert len(await _history(item_id)) == 1

    await _deliver(client, "assigned", "d-3", [{"login": "devon", "id": 20}])
    await _deliver(client, "assigned", "d-4", [{"login": "devon", "id": 20}])
    assert _holder(await _item(client, project)) == (dev, "offered", "tracker")
    assert (await _history(item_id))[1:] == [
        (lead["user_id"], dev, "offered", "assign", "tracker", "system", None)
    ], "the tracker names someone over the project's rule"
    assert len(await _events(item_id)) == 2 and len(await _audit("workitem.responsible.")) == 2
    assert "responsible_not_applied" not in await _outcomes(client, project)


async def _stale_read(
    client: AsyncClient, project: dict[str, Any], interleaved: Any
) -> tuple[Any, str, list[Any]]:
    """The service's own sequence, interleaved: it reads the work item (offered to `dev` by the tracker),
    another session commits `interleaved(row)` to it, and then the tracker's change of assignee to `ops`
    is applied from the stale read. Returns what it said, the item's id and what it left behind."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.tracker_assignee import ForgeAssignees, follow_tracker_assignees

    item_id = (await _item(client, project))["id"]
    async with session_scope() as reading:
        stale = await reading.get(WorkItem, item_id)
        space = await reading.get(Project, project["id"])
        assert stale is not None and space is not None and stale.responsible_source == "tracker"
        async with session_scope() as writing:
            row = await writing.get(WorkItem, item_id)
            assert row is not None
            interleaved(row)
        said = await follow_tracker_assignees(
            reading,
            space,
            stale,
            ForgeAssignees.of(
                {"provider": "github", "base_url": "https://github.com"}, ["100"], changed=True
            ),
        )
    return said, item_id, await _history(item_id)


@pytest.mark.parametrize("what", ["assigned_by_an_administrator", "handed_to_someone_else"])
async def test_a_change_made_between_the_read_and_the_write_is_not_overwritten(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    forge: FakeForge,
    signed: None,
    what: str,
) -> None:
    """The write is a compare-and-set on the whole holding (ADR 0247 §4): an administrator who assigns the
    same person between the tracker's read and its write, or hands the item to someone else, wins. The
    tracker writes nothing: no history, no audit, no event, and the source stays the other's."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.services.tracker_assignee import Followed

    await _github(client, project)
    dev, ops = await _two_proven(client, forge)
    await _deliver(client, "opened", "d-1", [{"login": "devon", "id": 20}])
    assert _holder(await _item(client, project)) == (dev, "offered", "tracker")
    [birth] = await _history((await _item(client, project))["id"])

    def interleaved(row: WorkItem) -> None:
        if what == "assigned_by_an_administrator":
            row.responsible_source = "assign"
        else:
            row.responsible_user_id = ops

    said, item_id, history = await _stale_read(client, project, interleaved)

    assert said is Followed.NOT_APPLIED
    assert history == [birth], "nothing was written"
    assert len(await _audit("workitem.responsible.")) == 1 and len(await _events(item_id)) == 1
    held = _holder(await _item(client, project))
    assert held == (
        (dev, "offered", "assign") if what == "assigned_by_an_administrator" else (ops, "offered", "tracker")
    )


async def test_an_item_that_has_a_holder_is_not_offered_at_birth(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """`offer_tracker_assignee` is for an item nobody holds: called on a held one it writes nothing."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.tracker_assignee import ForgeAssignees, offer_tracker_assignee

    await _github(client, project)
    dev, _ops = await _two_proven(client, forge)
    await _deliver(client, "opened", "d-1", [])
    item_id = (await _item(client, project))["id"]
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        assert row is not None
        row.responsible_user_id, row.responsible_state, row.responsible_source = dev, "offered", "assign"
        row.responsible_since = row.created_at
    async with session_scope() as session:
        row = await session.get(WorkItem, item_id)
        space = await session.get(Project, project["id"])
        assert row is not None and space is not None
        offered = await offer_tracker_assignee(
            session,
            space,
            row,
            ForgeAssignees.of({"provider": "github", "base_url": "https://github.com"}, ["100"]),
        )
    assert offered is None
    assert _holder(await _item(client, project)) == (dev, "offered", "assign")
    assert len(await _history(item_id)) == 1, "the birth, and nothing more"


async def test_a_member_who_refused_the_item_is_not_offered_it_again(
    client: AsyncClient, admin: str, project: dict[str, Any], forge: FakeForge, signed: None
) -> None:
    """ADR 0247 §8: a refusal stands; the tracker's next change of assignee offers the next proven assignee
    or nobody, never the member who refused (the history keeps the refusal)."""
    from tranibor_api.db.models import WorkItem, WorkItemResponsibility
    from tranibor_api.db.session import session_scope

    await _github(client, project)
    dev, ops = await _two_proven(client, forge)
    await _deliver(client, "opened", "d-1", [{"login": "devon", "id": 20}])
    item = await _item(client, project)
    async with session_scope() as session:  # what S89-76's refusal writes: the holder's, then nobody
        row = await session.get(WorkItem, item["id"])
        assert row is not None
        row.responsible_user_id = row.responsible_state = row.responsible_source = None
        row.responsible_since = None
        session.add(
            WorkItemResponsibility(
                work_item_id=item["id"],
                project_id=project["id"],
                from_user_id=dev,
                to_user_id=None,
                state=None,
                gesture="refuse",
                source=None,
                reason=None,
                by_user_id=dev,
                via="cookie",
                at=row.created_at,
            )
        )

    await _deliver(client, "assigned", "d-2", [{"login": "devon", "id": 20}])
    assert (await _item(client, project))["responsible"] is None, "the refuser is not offered it again"
    await _deliver(client, "assigned", "d-3", [{"login": "devon", "id": 20}, {"login": "opsy", "id": 100}])
    assert _holder(await _item(client, project)) == (ops, "offered", "tracker")
