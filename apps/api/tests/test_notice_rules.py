"""Each project routes its own notices (S94-04, ADR 0294 §3, §4): destinations, rules, and the organisation's.

The connectors are the organisation's, created as its administrator does; the tools are a recorder.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from tranibor_core import Message, notice_events, utcnow

from .kits.human_actor import _member, _session

pytestmark = pytest.mark.asyncio

ORG = "/api/v1/orgs/northwind"
RULES = f"{ORG}/notice-rules"
TEAM = {"name": "team", "connector": "slack-acme", "target": {"channel": "#billing"}}
ON_CALL = {"name": "on-call", "connector": "relay", "target": {"to": ["call@x.dev", "duty@x.dev"]}}


@pytest.fixture
def tool() -> Any:
    from tranibor_api.services import place_notices

    sent: list[tuple[str, str, Message]] = []

    async def sender(kind: str, type_name: str, _: dict[str, Any], address: str, message: Message) -> None:
        sent.append((f"{kind}/{type_name}", address, message))

    place_notices.set_sender(sender)
    yield sent
    place_notices.set_sender(None)


@pytest.fixture
async def project(client: AsyncClient, admin: str) -> dict[str, Any]:
    """A project, and the organisation's two connectors that post to a place."""
    from tranibor_api.db.models import Organization, OrgConnector, Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        row = Project(
            org_id=org.id, slug="routed", name="Routed", config={"slug": "routed", "org": "northwind"}
        )
        session.add_all(
            [
                row,
                OrgConnector(org_id=org.id, name="slack-acme", kind="notify", type="slack", config={}),
                OrgConnector(
                    org_id=org.id,
                    name="relay",
                    kind="notify",
                    type="email",
                    config={"host": "smtp.x.dev", "from_address": "t@x.dev"},
                ),
                OrgConnector(org_id=org.id, name="docs", kind="mcp", type="mcp", config={}),
            ]
        )
        await session.flush()
        return {"id": row.id, "org_id": org.id}


async def _save(client: AsyncClient, project: dict[str, Any], **notify: Any) -> Any:
    config = {"slug": "routed", "org": "northwind", "notify": notify}
    return await client.patch(f"/api/v1/projects/{project['id']}", json={"config": config})


async def _tell(project: dict[str, Any], event: str, reference: str = "r1", **more: Any) -> bool:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import place_notices

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return await place_notices.tell_project(
            session, row, event, reference, title=event, line="A title", url="https://c.x/p/routed", **more
        )


async def _deliver() -> dict[str, int]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import place_notices

    async with session_scope(orgs="*") as session:
        return await place_notices.deliver_due(session, now=utcnow() + timedelta(seconds=1))


async def _history(client: AsyncClient, project: dict[str, Any]) -> list[dict[str, Any]]:
    return list((await client.get(f"/api/v1/projects/{project['id']}/notices")).json()["items"])


async def test_two_events_reach_two_destinations_and_each_is_told_once(
    client: AsyncClient, project: dict[str, Any], tool: list[Any]
) -> None:
    saved = await _save(
        client,
        project,
        destinations=[TEAM, ON_CALL],
        rules=[
            {"events": ["work_item.decision_needed"], "to": ["team"]},
            {"events": ["finding.*"], "min_severity": "critical", "to": ["team", "on-call"]},
            {"events": ["finding.recorded"], "to": ["on-call"]},
        ],
    )
    assert saved.status_code == 200, saved.text

    assert await _tell(project, notice_events.DECISION_NEEDED)
    assert await _tell(project, notice_events.FINDING_RECORDED, "critical", level="critical")
    assert await _tell(project, notice_events.FINDING_RECORDED, "low", level="low")
    await _deliver()

    told = sorted((kind, address, message.title) for kind, address, message in tool)
    assert told == [
        ("notify/email", "call@x.dev,duty@x.dev", "finding.recorded"),
        ("notify/email", "call@x.dev,duty@x.dev", "finding.recorded"),
        ("notify/slack", "#billing", "finding.recorded"),
        ("notify/slack", "#billing", "work_item.decision_needed"),
    ], "the critical finding once each, though two rules name on-call; the low one to on-call alone"


