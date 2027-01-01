# SPDX-License-Identifier: Apache-2.0
"""What the pull request of a work item carries, by the visibility of its repository (TRANIBOR-21, ADR 0402).

A public repository, or one whose visibility cannot be read, gets the short body by default; a private one
gets what it always did; a project may choose `full`; a marked work item is withheld. Every document holds a
distinct sentinel, so a body that lets one through is seen. The change set of the last tests holds a public,
a private and an unreadable repository."""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts.delivery import RepoConfig
from tranibor_testkit.orchestrator import Fixture

pytestmark = pytest.mark.asyncio

PRIMARY = "northwind/billing-api"
CLIENT = "northwind/client"
TOOLS = "northwind/tools"
BRANCH = f"{RepoConfig.model_fields['branch_prefix'].default}123"
MEMBERS = [
    {"name": "client", "url": "https://github.com/northwind/client.git", "default_branch": "main"},
    {"name": "tools", "url": "https://github.com/northwind/tools.git", "default_branch": "main"},
]
DOCUMENTS = {
    "spec_markdown": "SENTINEL-SPEC",
    "plan_markdown": "SENTINEL-PLAN",
    "review_markdown": "SENTINEL-REVIEW",
    "docs_report": "SENTINEL-DOCS",
    "release_notes_markdown": "SENTINEL-NOTES",
}
PRIVATE_ONLY = ("SENTINEL-SPEC", "SENTINEL-PLAN", "SENTINEL-REVIEW", "SENTINEL-DOCS", "SENTINEL-SNAPSHOT")


async def _scene(
    setup: Fixture,
    *,
    setting: str | None = None,
    withhold: bool = False,
    several: bool = False,
    documents: dict[str, Any] | None = None,
) -> None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        delivery = dict(project.config["delivery"])
        if several:
            delivery["repositories"] = MEMBERS
        if setting is not None:
            delivery["pull_request_body"] = setting
        project.config = {**project.config, "delivery": delivery}
        item.documents = dict(DOCUMENTS if documents is None else documents)
        item.body_snapshot = "SENTINEL-SNAPSHOT"
        item.withhold_in_public = withhold
    if several:
        for repo in (CLIENT, TOOLS):
            setup.adapters.scm.set_diff(repo, "main", BRANCH, [("src/a.ts", 1, 0)])


def _ids(setup: Fixture) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id}


def _pr(scm: Any, repo: str) -> Any:
    (found,) = [pr for pr in scm.prs.values() if pr.ref.repo == repo]
    return found


