# SPDX-License-Identifier: Apache-2.0
"""Ask proposes an application instead of an artifact (S97-10, ADR 0309 §8).

The proposal carries the criterion of §8 that made it software, in a sentence, and starts nothing; it is
offered only where the installation names a starter and the person may start a workflow that delivers code.
Confirmed by the person, a repository is started from the starter (the fake forge), a work item of that
workflow is filed in the project with the starter, the requirements and the reason, and the person keeps an
artifact that links to both and holds no code. A person who may no longer write to the project starts nothing.
The data is invented.
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import select, update
from tranibor_adapters.fakes import FakeObjectStore
from tranibor_adapters.fakes.repository_starter import FakeRepositoryStarter, reset_fake_repository_starter
from tranibor_testkit.workflows import CORE_SIMPLE

from .agent_scopes_kit import as_user
from .kits.conversations import ME
from .kits.discussion_offers import ADMIN, MEMBER, _house, plugins  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

ORG = "/api/v1/orgs/northwind"
STARTER = "https://github.com/northwind/app-starter"
SLOTS: dict[str, Any] = {
    "project": "billing-api",
    "workflow": "deliver-app",
    "name": "supplier-slots",
    "criteria": ["outside_readers", "related_tables"],
    "because": "suppliers sign in to book delivery slots tied to purchase orders and docks",
    "requirements": ["Suppliers sign in", "A slot is tied to a purchase order and a dock"],
}


@pytest.fixture(autouse=True)
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


@pytest.fixture
def forge() -> Iterator[FakeRepositoryStarter]:
    """The suite runs with `TRANIBOR_FAKES=1`: the repository starter is the fake forge, new for each test."""
    yield reset_fake_repository_starter()
    reset_fake_repository_starter()


def _delivering(name: str = "deliver-app", *, code: bool = True) -> str:
    """The core's simple flow, whose developer works through source control when `code`."""
    document = yaml.safe_load(CORE_SIMPLE)
    document["metadata"]["name"] = name
    if code:
        document["actors"]["dev"]["needs"] = ["scm"]
    return yaml.safe_dump(document, sort_keys=False)


async def _ready(client: AsyncClient, project: dict[str, Any], *, starter: str | None = STARTER) -> None:
    """Ask installed, `billing-api` holding a workflow that delivers code and one that does not, and the
    installation's starter set (or not)."""
    await _house(client)
    for name, code in (("deliver-app", True), ("plain", False)):
        published = await client.put(
            f"/api/v1/projects/{project['id']}/workflows/{name}", json={"yaml": _delivering(name, code=code)}
        )
        assert published.status_code == 200, published.text
    if starter is not None:
        changed = await client.patch(
            f"{ORG}/assistants/ask", json={"config": {"application_starter": starter}}
        )
        assert changed.status_code == 200, changed.text


async def _conversation(client: AsyncClient, email: str = ADMIN) -> str:
    await as_user(client, email)
    opened = await client.post(ME, json={"about": {"kind": "organisation"}})
    assert opened.status_code == 201, opened.text
    assert opened.json()["assistant"] == "ask"
    return str(opened.json()["id"])


async def _offered(conversation: str) -> dict[str, Any]:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_extras import conversation_extras

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        extras = await conversation_extras(session, record, [])
        return {name: tool for name, tool in extras.platform.items() if name == "propose_application"}


async def _propose(conversation: str, arguments: dict[str, Any]) -> str:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_extras import conversation_extras

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        extras = await conversation_extras(session, record, [])
        assert extras.serves("propose_application")
        return await extras.call(session, "propose_application", arguments)


async def _actions(conversation: str) -> list[Any]:
    from tranibor_api.db.models import ConversationAction
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list(
            (
                await session.execute(
                    select(ConversationAction).where(ConversationAction.conversation_id == conversation)
                )
            ).scalars()
        )
        for row in rows:
            session.expunge(row)
        return rows