async def test_an_event_no_rule_matches_is_recorded_as_unrouted(
    client: AsyncClient, project: dict[str, Any], tool: list[Any]
) -> None:
    await _save(client, project, destinations=[TEAM], rules=[{"events": ["finding.*"], "to": ["team"]}])
    assert await _tell(project, notice_events.DECISION_NEEDED) is False
    assert await _tell(project, notice_events.DECISION_NEEDED) is False
    await _deliver()
    assert tool == []
    (notice,) = await _history(client, project)
    assert (notice["status"], notice["destination"], notice["attempts"]) == ("unrouted", "", 0)


@pytest.mark.parametrize(
    ("connector", "notify", "address"),
    [
        (("slack", {}), {"slack_channel": "#billing"}, "#billing"),
        (("email", {}), {"emails": ["a@x.dev", "b@x.dev"]}, "a@x.dev,b@x.dev"),
        (("slack", {"channel": "#own"}), {}, ""),
        (("slack", {}), {}, None),
        (("email", {}), {}, None),
        (None, {"slack_channel": "#billing"}, None),
    ],
)
async def test_a_project_that_declares_no_destination_keeps_its_own(
    client: AsyncClient,
    project: dict[str, Any],
    tool: list[Any],
    connector: tuple[str, dict[str, Any]] | None,
    notify: dict[str, Any],
    address: str | None,
) -> None:
    """Its `notify` connector takes every event; with nothing that names a channel, nothing is sent."""
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    if connector is not None:
        async with session_scope(orgs="*") as session:
            kind = {"project_id": project["id"], "kind": "notify"}
            session.add(Connector(**kind, type=connector[0], config=connector[1]))
    assert (await _save(client, project, **notify)).status_code == 200
    assert await _tell(project, notice_events.DECISION_NEEDED) is (address is not None)
    await _deliver()
    assert [told for _, told, _ in tool] == ([] if address is None else [address])
    (notice,) = await _history(client, project)
    assert notice["status"] == ("unrouted" if address is None else "sent")
    options = (await client.get(f"/api/v1/projects/{project['id']}/notice-options")).json()
    assert options["own_connector"] is (address is not None)


async def test_a_destination_names_a_connector_available_to_the_project(
    client: AsyncClient, project: dict[str, Any], tool: list[Any]
) -> None:
    from tranibor_api.db.models import OrgConnector, OrgConnectorProject
    from tranibor_api.db.session import session_scope

    async def available(value: str) -> str:
        async with session_scope(orgs="*") as session:
            row = (
                await session.execute(select(OrgConnector).where(OrgConnector.name == "slack-acme"))
            ).scalar_one()
            row.availability = value
            return row.id

    async def offered() -> list[str]:
        options = (await client.get(f"/api/v1/projects/{project['id']}/notice-options")).json()
        return [connector["connector"] for connector in options["connectors"]]

    rules = [{"events": ["*"], "to": ["team"]}]
    connector_id = await available("selected_projects")
    assert await offered() == ["relay"], "neither the one kept from it, nor an MCP server"
    refused = await _save(client, project, destinations=[TEAM], rules=rules)
    assert refused.status_code == 422 and "slack-acme" in refused.text

    async with session_scope(orgs="*") as session:
        session.add(
            OrgConnectorProject(org_id=project["org_id"], connector_id=connector_id, project_id=project["id"])
        )
    assert (await _save(client, project, destinations=[TEAM], rules=rules)).status_code == 200

    async with session_scope(orgs="*") as session:
        for row in (await session.execute(select(OrgConnectorProject))).scalars():
            await session.delete(row)
    await _tell(project, notice_events.DECISION_NEEDED)
    await _deliver()
    assert tool == [], "taken back from the project, it carries nothing more"
    (notice,) = await _history(client, project)
    assert (notice["status"], notice["outcome"]) == ("undelivered", "withdrawn")
    again = await _save(client, project, destinations=[TEAM], rules=rules, emails=["a@x.dev"])
    assert again.status_code == 200, "the rest of the settings is not held hostage"


CHANNEL = "19:a1b2c3d4e5f60718293a4b5c6d7e8f90@thread.tacv2"
CHANNEL_LINK = (
    "https://teams.microsoft.com/l/channel/19%3aa1b2c3d4e5f60718293a4b5c6d7e8f90%40thread.tacv2/General"
    "?groupId=0f0f0f0f-1111-2222-3333-444444444444"
)