def _sent(scm: Any, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    """Every body the activity sends, in order: `(call, repository, body)`."""
    sent: list[tuple[str, str, str]] = []
    opened, updated = scm.open_pr, scm.update_pr

    async def open_pr(repo: str, head: str, base: str, title: str, body: str, draft: bool) -> Any:
        sent.append(("open_pr", repo, body))
        return await opened(repo, head, base, title, body, draft)

    async def update_pr(ref: Any, body: str | None, draft: bool | None) -> None:
        sent.append(("update_pr", ref.repo, body or ""))
        await updated(ref, body, draft)

    monkeypatch.setattr(scm, "open_pr", open_pr)
    monkeypatch.setattr(scm, "update_pr", update_pr)
    return sent


async def _full_body(setup: Fixture) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_software_delivery.source_control import _pr_body

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        return _pr_body(item, item.documents)


async def _open(setup: Fixture) -> dict[str, Any]:
    from tranibor_software_delivery.source_control import open_pull_request

    return await open_pull_request(_ids(setup))


def _holds_nothing_private(body: str) -> None:
    for sentinel in PRIVATE_ONLY:
        assert sentinel not in body, f"{sentinel} reached a public body"


# ───────────────────────── one repository ─────────────────────────


async def test_a_public_repository_gets_the_short_body_by_default(setup: Fixture) -> None:
    await _scene(setup)
    await _open(setup)
    (pr,) = setup.adapters.scm.prs.values()
    assert pr.body.startswith(f"Work item: {setup.tracker_key}\n")
    assert "SENTINEL-NOTES" in pr.body
    assert f"/p/{setup.project_slug}/items/{setup.work_item_id}" in pr.body
    _holds_nothing_private(pr.body)
    assert "## Plan" not in pr.body


async def test_without_a_public_summary_the_title_is_the_summary(setup: Fixture) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    await _scene(setup)
    await _open(setup)
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        title = item.title
    (pr,) = setup.adapters.scm.prs.values()
    assert f"\n\n{title}\n" in pr.body


@pytest.mark.parametrize("how", ["raises", "times out", "none", "no call"])
async def test_an_unreadable_visibility_is_handled_as_public(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    import tranibor_software_delivery.source_control as source_control
    from tranibor_adapters.errors import UpstreamError

    await _scene(setup)
    scm = setup.adapters.scm
    if how == "raises":
        scm.visibility_error = UpstreamError("scm", "502 from the forge")
    elif how == "times out":
        import asyncio

        async def never(repo: str) -> str:
            await asyncio.sleep(3600)
            return "private"

        monkeypatch.setattr(scm, "repo_visibility", never)
        monkeypatch.setattr(source_control, "VISIBILITY_TIMEOUT_S", 0.05)
    elif how == "none":
        scm.visibility[PRIMARY] = None
    else:
        monkeypatch.delattr(type(scm), "repo_visibility")
    await _open(setup)
    (pr,) = scm.prs.values()
    _holds_nothing_private(pr.body)
    assert "SENTINEL-NOTES" in pr.body


async def test_a_private_repository_gets_exactly_todays_body_and_one_extra_call(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _scene(setup)
    scm = setup.adapters.scm
    scm.visibility[PRIMARY] = "private"
    await _open(setup)
    (pr,) = scm.prs.values()
    assert pr.body == await _full_body(setup)
    assert "SENTINEL-SPEC" in pr.body and "SENTINEL-SNAPSHOT" not in pr.body
    assert scm.visibility_calls == [PRIMARY], "the visibility is read once, and is the only extra call"


async def test_the_project_may_choose_the_full_body(setup: Fixture) -> None:
    await _scene(setup, setting="full")
    await _open(setup)
    (pr,) = setup.adapters.scm.prs.values()
    assert pr.body == await _full_body(setup)


@pytest.mark.parametrize("setting", [None, "short", "full"])
@pytest.mark.parametrize("visibility", ["public", None])
async def test_a_marked_work_item_is_withheld_in_public_whatever_the_project_chose(
    setup: Fixture, setting: str | None, visibility: str | None
) -> None:
    from tranibor_core.restricted import WITHHELD

    await _scene(setup, setting=setting, withhold=True)
    setup.adapters.scm.visibility[PRIMARY] = visibility
    await _open(setup)
    (pr,) = setup.adapters.scm.prs.values()
    assert WITHHELD in pr.body and "SENTINEL-NOTES" not in pr.body
    _holds_nothing_private(pr.body)


async def test_the_mark_alone_changes_nothing_for_a_private_repository(setup: Fixture) -> None:
    await _scene(setup, withhold=True)
    setup.adapters.scm.visibility[PRIMARY] = "private"
    await _open(setup)
    (pr,) = setup.adapters.scm.prs.values()
    assert pr.body == await _full_body(setup)


async def test_a_restricted_work_item_is_withheld_on_a_private_repository_too(setup: Fixture) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_core.restricted import WITHHELD

    await _scene(setup)
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.restricted_knowledge = ["hr"]
    setup.adapters.scm.visibility[PRIMARY] = "private"
    await _open(setup)
    (pr,) = setup.adapters.scm.prs.values()
    assert WITHHELD in pr.body
    _holds_nothing_private(pr.body)


# ───────────────────────── a change set of three ─────────────────────────


async def test_each_member_gets_the_body_its_repository_allows(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _scene(setup, several=True)
    scm = setup.adapters.scm
    scm.visibility[CLIENT] = "private"  # the primary stays public, `tools` is unreadable
    scm.visibility[TOOLS] = None
    sent = _sent(scm, monkeypatch)

    await _open(setup)

    full = await _full_body(setup)
    primary, client, tools = _pr(scm, PRIMARY), _pr(scm, CLIENT), _pr(scm, TOOLS)
    assert client.body.startswith(full), "the private member's body is today's, then its change set"
    for public in (primary, tools):
        _holds_nothing_private(public.body)
    assert "`client`" in client.body and "`billing-api`" in client.body and "`tools`" in client.body
    for public, other in ((primary, tools), (tools, primary)):
        assert other.ref.url in public.body
        assert client.ref.url not in public.body and "client" not in public.body.split("## Change set")[1]
    # One open and one update per member; the open carries the final body, the update adds the links.
    assert sorted((call, repo) for call, repo, _ in sent) == sorted(
        [(call, repo) for repo in (PRIMARY, CLIENT, TOOLS) for call in ("open_pr", "update_pr")]
    )
    opens = {repo: body for call, repo, body in sent if call == "open_pr"}
    updates = {repo: body for call, repo, body in sent if call == "update_pr"}
    for repo, opened in opens.items():
        assert updates[repo].startswith(opened) and updates[repo] != opened
    for repo in (PRIMARY, TOOLS):
        assert all(sentinel not in opens[repo] for sentinel in PRIVATE_ONLY), (
            "no full body is ever overwritten"
        )
    assert sorted(scm.visibility_calls) == sorted([PRIMARY, CLIENT, TOOLS]), "once per member"


# ───────────────────────── a replay ─────────────────────────


async def test_a_replay_writes_the_same_bodies_and_opens_nothing_twice(setup: Fixture) -> None:
    await _scene(setup, several=True)
    scm = setup.adapters.scm
    scm.visibility[CLIENT] = "private"
    await _open(setup)
    before = {key: pr.body for key, pr in scm.prs.items()}
    await _open(setup)
    assert {key: pr.body for key, pr in scm.prs.items()} == before
    assert len(scm.prs) == 3


async def test_a_replay_after_the_repository_turned_public_rewrites_the_body_short(setup: Fixture) -> None:
    await _scene(setup)
    scm = setup.adapters.scm
    scm.visibility[PRIMARY] = "private"
    await _open(setup)
    (pr,) = scm.prs.values()
    assert "SENTINEL-SPEC" in pr.body
    scm.visibility[PRIMARY] = "public"
    await _open(setup)
    assert len(scm.prs) == 1
    _holds_nothing_private(pr.body)
    assert "SENTINEL-NOTES" in pr.body


async def test_a_member_merged_before_is_not_listed_in_a_public_body_it_does_not_share(
    setup: Fixture,
) -> None:
    """A private member merged on the forge is still private: it stays out of the public bodies."""
    await _scene(setup, several=True)
    scm = setup.adapters.scm
    scm.visibility[CLIENT] = "private"
    await _open(setup)
    scm.merge(_pr(scm, CLIENT).ref)
    await _open(setup)
    assert "client" not in _pr(scm, PRIMARY).body.split("## Change set")[1]
    assert "`billing-api`" in _pr(scm, TOOLS).body.split("## Change set")[1]