async def _applications() -> list[Any]:
    """The work items that deliver an application."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        items = [
            i
            for i in (await session.execute(select(WorkItem))).scalars()
            if "application" in (i.documents or {})
        ]
        for item in items:
            session.expunge(item)
        return items


async def _workflow_of(item: Any) -> str:
    from tranibor_api.db.models import WorkflowDef
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(WorkflowDef, item.workflow_def_id)
        assert row is not None
        return str(row.name)


async def _kept(conversation: str) -> dict[str, Any]:
    """The person's artifacts written in this discussion, by name, with their latest revision."""
    from tranibor_api.db.models import ArtifactHead, ArtifactRecord
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = (
            await session.execute(
                select(ArtifactHead, ArtifactRecord)
                .join(ArtifactRecord, ArtifactRecord.head_id == ArtifactHead.id)
                .where(ArtifactHead.origin == conversation)
            )
        ).all()
        found: dict[str, Any] = {}
        for head, row in rows:
            session.expunge(head)
            session.expunge(row)
            found[head.name] = (head, row)
        return found


# ───────────────────────── the proposal ─────────────────────────


async def test_no_starter_no_proposal_and_a_starter_offers_only_the_workflows_that_deliver_code(
    client: AsyncClient, org: str, project: dict[str, Any], plugins: Path, upstream: Upstream
) -> None:
    await _ready(client, project, starter=None)
    conversation = await _conversation(client)
    assert await _offered(conversation) == {}, (
        "without a starter there is nothing to start an application from"
    )

    refused = await client.patch(f"{ORG}/assistants/ask", json={"config": {"application_starter": "ftp://x"}})
    assert refused.status_code == 422, "the starter is a repository's address over HTTPS"
    assert (
        await client.patch(f"{ORG}/assistants/ask", json={"config": {"application_starter": STARTER}})
    ).status_code == 200
    (tool,) = (await _offered(conversation)).values()
    assert "project `billing-api`, workflow `deliver-app`" in tool.description
    assert "`plain`" not in tool.description, "a workflow that delivers no code delivers no application"
    assert "A checklist, one table, a tool to enter hours" in tool.description


async def test_a_proposal_says_which_criterion_made_it_software_and_starts_nothing(
    client: AsyncClient, org: str, project: dict[str, Any], plugins: Path, upstream: Upstream, forge: Any
) -> None:
    await _ready(client, project)
    conversation = await _conversation(client)
    for wrong, said in (
        ({**SLOTS, "criteria": []}, "`criteria` names one or more"),
        ({**SLOTS, "criteria": ["a_checklist"]}, "`criteria` names one or more"),
        ({**SLOTS, "workflow": "plain"}, "no workflow `plain` that delivers code"),
        ({**SLOTS, "name": "Supplier Slots"}, "`name` is a repository name"),
        ({**SLOTS, "requirements": []}, "`requirements` is a list"),
    ):
        told = await _propose(conversation, wrong)
        assert told.startswith("not proposed") and said in told, told
    assert await _actions(conversation) == []

    told = await _propose(conversation, SLOTS)
    assert "NOTHING was started" in told, told
    (action,) = await _actions(conversation)
    sentence = (
        "An application rather than an artifact, because it needs several related tables and readers outside "
        "the organisation: suppliers sign in to book delivery slots tied to purchase orders and docks."
    )
    assert action.target["reason"] == sentence and sentence in told
    assert action.summary.startswith("Start the application “supplier-slots” in billing-api. An application")
    assert (action.kind, action.status, action.operation) == ("launch", "proposed", "start_application")
    assert action.target["starter"] == STARTER
    assert action.target["repository"] == "https://github.com/northwind/supplier-slots"
    assert await _applications() == [] and forge.started == [], "a proposal starts nothing"

    card = (await client.get(f"{ME}/{conversation}/actions")).json()["items"][0]["preview"]
    lines = {line["label"]: line["value"] for line in card["lines"]}
    assert card["title"] == "Start the application supplier-slots in billing-api"
    assert lines["Why an application"] == sentence and lines["Started from"] == STARTER
    assert "- Suppliers sign in" in lines["Requirements"]


