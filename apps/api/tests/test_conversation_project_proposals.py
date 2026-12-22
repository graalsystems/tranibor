"""Ask finds projects and workflows by name, and proposes a new project and the copy of a workflow.

The readers (`list_projects` with `query`, `list_workflows`, `describe_workflow` with `name`) run as the
person and find a project by its repository URL and a workflow by its name across the organisation. The two
proposals (`propose_project`, `propose_workflow_copy`) execute nothing when called: the person confirms, the
right is read again then, the project is created by the code of `POST /orgs/{org}/projects` and the workflow
copied by the code of `PUT /projects/{id}/workflows/{name}`, and a replayed confirmation does nothing
(ADR 0008).
"""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from sqlalchemy import func, select, update
from tranibor_testkit.workflows import CORE_SIMPLE

from .agent_scopes_kit import add_member, as_user, make_project
from .kits.assistant_install import offline  # noqa: F401
from .kits.assistant_launches import AUDIENCE, installation_id, set_groups
from .kits.conversation_proposals import ADMIN, ME, _confirm, _ready
from .kits.conversations import _open, _say
from .kits.mcp_two_organisations import two_organisations  # noqa: F401
from .kits.synthetic_installation import synthetic_installation  # noqa: F401
from .test_agent_sessions import Upstream, upstream  # noqa: F401

pytestmark = pytest.mark.usefixtures("synthetic_installation")

OWNER = "owner@northwind.dev"
PERSON = "reader@northwind.dev"
REPOSITORIES = [
    "https://github.com/acme/platform",
    "https://github.com/acme/platform-agents",
    "https://github.com/acme/platform-ee",
]
NEW_PROJECT = {"name": "Platform", "repositories": REPOSITORIES}


async def _talk(email: str) -> str:
    await set_groups(email, [AUDIENCE])
    return await _open("northwind", email, installation_id=await installation_id())


def _told(upstream: Upstream) -> list[str]:
    (_, last) = upstream.model.requests[-1]
    return [str(m["content"]) for m in last["messages"] if m["role"] == "tool"]


def _offered(upstream: Upstream) -> set[str]:
    (_, sent) = upstream.model.requests[0]
    return {tool["function"]["name"] for tool in sent["tools"]}