async def test_the_organisation_s_teams_bot_posts_to_the_channel_a_project_pasted(
    client: AsyncClient, project: dict[str, Any], tool: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """ADR 0310: the bot that tells members in person is also a destination, and a channel's link names it."""
    monkeypatch.setenv("CONNECTOR_ADR_0310_TEAMS_SECRET", "made-up-bot-secret")  # gitleaks:allow
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(
            OrgConnector(
                org_id=project["org_id"],
                name="teams",
                kind="chat",
                type="teams",
                config={
                    "app_id": "11111111-2222-3333-4444-555555555555",
                    "tenant_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                },
                secret_refs={"client_secret": "env:CONNECTOR_ADR_0310_TEAMS_SECRET"},
            )
        )
    options = (await client.get(f"/api/v1/projects/{project['id']}/notice-options")).json()
    (bot,) = [c for c in options["connectors"] if c["connector"] == "teams"]
    assert (bot["connector_type"], bot["label"]) == ("chat/teams", "Microsoft Teams")
    assert bot["target_schema"]["required"] == ["channel"]

    rules = [{"events": ["*"], "to": ["channel"]}]
    wrong = {"name": "channel", "connector": "teams", "target": {"channel": "#general"}}
    refused = await _save(client, project, destinations=[wrong], rules=rules)
    assert refused.status_code == 422, "a Slack-like name is no Teams channel"
    pasted = {"name": "channel", "connector": "teams", "target": {"channel": CHANNEL_LINK}}
    saved = await _save(client, project, destinations=[pasted], rules=rules)
    assert saved.status_code == 200, saved.text

    assert await _tell(project, notice_events.DECISION_NEEDED)
    await _deliver()
    assert [(kind, address) for kind, address, _ in tool] == [("chat/teams", CHANNEL)], await _history(
        client, project
    )


@pytest.mark.parametrize(
    ("notify", "why"),
    [
        ({"destinations": [{**TEAM, "target": {}}]}, "channel"),
        ({"destinations": [{**TEAM, "target": {"channel": "#a", "host": "x"}}]}, "host"),
        ({"destinations": [{**ON_CALL, "target": {"to": ["nobody"]}}]}, "to.0"),
        ({"destinations": [{**TEAM, "connector": "docs"}]}, "docs"),
        ({"destinations": [TEAM, TEAM]}, "named twice"),
        ({"destinations": [TEAM], "rules": [{"events": ["*"], "to": ["nowhere"]}]}, "nowhere"),
        ({"destinations": [TEAM], "rules": [{"events": ["coffee.ready"], "to": ["team"]}]}, "coffee.ready"),
        ({"destinations": [TEAM], "rules": [{"events": ["agent.budget"], "to": ["team"]}]}, "agent.budget"),
    ],
)
async def test_what_cannot_be_told_is_refused_when_it_is_saved(
    client: AsyncClient, project: dict[str, Any], notify: dict[str, Any], why: str
) -> None:
    refused = await _save(client, project, **notify)
    assert refused.status_code == 422 and why in refused.text, refused.text


async def test_the_organisation_s_events_go_to_its_own_destinations(
    client: AsyncClient, project: dict[str, Any], tool: list[Any]
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import place_notices

    await _save(client, project, destinations=[TEAM], rules=[{"events": ["*"], "to": ["team"]}])

    async def tell(reference: str) -> bool:
        async with session_scope(orgs="*") as session:
            org = await session.get(Organization, project["org_id"])
            assert org is not None
            return await place_notices.tell_organisation(
                session, org, notice_events.AGENT_BUDGET, reference, title="Agent budget"
            )

    assert await tell("a1") is False, "no project's destination takes it"
    written = await client.put(
        RULES, json={"destinations": [ON_CALL], "rules": [{"events": ["agent.*"], "to": ["on-call"]}]}
    )
    assert written.status_code == 200, written.text
    organisations = [event["name"] for event in written.json()["events"]]
    assert organisations == ["agent.budget", "assistant.budget", "memory.report", "model.zero_spend"]
    assert await tell("a2") is True
    assert await tell("a2") is True
    await _deliver()
    assert [address for _, address, _ in tool] == ["call@x.dev,duty@x.dev"]
    history = (await client.get(f"{ORG}/notices")).json()["items"]
    assert sorted(notice["status"] for notice in history) == ["sent", "unrouted"]
    assert await _history(client, project) == [], "and no project shows it"

    refused = await client.put(RULES, json={"rules": [{"events": ["*"], "to": ["gone"]}]})
    assert refused.status_code == 422


async def test_a_destination_is_tried_as_it_is_saved(
    client: AsyncClient, project: dict[str, Any], tool: list[Any]
) -> None:
    from tranibor_adapters.errors import UpstreamError
    from tranibor_api.services import place_notices

    path = f"/api/v1/projects/{project['id']}/notice-destinations"
    assert (await client.post(f"{path}/team/test")).status_code == 422, "not saved yet"
    await _save(client, project, destinations=[TEAM])
    assert (await client.post(f"{path}/team/test")).json()["outcome"] == "sent"
    ((_, address, message),) = tool
    assert address == "#billing" and message.url.endswith("/p/routed/settings/notifications")
    assert await _history(client, project) == [], "a test is not a notice of the project"

    async def refuses(*_: Any) -> None:
        raise UpstreamError("slack", "chat.postMessage: channel_not_found")

    place_notices.set_sender(refuses)
    answer = (await client.post(f"{path}/team/test")).json()
    assert answer["outcome"] == "failed" and "channel_not_found" in answer["detail"]


HOOK = {"name": "hook", "webhook": "https://hooks.partner.example/in"}


async def _open_host(project: dict[str, Any], status: str = "allowed") -> None:
    from tranibor_api.db.models import OrgEgressRule
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        session.add(OrgEgressRule(org_id=project["org_id"], host="hooks.partner.example", status=status))


@pytest.mark.parametrize("mode", ["enforce", "warn", "off"])
async def test_a_project_s_webhook_needs_a_host_the_organisation_opened(
    client: AsyncClient, project: dict[str, Any], mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever the mode of the list: it is the one word an administrator has on this URL."""
    from tranibor_api.services import egress

    monkeypatch.setattr(egress, "mode_of", lambda *_: mode)
    refused = await _save(client, project, destinations=[HOOK])
    assert refused.status_code == 422 and "hooks.partner.example:443" in refused.text
    await _open_host(project)
    assert (await _save(client, project, destinations=[HOOK])).status_code == 200
    other_port = {**HOOK, "webhook": "https://hooks.partner.example:8443/in"}
    assert (await _save(client, project, destinations=[other_port])).status_code == 422


async def test_a_project_s_webhook_is_signed_by_a_key_shown_once(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    """The whole way: the notice queued, then one signed document at the receiver, under the key minted."""
    import httpx
    from tranibor_adapters.http.signature import signature
    from tranibor_adapters.notify.webhook import WebhookNotifier
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import place_notices

    posts: list[httpx.Request] = []

    def receive(request: httpx.Request) -> httpx.Response:
        posts.append(request)
        return httpx.Response(204)

    async def sender(
        kind: str, type_name: str, config: dict[str, Any], address: str, message: Message
    ) -> None:
        assert (kind, type_name, config.pop("public_only")) == ("notify", "webhook", True)
        notifier = WebhookNotifier(
            url=config["url"],
            signing_key=config.get("signing_key", ""),
            transport=httpx.MockTransport(receive),
        )
        await notifier.send(address, message)

    place_notices.set_sender(sender)
    try:
        await _open_host(project)
        path = f"/api/v1/projects/{project['id']}"
        mint = f"{path}/notice-destinations/hook/signing-key"
        assert (await client.post(mint)).status_code == 422, "not saved yet"
        rules = [{"events": ["finding.*"], "to": ["hook"]}]
        assert (await _save(client, project, destinations=[HOOK, TEAM], rules=rules)).status_code == 200
        unsigned = (await client.post(f"{path}/notice-destinations/hook/test")).json()
        assert unsigned["outcome"] == "failed" and "signing key" in unsigned["detail"]
        assert posts == []

        first = (await client.post(mint)).json()
        minted = (await client.post(mint)).json()
        assert (first["version"], minted["version"]) == (1, 2) and first["key"] != minted["key"]
        assert (await client.post(f"{path}/notice-destinations/team/signing-key")).status_code == 422
        options = await client.get(f"{path}/notice-options")
        assert options.json()["signed_webhooks"] == ["hook"]
        assert minted["key"] not in options.text + (await client.get(path)).text

        await _tell(project, notice_events.FINDING_RECORDED, level="critical")
        await _deliver()
        (post,) = posts
        sent = post.headers["X-Tranibor-Signature"]
        stamp = float(sent.split(",")[0].removeprefix("t="))
        assert sent == signature(minted["key"], post.content, now=stamp)
        (notice,) = await _history(client, project)
        assert post.headers["Idempotency-Key"] == notice["id"] and notice["status"] == "sent"
        assert b'"project":"routed"' in post.content and b'"finding_severity":"critical"' in post.content

        async with session_scope(orgs="*") as session:
            audited = (await session.execute(select(AuditLog))).scalars().all()
            assert minted["key"] not in str([vars(row) for row in audited])

        await _save(client, project, destinations=[TEAM])
        await _save(client, project, destinations=[HOOK])
        options = await client.get(f"{path}/notice-options")
        assert options.json()["signed_webhooks"] == [], "declared again, it waits for a key of its own"
    finally:
        place_notices.set_sender(None)


async def test_a_host_closed_since_receives_nothing_more(
    client: AsyncClient, project: dict[str, Any], tool: list[Any]
) -> None:
    from tranibor_api.db.models import OrgEgressRule
    from tranibor_api.db.session import session_scope

    await _open_host(project)
    await _save(client, project, destinations=[HOOK], rules=[{"events": ["*"], "to": ["hook"]}])
    async with session_scope(orgs="*") as session:
        for rule in (await session.execute(select(OrgEgressRule))).scalars():
            rule.status = "requested"
    await _tell(project, notice_events.DECISION_NEEDED)
    await _deliver()
    assert tool == []
    (notice,) = await _history(client, project)
    assert (notice["status"], notice["outcome"]) == ("undelivered", "withdrawn")


async def test_the_organisation_declares_its_webhook_as_a_connector(
    client: AsyncClient, project: dict[str, Any]
) -> None:
    await _open_host(project)
    refused = await client.put(RULES, json={"destinations": [HOOK]})
    assert refused.status_code == 422 and "as a connector" in refused.text
    both = await _save(client, project, destinations=[{**HOOK, "connector": "slack-acme"}])
    assert both.status_code == 422 and "one of the two" in both.text


async def test_a_title_restricted_since_leaves_the_history(
    client: AsyncClient, project: dict[str, Any], tool: list[Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _save(client, project, destinations=[TEAM], rules=[{"events": ["*"], "to": ["team"]}])
    async with session_scope(orgs="*") as session:
        item = WorkItem(project_id=project["id"], tracker_key="R-1", title="A title", state="inbox")
        session.add(item)
        await session.flush()
    await _tell(project, notice_events.DECISION_NEEDED, item=item)
    await _deliver()
    assert [notice["line"] for notice in await _history(client, project)] == ["A title"]
    async with session_scope(orgs="*") as session:
        row = await session.get(WorkItem, item.id)
        assert row is not None
        row.restricted_knowledge = ["hr"]
    assert "A title" not in str(await _history(client, project))


async def test_the_organisation_s_rules_are_its_administrator_s(
    app: Any, client: AsyncClient, project: dict[str, Any]
) -> None:
    """A member without a role on the project reads nothing of it, and nothing of the organisation's."""
    await _member(client, "lea@northwind.dev", "viewer", [])
    lea = await _session(app, "lea@northwind.dev")
    try:
        answers = [
            await lea.get(RULES),
            await lea.put(RULES, json={}),
            await lea.get(f"{ORG}/notices"),
            await lea.post(f"{ORG}/notice-destinations/team/test"),
            await lea.post(f"/api/v1/projects/{project['id']}/notice-destinations/team/test"),
            await lea.post(f"/api/v1/projects/{project['id']}/notice-destinations/hook/signing-key"),
        ]
    finally:
        await lea.aclose()
    assert {answer.status_code for answer in answers} <= {403, 404}, [a.status_code for a in answers]