async def test_a_person_who_may_not_start_work_is_offered_nothing_and_proposes_nothing(
    client: AsyncClient, org: str, project: dict[str, Any], plugins: Path, upstream: Upstream
) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    await _ready(client, project)
    conversation = await _conversation(client, MEMBER)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == MEMBER))).scalar_one()
        await session.execute(update(Membership).where(Membership.user_id == user.id).values(role="viewer"))
    assert await _offered(conversation) == {}
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.services.conversation_applications import call

    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        told = await call(session, record, SLOTS)
    assert told.startswith("not proposed: no project `billing-api` where the person may start work"), told


# ───────────────────────── the confirmation ─────────────────────────


async def test_a_confirmed_proposal_starts_the_repository_and_the_work_item_and_keeps_a_link_with_no_code(
    client: AsyncClient, org: str, project: dict[str, Any], plugins: Path, upstream: Upstream, forge: Any
) -> None:
    await _ready(client, project)
    conversation = await _conversation(client)
    await _propose(conversation, SLOTS)
    (action,) = await _actions(conversation)

    confirmed = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert forge.started == [
        {
            "starter": STARTER,
            "name": "supplier-slots",
            "description": action.target["reason"],
            "key": action.id,
        }
    ]
    (item,) = await _applications()
    assert item.project_id == project["id"] and confirmed.json()["result"]["workflow"] == "deliver-app"
    assert await _workflow_of(item) == "deliver-app"
    application = item.documents["application"]
    assert application["starter"] == STARTER and application["started"] is True
    assert application["repository"] == "https://github.com/northwind/supplier-slots"
    assert application["requirements"] == SLOTS["requirements"]
    assert application["criteria"] == ["related_tables", "outside_readers"]
    assert application["reason"] == action.target["reason"]
    for said in (STARTER, "Suppliers sign in", "readers outside the organisation"):
        assert said in (item.body_snapshot or ""), said
    result = confirmed.json()["result"]
    assert result["work_item_key"] == item.tracker_key and result["repository"] == application["repository"]
    receipt = confirmed.json()["receipt"]
    assert receipt["text"] == "Started the application supplier-slots"

    head, revision = (await _kept(conversation))["application-supplier-slots"]
    assert (head.layout, revision.type) == ("document", "markdown")
    text = str(revision.content)
    assert application["repository"] in text and item.tracker_key in text and f"/items/{item.id}" in text
    assert "`" not in text and "<" not in text, "a link artifact holds no code"
    assert len(text) < 2_000, "links and a few lines, nothing of the application itself"

    again = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert again.status_code == 409, "a replayed confirmation starts nothing twice"
    assert len(forge.started) == 1 and len(await _applications()) == 1


async def test_a_person_who_lost_the_right_to_write_to_the_project_starts_nothing(
    client: AsyncClient, org: str, project: dict[str, Any], plugins: Path, upstream: Upstream, forge: Any
) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    await _ready(client, project)
    conversation = await _conversation(client, MEMBER)
    assert (await _propose(conversation, SLOTS)).startswith("Action"), "a contributor may propose it"
    (action,) = await _actions(conversation)
    async with session_scope(orgs="*") as session:
        user = (await session.execute(select(User).where(User.email == MEMBER))).scalar_one()
        await session.execute(update(Membership).where(Membership.user_id == user.id).values(role="viewer"))

    refused = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert refused.status_code == 403 and refused.json()["code"] == "item_forbidden", refused.text
    assert forge.started == [] and await _applications() == [] and await _kept(conversation) == {}