async def _ask(
    client: AsyncClient, upstream: Upstream, conversation: str, *calls: tuple[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """One turn in which the model makes `calls`; the conversation's actions after it."""
    chain = upstream.model
    for name, arguments in calls:
        chain = chain.call(name, arguments)
    chain.say("Done.")
    answer = await _say(client, conversation, "Please prepare that.")
    assert answer.status_code == 200, answer.text
    return list((await client.get(f"{ME}/{conversation}/actions")).json()["items"])


async def _projects(slug: str) -> list[Any]:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list((await session.execute(select(Project).where(Project.slug == slug))).scalars())
        for row in rows:
            session.expunge(row)
        return rows


async def _workflows(slug: str) -> list[Any]:
    from tranibor_api.db.models import Project, WorkflowDef
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        rows = list(
            (
                await session.execute(
                    select(WorkflowDef)
                    .join(Project, Project.id == WorkflowDef.project_id)
                    .where(Project.slug == slug)
                )
            ).scalars()
        )
        for row in rows:
            session.expunge(row)
        return rows


@pytest.fixture
async def ready(client: AsyncClient, project: dict[str, Any], offline: Path) -> dict[str, Any]:
    """The assistant installed, `billing-api` holding the workflow `core-simple`, as the administrator."""
    await _ready(client, project, offline)
    return project


# ───────────────────────── the readers ─────────────────────────


async def test_list_projects_finds_a_project_by_repository_url_and_shows_its_repositories(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await make_project(client, "platform")
    await as_user(client, ADMIN)
    conversation = await _talk(ADMIN)
    upstream.model.call("platform_list_projects", {"query": "NORTHWIND/PLATFORM"}).call(
        "platform_list_projects", {"query": "billing"}
    ).call("platform_list_projects", {"query": "nothing-like-it"}).say("Done.")
    assert (await _say(client, conversation, "Find it.")).status_code == 200

    by_url, by_slug, none = _told(upstream)[:3]
    assert "northwind:platform" in by_url and "https://github.com/northwind/platform.git" in by_url
    assert "billing-api" not in by_url, "the query keeps the projects that match"
    assert "billing-api" in by_slug and "northwind:platform" not in by_slug
    assert "0 project(s)" in none


async def test_list_projects_by_the_organisations_name_keeps_all_of_its_projects(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    """S63-162, found on dev on 2026-12-22: asked how many projects it sees in the operator's organisation,
    Ask searched for that organisation's slug and answered 3 of 36, the slug being in no project's slug,
    name or repository."""
    await as_user(client, ADMIN)
    created = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={
            "slug": "orbit",
            "name": "Orbit",
            "config": {
                "slug": "orbit",
                "org": "northwind",
                "delivery": {"repo": {"url": "https://github.com/acme/orbit"}},
            },
        },
    )
    assert created.status_code == 201, created.text
    conversation = await _talk(ADMIN)
    upstream.model.call("platform_list_projects", {"query": "NorthWind"}).call(
        "platform_list_projects", {"query": "northwind:orb"}
    ).say("Done.")
    assert (await _say(client, conversation, "How many projects in northwind?")).status_code == 200
    by_organisation, by_name = _told(upstream)[:2]
    assert "northwind:orbit" in by_organisation and "northwind:billing-api" in by_organisation
    assert "2 project(s)" in by_organisation and "organisation" in by_organisation
    assert "northwind:orbit" in by_name and "billing-api" not in by_name, (
        "`org:slug` as list_projects names it"
    )


async def test_list_projects_finds_the_extra_repositories_too(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await as_user(client, ADMIN)
    created = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={
            "slug": "multi",
            "name": "Multi",
            "config": {
                "slug": "multi",
                "org": "northwind",
                "delivery": {
                    "repo": {"url": "https://github.com/acme/main"},
                    "repositories": [{"name": "side", "url": "https://github.com/acme/Side-Repo.git"}],
                },
            },
        },
    )
    assert created.status_code == 201, created.text
    conversation = await _talk(ADMIN)
    upstream.model.call("platform_list_projects", {"query": "side-repo"}).say("Done.")
    assert (await _say(client, conversation, "Find it.")).status_code == 200
    (found,) = _told(upstream)[:1]
    assert "northwind:multi" in found and "acme/main" in found and "Side-Repo" in found


async def test_list_workflows_by_project_by_name_and_with_the_templates(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await as_user(client, ADMIN)
    other = await make_project(client, "iris")
    document = yaml.safe_load(CORE_SIMPLE)
    document["metadata"]["name"] = "iris-dev"
    document["metadata"]["description"] = "The Iris development flow"
    published = await client.put(
        f"/api/v1/projects/{other['id']}/workflows/iris-dev",
        json={"yaml": yaml.safe_dump(document, sort_keys=False)},
    )
    assert published.status_code == 200, published.text
    conversation = await _talk(ADMIN)
    upstream.model.call("platform_list_workflows", {"project": "northwind:billing-api"}).call(
        "platform_list_workflows", {"query": "IRIS"}
    ).call("platform_list_workflows", {}).say("Done.")
    assert (await _say(client, conversation, "Which workflows?")).status_code == 200

    own, searched, refused = _told(upstream)[:3]
    assert "billing-api › core-simple" in own and "(default)" in own
    assert "workflow templates of the platform" in own
    assert "northwind:iris › iris-dev" in searched and "The Iris development flow" in searched
    assert "billing-api" not in searched.split("workflow templates")[0]
    assert refused.startswith("error:")


async def test_list_workflows_searches_only_the_discussions_organisation(
    client: AsyncClient,
    ready: dict[str, Any],
    upstream: Upstream,
    two_organisations: dict[str, Any],
) -> None:
    document = yaml.safe_load(CORE_SIMPLE)
    document["metadata"]["name"] = "secret-flow"
    published = await client.put(
        f"/api/v1/projects/{two_organisations['id']}/workflows/secret-flow",
        json={"yaml": yaml.safe_dump(document, sort_keys=False)},
    )
    assert published.status_code == 200, published.text
    conversation = await _talk(ADMIN)
    upstream.model.call("platform_list_workflows", {"query": "secret"}).call(
        "platform_list_projects", {"query": "ledger"}
    ).say("Done.")
    assert (await _say(client, conversation, "Search.")).status_code == 200
    workflows, projects = _told(upstream)[:2]
    assert "secret-flow" not in workflows and "0 workflow(s)" in workflows
    assert "0 project(s)" in projects


async def test_describe_workflow_takes_a_name_and_says_what_it_has_when_the_name_is_wrong(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await as_user(client, ADMIN)
    conversation = await _talk(ADMIN)
    upstream.model.call(
        "platform_describe_workflow", {"project": "northwind:billing-api", "name": "core-simple"}
    ).call("platform_describe_workflow", {"project": "northwind:billing-api", "name": "iris"}).say("Done.")
    assert (await _say(client, conversation, "Describe.")).status_code == 200
    described, missing = _told(upstream)[:2]
    assert "workflow core-simple" in described and "→" in described
    assert "`iris` not found" in missing and "core-simple" in missing


# ───────────────────────── what is offered ─────────────────────────


async def test_the_proposals_follow_the_persons_rights(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await add_member(client, OWNER, "project_owner", project="billing-api")
    await add_member(client, PERSON, "contributor", project="billing-api")
    seen: dict[str, set[str]] = {}
    for email in (ADMIN, OWNER, PERSON):
        upstream.model.requests.clear()
        conversation = await _talk(email)
        await as_user(client, email)
        upstream.model.say("Hello.")
        assert (await _say(client, conversation, "Hi")).status_code == 200
        seen[email] = _offered(upstream)
    both = {"propose_project", "propose_workflow_copy"}
    assert both <= seen[ADMIN]
    assert "propose_workflow_copy" in seen[OWNER] and "propose_project" not in seen[OWNER]
    assert not both & seen[PERSON]
    assert "platform_list_workflows" in seen[PERSON], "the readers are offered to every member"


async def test_a_read_only_or_project_bound_discussion_proposes_nothing_of_it(
    client: AsyncClient, ready: dict[str, Any]
) -> None:
    from tranibor_api.db.models import AgentSessionRecord
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.conversation_extras import conversation_extras

    conversation = await _talk(ADMIN)
    async with session_scope(orgs="*") as session:
        record = await session.get(AgentSessionRecord, conversation)
        assert record is not None
        offered = (await conversation_extras(session, record, [])).platform
        assert {"propose_project", "propose_workflow_copy"} <= set(offered)
        record.origin = {"writes": False}
        assert (await conversation_extras(session, record, [])).platform == {}
        record.origin = {"writes": True, "project_id": ready["id"]}
        assert (await conversation_extras(session, record, [])).platform == {}


# ───────────────────────── propose_project ─────────────────────────


async def test_a_project_is_proposed_in_plain_words_and_nothing_is_created(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _talk(ADMIN)
    (action,) = await _ask(client, upstream, conversation, ("propose_project", NEW_PROJECT))
    assert action["need"] == "tranibor" and action["status"] == "proposed" and action["kind"] == "write"
    assert action["summary"] == "Create the project “Platform” (platform) with 3 repositories"
    assert "NOTHING was done" in _told(upstream)[0]
    assert await _projects("platform") == []
    preview = action["preview"]
    assert preview["title"] == "Create the project Platform"
    shown = {line["label"]: line["value"] for line in preview["lines"]}
    assert shown["Project key"] == "platform"
    assert "platform-agents" in shown["Repositories"] and "(main)" in shown["Repositories"]


async def test_confirming_creates_the_project_with_its_three_repositories_once(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _talk(ADMIN)
    (action,) = await _ask(client, upstream, conversation, ("propose_project", NEW_PROJECT))

    confirmed = await _confirm(client, conversation, action)
    assert confirmed.status_code == 200, confirmed.text
    body = confirmed.json()
    assert body["status"] == "executed" and body["result"]["project"] == "platform"
    assert body["receipt"]["text"] == "Created the project platform"
    (created,) = await _projects("platform")
    assert created.status == "draft"
    delivery = created.config["delivery"]
    assert delivery["repo"]["url"] == REPOSITORIES[0]
    assert [(r["name"], r["url"]) for r in delivery["repositories"]] == [
        ("platform-agents", REPOSITORIES[1]),
        ("platform-ee", REPOSITORIES[2]),
    ]

    replayed = await _confirm(client, conversation, action)
    assert replayed.status_code == 409 and replayed.json()["code"] == "action_executed"
    assert len(await _projects("platform")) == 1, "a replayed confirmation does not create twice"


async def test_the_primary_repository_can_be_chosen(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _talk(ADMIN)
    arguments = {**NEW_PROJECT, "slug": "main-ee", "primary": REPOSITORIES[2] + ".git"}
    (action,) = await _ask(client, upstream, conversation, ("propose_project", arguments))
    assert (await _confirm(client, conversation, action)).status_code == 200
    (created,) = await _projects("main-ee")
    assert created.config["delivery"]["repo"]["url"] == REPOSITORIES[2]
    assert {r["url"] for r in created.config["delivery"]["repositories"]} == set(REPOSITORIES[:2])


@pytest.mark.parametrize(
    ("arguments", "why"),
    [
        ({"name": "Billing", "slug": "billing-api"}, "already exists"),
        ({"name": "X", "repositories": REPOSITORIES, "primary": "https://github.com/other/one"}, "primary"),
        ({"name": "X", "repositories": ["https://a/x", "https://b/x"]}, "refused"),
        ({"name": "X", "slug": "personal-me"}, "not a usable project slug"),
    ],
)
async def test_a_bad_project_proposal_is_refused_to_the_model_and_stores_nothing(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream, arguments: dict[str, Any], why: str
) -> None:
    conversation = await _talk(ADMIN)
    assert await _ask(client, upstream, conversation, ("propose_project", arguments)) == []
    assert "not proposed:" in _told(upstream)[0] and why in _told(upstream)[0]


async def test_confirmation_is_refused_when_the_right_disappeared(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    await add_member(client, PERSON, "org_admin")
    conversation = await _talk(PERSON)
    await as_user(client, PERSON)
    (action,) = await _ask(client, upstream, conversation, ("propose_project", NEW_PROJECT))
    async with session_scope(orgs="*") as session:
        uid = (await session.execute(select(User.id).where(User.email == PERSON))).scalar_one()
        await session.execute(
            update(Membership).where(Membership.user_id == uid).values(role="project_owner")
        )

    refused = await _confirm(client, conversation, action)
    assert refused.status_code == 403 and refused.json()["code"] == "project_forbidden", refused.text
    assert await _projects("platform") == []
    still = (await client.get(f"{ME}/{conversation}/actions")).json()["items"][0]
    assert still["status"] == "proposed", "nothing was consumed"


# ───────────────────────── propose_workflow_copy ─────────────────────────

COPY = {
    "source_project": "northwind:billing-api",
    "source_workflow": "core-simple",
    "target_project": "platform",
}


async def test_a_workflow_is_copied_into_an_existing_project_once(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await make_project(client, "platform")
    await as_user(client, ADMIN)
    conversation = await _talk(ADMIN)
    arguments = {**COPY, "target_name": "dev-flow", "changes_summary": "Rename the review stage"}
    (action,) = await _ask(client, upstream, conversation, ("propose_workflow_copy", arguments))
    assert action["summary"] == "Copy the workflow “core-simple” of billing-api into platform as “dev-flow”"
    before = {w.name for w in await _workflows("platform")}
    assert "dev-flow" not in before, "a proposal copies nothing"
    shown = {line["label"]: line["value"] for line in action["preview"]["lines"]}
    assert shown["To adjust afterwards"] == "Rename the review stage"

    confirmed = await _confirm(client, conversation, action)
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["receipt"]["text"] == "Copied dev-flow into platform"
    copies = [w for w in await _workflows("platform") if w.name == "dev-flow"]
    assert len(copies) == 1 and copies[0].is_active
    source = next(w for w in await _workflows("billing-api") if w.name == "core-simple")
    assert yaml.safe_load(copies[0].yaml)["metadata"]["name"] == "dev-flow"
    assert yaml.safe_load(copies[0].yaml)["states"] == yaml.safe_load(source.yaml)["states"]

    replayed = await _confirm(client, conversation, action)
    assert replayed.status_code == 409 and replayed.json()["code"] == "action_executed"
    assert len([w for w in await _workflows("platform") if w.name == "dev-flow"]) == 1


async def test_a_copy_keeps_the_name_when_none_is_given_and_never_overwrites(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await make_project(client, "platform")
    await as_user(client, ADMIN)
    conversation = await _talk(ADMIN)
    (action,) = await _ask(client, upstream, conversation, ("propose_workflow_copy", COPY))
    assert (await _confirm(client, conversation, action)).status_code == 200
    assert any(w.name == "core-simple" for w in await _workflows("platform"))
    # The same copy again is refused at the proposal, and at confirmation when the name was taken since.
    upstream.model.requests.clear()
    assert len(await _ask(client, upstream, conversation, ("propose_workflow_copy", COPY))) == 1
    assert "already has a workflow" in _told(upstream)[-1]


async def test_a_copy_to_a_project_that_does_not_exist_is_refused_at_the_proposal(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _talk(ADMIN)
    assert await _ask(client, upstream, conversation, ("propose_workflow_copy", COPY)) == []
    assert "not proposed:" in _told(upstream)[0] and "no project `platform`" in _told(upstream)[0]


async def test_a_copy_from_a_missing_workflow_says_which_ones_exist(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    await make_project(client, "platform")
    await as_user(client, ADMIN)
    conversation = await _talk(ADMIN)
    arguments = {**COPY, "source_workflow": "iris"}
    assert await _ask(client, upstream, conversation, ("propose_workflow_copy", arguments)) == []
    assert "has no workflow `iris`" in _told(upstream)[0] and "core-simple" in _told(upstream)[0]


async def test_the_copy_card_of_a_project_proposed_here_waits_for_the_project_card(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _talk(ADMIN)
    actions = await _ask(
        client, upstream, conversation, ("propose_project", NEW_PROJECT), ("propose_workflow_copy", COPY)
    )
    project_card, copy_card = sorted(actions, key=lambda a: a["operation"] != "create_project")
    assert copy_card["preview"]["warnings"] == ["Confirm the card that creates this project first."]

    early = await _confirm(client, conversation, copy_card)
    assert early.status_code == 409 and early.json()["code"] == "project_not_found", early.text
    assert "confirm the card that creates it first" in early.text
    assert await _workflows("platform") == []

    assert (await _confirm(client, conversation, project_card)).status_code == 200
    assert (await _confirm(client, conversation, copy_card)).status_code == 200
    assert any(w.name == "core-simple" for w in await _workflows("platform"))


async def test_a_copy_is_refused_when_the_person_lost_the_right_to_write_workflows(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    from tranibor_api.db.models import Membership, User
    from tranibor_api.db.session import session_scope

    await make_project(client, "platform")
    await add_member(client, OWNER, "project_owner", project="platform")
    await add_member(client, OWNER, "contributor", project="billing-api")
    conversation = await _talk(OWNER)
    await as_user(client, OWNER)
    (action,) = await _ask(client, upstream, conversation, ("propose_workflow_copy", COPY))
    async with session_scope(orgs="*") as session:
        uid = (await session.execute(select(User.id).where(User.email == OWNER))).scalar_one()
        await session.execute(
            update(Membership)
            .where(Membership.user_id == uid, Membership.role == "project_owner")
            .values(role="contributor")
        )
    refused = await _confirm(client, conversation, action)
    assert refused.status_code == 403 and refused.json()["code"] == "workflow_forbidden", refused.text
    assert not any(w.name == "core-simple" for w in await _workflows("platform"))


async def test_one_project_per_slug_even_when_two_cards_race(
    client: AsyncClient, ready: dict[str, Any], upstream: Upstream
) -> None:
    conversation = await _talk(ADMIN)
    actions = await _ask(
        client, upstream, conversation, ("propose_project", NEW_PROJECT), ("propose_project", NEW_PROJECT)
    )
    assert len(actions) == 2
    assert (await _confirm(client, conversation, actions[0])).status_code == 200
    second = await _confirm(client, conversation, actions[1])
    assert second.status_code == 409 and "already exists" in second.text
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        count = (
            await session.execute(select(func.count()).select_from(Project).where(Project.slug == "platform"))
        ).scalar_one()
    assert count == 1