async def test_a_starter_changed_or_a_forge_that_refuses_starts_nothing(
    client: AsyncClient, org: str, project: dict[str, Any], plugins: Path, upstream: Upstream, forge: Any
) -> None:
    await _ready(client, project)
    conversation = await _conversation(client)
    await _propose(conversation, SLOTS)
    (action,) = await _actions(conversation)

    other = "https://github.com/northwind/other-starter"
    assert (
        await client.patch(f"{ORG}/assistants/ask", json={"config": {"application_starter": other}})
    ).status_code == 200
    changed = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert changed.status_code == 409 and changed.json()["code"] == "starter_changed", changed.text

    assert (
        await client.patch(f"{ORG}/assistants/ask", json={"config": {"application_starter": STARTER}})
    ).status_code == 200
    forge.fail_next("the name is taken")
    refused = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert refused.status_code == 502, refused.text
    assert forge.started == [] and await _applications() == [] and await _kept(conversation) == {}


async def test_without_a_forge_the_work_item_says_the_repository_is_to_be_started_from_the_starter(
    client: AsyncClient,
    org: str,
    project: dict[str, Any],
    plugins: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_api.services import conversation_applications

    async def no_starter(*_: Any) -> None:  # a forge with no starter
        return None

    monkeypatch.setattr(conversation_applications, "repository_starter", no_starter)
    await _ready(client, project)
    conversation = await _conversation(client)
    await _propose(conversation, SLOTS)
    (action,) = await _actions(conversation)
    confirmed = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    (item,) = await _applications()
    assert item.documents["application"]["started"] is False
    assert f"Start the repository https://github.com/northwind/supplier-slots from the starter {STARTER}" in (
        item.body_snapshot or ""
    )
    _, revision = (await _kept(conversation))["application-supplier-slots"]
    assert "to be started from the starter" in str(revision.content)


# ───────────────────────── the forge's starter and its credential ─────────────────────────

APP_KEY = "-----BEGIN RSA PRIVATE KEY-----\nx\n-----END RSA PRIVATE KEY-----"  # gitleaks:allow - invented


@pytest.fixture
def real_adapters(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The repository starter chosen as outside the fakes, on a deployment with a GitHub App. The rest of the
    platform keeps its fakes: only `repository_starter` reads the switch here."""
    from tranibor_api.config import get_settings, reset_settings_cache
    from tranibor_api.services import conversation_applications

    monkeypatch.setenv("TRANIBOR_GITHUB_APP_ID", "5242171")
    monkeypatch.setenv("TRANIBOR_GITHUB_APP_PRIVATE_KEY", APP_KEY)
    reset_settings_cache()
    real = get_settings().model_copy(update={"fakes": False})
    monkeypatch.setattr(conversation_applications, "get_settings", lambda: real)
    yield
    monkeypatch.delenv("TRANIBOR_GITHUB_APP_ID")
    monkeypatch.delenv("TRANIBOR_GITHUB_APP_PRIVATE_KEY")
    reset_settings_cache()


async def _scm(project: dict[str, Any], type_: str | None) -> None:
    """The project's source control: GitHub's App (`github`), another forge, or none."""
    from tranibor_api.db.models import Connector
    from tranibor_api.db.session import session_scope

    if type_ is None:
        return
    async with session_scope(orgs="*") as session:
        config = {"repo": "northwind/billing-api"} if type_ == "github" else {"project": "northwind/billing"}
        session.add(Connector(project_id=project["id"], kind="scm", type=type_, config=config))


async def _org_of(project: dict[str, Any]) -> str:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return str(row.org_id)


async def _starter_for(project: dict[str, Any], starter: str) -> Any:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_applications import repository_starter

    async with session_scope(orgs="*") as session:
        row = await session.get(Project, project["id"])
        assert row is not None
        return await repository_starter(session, row.org_id, row, starter)


async def test_outside_the_fakes_a_github_starter_uses_the_installation_the_organisation_claimed(
    client: AsyncClient, org: str, project: dict[str, Any], real_adapters: None
) -> None:
    from tranibor_adapters.github.repository_starter import GitHubRepositoryStarter
    from tranibor_api.errors import ApiError

    from .github_app_kit import add_organisation, claim_for

    assert await _starter_for(project, "https://gitlab.example.org/northwind/app-starter") is None, (
        "no forge implements a starter elsewhere: a person starts the repository"
    )
    with pytest.raises(ApiError) as unconnected:
        await _starter_for(project, STARTER)
    assert (unconnected.value.status_code, unconnected.value.extra["code"]) == (
        502,
        "starter_forge_not_connected",
    ), "a project whose code is not reached through the App cannot deliver in the repository it would start"

    await _scm(project, "github")
    with pytest.raises(ApiError) as unclaimed:
        await _starter_for(project, STARTER)
    assert unclaimed.value.extra["code"] == "starter_owner_unclaimed"
    assert "not installed on `northwind`" in unclaimed.value.detail

    globex = await add_organisation("globex")
    await claim_for(77, "northwind", globex)
    with pytest.raises(ApiError):
        await _starter_for(project, STARTER)  # another organisation's installation is never borrowed

    await claim_for(5, "northwind", await _org_of(project))
    starting = await _starter_for(project, STARTER)
    assert isinstance(starting, GitHubRepositoryStarter) and starting.private
    assert (starting.auth.app_id, starting.auth.pinned_installation, starting.auth.pinned_account) == (
        "5242171",
        5,
        "northwind",
    )


async def test_outside_the_fakes_another_forge_as_the_projects_source_control_is_refused(
    client: AsyncClient, org: str, project: dict[str, Any], real_adapters: None
) -> None:
    from tranibor_api.errors import ApiError

    await _scm(project, "gitlab")
    with pytest.raises(ApiError) as refused:
        await _starter_for(project, STARTER)
    assert refused.value.extra["code"] == "starter_forge_not_connected"


async def test_a_confirmation_through_github_starts_the_repository_it_answers_and_its_refusal_carries_a_code(
    client: AsyncClient,
    org: str,
    project: dict[str, Any],
    plugins: Path,
    upstream: Upstream,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from tranibor_adapters.fakes.wire import Wire
    from tranibor_adapters.github import GitHubAppAuth
    from tranibor_adapters.github.repository_starter import GitHubRepositoryStarter
    from tranibor_api.services import conversation_applications

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    mint = ("POST", "/app/installations/5/access_tokens")
    wire = Wire({mint: (422, {"message": "The permissions requested are not granted to this installation."})})
    auth = GitHubAppAuth("1", key.decode(), "https://api.github.test", 5, "northwind")
    github = GitHubRepositoryStarter(auth, api_url="https://api.github.test", client=wire.client())

    async def through_github(*_: Any) -> GitHubRepositoryStarter:
        return github

    monkeypatch.setattr(conversation_applications, "repository_starter", through_github)
    await _ready(client, project)
    conversation = await _conversation(client)
    await _propose(conversation, SLOTS)
    (action,) = await _actions(conversation)

    refused = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert refused.status_code == 502 and refused.json()["code"] == "starter_not_permitted", refused.text
    assert "Administration (write)" in refused.json()["detail"]
    assert await _applications() == [] and await _kept(conversation) == {}, "nothing is started"

    started = {
        "html_url": "https://github.com/northwind/supplier-slots",
        "template_repository": {"full_name": "northwind/app-starter"},
    }
    wire.routes.update(
        {
            mint: (201, {"token": "ghs_invented"}),  # gitleaks:allow - an invented token
            ("POST", "/repos/northwind/app-starter/generate"): (201, started),
            ("DELETE", "/installation/token"): (204, None),
        }
    )
    confirmed = await client.post(f"{ME}/{conversation}/actions/{action.id}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert ("POST", "/repos/northwind/app-starter/generate") in wire.sent()
    assert wire.body(-2)["name"] == "supplier-slots" and wire.body(-2)["private"] is True
    (item,) = await _applications()
    assert item.documents["application"]["started"] is True
    assert item.documents["application"]["repository"] == "https://github.com/northwind/supplier-slots"
