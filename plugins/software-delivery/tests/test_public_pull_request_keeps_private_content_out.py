"""A change set never carries private content into a public pull request (TRANIBOR-1).

The scene's project holds its primary, `billing-api`, a second repository it may push to, `client`, and a
read-only `handbook`. The fake forge answers each repository's visibility as the test scripts it (private
when it does not). A member that anyone may read (public, or unknown) while another member is not known
public gets only the tracker key as its title and a body of the key, the withheld notice and the console
link, with no cross-links, from the very call that opens the pull request. A member known private keeps the
documents. Where anyone may read it and nothing else is at stake (a set of one, a set public throughout) the
pull request has its title and a summary, never the documents (#4087). A description that somebody else
wrote stays.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from tranibor_contracts.delivery import RepoConfig
from tranibor_testkit.orchestrator import *  # noqa: F403 - the fixtures, by name
from tranibor_testkit.orchestrator import Fixture

pytestmark = pytest.mark.asyncio

PRIMARY = "northwind/billing-api"
CLIENT = "northwind/client"
HANDBOOK = "northwind/handbook"
BRANCH = f"{RepoConfig.model_fields['branch_prefix'].default}123"
KEY = "acme-ops#123"
SECRET = "SECRET-SPEC"
DOCUMENTS = {"spec_markdown": f"{SECRET}: the billing-api ledger changes"}
CLIENT_MEMBER = {"name": "client", "url": "https://github.com/northwind/client.git", "default_branch": "main"}
HANDBOOK_MEMBER = {
    "name": "handbook",
    "url": "https://github.com/northwind/handbook.git",
    "default_branch": "main",
    "access": "read",
}
BOTH = [CLIENT_MEMBER, HANDBOOK_MEMBER]


async def _scene(
    setup: Fixture, members: list[dict[str, Any]] | None = None, *, marked: bool = False
) -> None:
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        delivery = dict(project.config["delivery"])
        delivery["repositories"] = BOTH if members is None else members
        project.config = {**project.config, "delivery": delivery}
        item.documents = dict(DOCUMENTS)
        item.tracker_key = KEY  # a key that names no repository
        if marked:
            item.restricted_knowledge = ["secret-base"]
    setup.adapters.scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1)])


def _ids(setup: Fixture) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id}


def _visible(scm: Any, **answers: Any) -> None:
    """`primary`, `client`, `handbook`: a visibility, or an exception the forge raises."""
    slugs = {"primary": PRIMARY, "client": CLIENT, "handbook": HANDBOOK}
    for name, answer in answers.items():
        scm.visibilities[slugs[name]] = answer


def _pr(scm: Any, repo: str) -> Any:
    (found,) = [pr for pr in scm.prs.values() if pr.ref.repo == repo]
    return found


def _published(scm: Any, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str]]:
    """Every (repository, title, body) the forge was handed, by `open_pr` and by `update_pr`."""
    seen: list[tuple[str, str, str]] = []
    open_pr, update_pr = scm.open_pr, scm.update_pr

    async def opened(repo: str, head: str, base: str, title: str, body: str, draft: bool) -> Any:
        seen.append((repo, title, body))
        return await open_pr(repo, head, base, title, body, draft)

    async def updated(ref: Any, body: str | None, draft: bool | None) -> None:
        seen.append((ref.repo, "", body or ""))
        await update_pr(ref, body, draft)

    monkeypatch.setattr(scm, "open_pr", opened)
    monkeypatch.setattr(scm, "update_pr", updated)
    return seen


def _says_nothing_private(title: str, body: str, *private: str) -> None:
    for word in (SECRET, "ledger", PRIMARY, "## Change set", *private):
        assert word not in title and word not in body, f"{word!r} reached a public pull request"


def _is_minimal(pr: Any) -> None:
    assert pr.title == KEY
    assert pr.body.startswith(f"Work item: {KEY}\n")
    assert "## Change set" not in pr.body and SECRET not in pr.body


def _is_today(pr: Any, title: str) -> None:
    assert pr.title == title
    assert SECRET in pr.body and "## Change set" in pr.body


def _is_short(pr: Any, title: str) -> None:
    """The title and a summary, never the documents (#4087)."""
    assert pr.title == title
    assert pr.body.startswith(f"Work item: {KEY}\n") and "/items/" in pr.body
    assert SECRET not in pr.body


async def _ran(setup: Fixture, *runs: tuple[str, str, str]) -> None:
    """The work item's runs so far, oldest first: `(role, status, summary)`."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        for n, (role, status, summary) in enumerate(runs):
            session.add(
                Run(
                    id=f"run-{n}",
                    work_item_id=setup.work_item_id,
                    project_id=setup.project_id,
                    stage_role=role,
                    status=status,
                    started_at=datetime(2027, 1, 1, 9, n, tzinfo=UTC),
                    result={"summary": summary},
                )
            )


async def _title(setup: Fixture) -> str:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        return str(item.title)


# ───────────────────────── the rule, case by case ─────────────────────────


async def test_a_public_pull_request_names_nothing_of_its_private_peer(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    _visible(scm, primary="private", client="public", handbook="private")
    seen = _published(scm, monkeypatch)

    await open_pull_request(_ids(setup))

    public, private = _pr(scm, CLIENT), _pr(scm, PRIMARY)
    _is_minimal(public)
    _says_nothing_private(public.title, public.body, private.ref.url, "handbook")
    assert "Tranibor" not in public.title
    assert SECRET in private.body and public.ref.url in private.body, "the private one keeps its full body"
    assert private.title == await _title(setup)
    # Nothing private was handed to the forge for the public member, by any call (`update_pr` may fail).
    for repo, title, body in seen:
        if repo == CLIENT:
            _says_nothing_private(title, body, private.ref.url, "handbook")


async def test_a_replay_writes_the_same_bodies_and_opens_no_second_pull_request(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    _visible(scm, primary="private", client="public")
    await open_pull_request(_ids(setup))
    before = {key: (pr.title, pr.body) for key, pr in scm.prs.items()}

    await open_pull_request(_ids(setup))

    assert {key: (pr.title, pr.body) for key, pr in scm.prs.items()} == before
    assert len(scm.prs) == 2


async def test_a_failing_update_publishes_nothing_private(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.errors import UpstreamError
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    _visible(scm, primary="private", client="public")

    async def refused(*_: Any, **__: Any) -> None:
        raise UpstreamError("scm", "502 from the forge")

    monkeypatch.setattr(scm, "update_pr", refused)
    with pytest.raises(UpstreamError):
        await open_pull_request(_ids(setup))

    _is_minimal(_pr(scm, CLIENT))


@pytest.mark.parametrize("failure", ["raises", "times_out", "no_call"])
async def test_an_unknown_member_next_to_a_private_one_is_minimal(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    from tranibor_software_delivery import source_control
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    monkeypatch.setattr(source_control, "VISIBILITY_TIMEOUT_S", 0.05)

    async def never() -> str:
        await asyncio.sleep(3600)
        return "public"

    if failure == "no_call":
        _visible(scm, primary="private", handbook="private")
        monkeypatch.setattr(
            source_control, "scm_for", _without_visibility_for(source_control.scm_for, CLIENT)
        )
    else:
        _visible(
            scm,
            primary="private",
            client=RuntimeError("forge down") if failure == "raises" else never,
            handbook="private",
        )

    await open_pull_request(_ids(setup))  # the activity completes

    _is_minimal(_pr(scm, CLIENT))
    assert SECRET in _pr(scm, PRIMARY).body, "the private member keeps its full body"


def _without_visibility_for(real: Any, repo_url_part: str) -> Any:
    """`scm_for`, but the adapter of `repo_url_part` answers nothing about visibility."""

    class Silent:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def __getattr__(self, name: str) -> Any:
            if name == "repo_visibility":
                raise AttributeError(name)
            return getattr(self._inner, name)

    async def scm_for(session: Any, bundle: Any, url: str) -> Any:
        found = await real(session, bundle, url)
        return Silent(found) if repo_url_part.rsplit("/", maxsplit=1)[-1] in url else found

    return scm_for


async def test_a_set_of_unknown_members_is_minimal_on_every_pull_request(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    boom = RuntimeError("forge down")
    _visible(scm, primary=boom, client=boom, handbook=boom)

    await open_pull_request(_ids(setup))

    _is_minimal(_pr(scm, PRIMARY))
    _is_minimal(_pr(scm, CLIENT))


async def test_an_unknown_member_next_to_a_public_one_keeps_its_title_and_links(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup, [CLIENT_MEMBER])
    scm = setup.adapters.scm
    _visible(scm, primary="public", client=RuntimeError("forge down"))

    await open_pull_request(_ids(setup))

    _is_minimal(_pr(scm, PRIMARY))  # its peer may be private
    _is_short(_pr(scm, CLIENT), await _title(setup))  # its only peer is public
    assert "## Change set" in _pr(scm, CLIENT).body


async def test_all_known_private_is_today(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    _visible(scm, primary="private", client="private", handbook="private")

    await open_pull_request(_ids(setup))

    title = await _title(setup)
    _is_today(_pr(scm, PRIMARY), title)
    _is_today(_pr(scm, CLIENT), title)


async def test_all_known_public_keeps_titles_and_links_without_the_documents(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    _visible(scm, primary="public", client="public", handbook="public")

    await open_pull_request(_ids(setup))

    title = await _title(setup)
    for repo in (PRIMARY, CLIENT):
        _is_short(_pr(scm, repo), title)
        assert "## Change set" in _pr(scm, repo).body


# ───────────────────────── one repository (#4087) ─────────────────────────


async def test_one_private_repository_is_as_before(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup, [])
    scm = setup.adapters.scm
    _visible(scm, primary="private")

    await open_pull_request(_ids(setup))

    (pr,) = scm.prs.values()
    assert pr.title == await _title(setup) and SECRET in pr.body and "## Change set" not in pr.body
    assert scm.visibility_asked == [PRIMARY]


@pytest.mark.parametrize("answer", ["public", "unknown", RuntimeError("forge down")])
async def test_one_repository_not_known_private_never_gets_the_documents(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch, answer: Any
) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup, [])
    await _ran(
        setup,
        ("plan", "succeeded", "Planned the ledger"),
        ("implement", "failed", "Stopped half way"),
        ("implement", "succeeded", "Deduct the credits from the total.\nA second line."),
        ("implement", "succeeded", "Reworded a comment."),
    )
    scm = setup.adapters.scm
    _visible(scm, primary=answer)
    seen = _published(scm, monkeypatch)

    await open_pull_request(_ids(setup))
    await open_pull_request(_ids(setup))  # the work item comes back to the step

    (pr,) = scm.prs.values()
    _is_short(pr, await _title(setup))
    assert "\n\nDeduct the credits from the total.\n\n" in pr.body
    for other in ("second line", "Reworded", "half way", "Planned"):
        assert other not in pr.body
    assert len(seen) == 4 and all(SECRET not in body for _, _, body in seen)


async def test_a_long_summary_is_cut_between_two_words(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import SUMMARY_LENGTH, open_pull_request

    await _scene(setup, [])
    await _ran(setup, ("implement", "succeeded", "credit " * 200))
    scm = setup.adapters.scm
    _visible(scm, primary="public")

    await open_pull_request(_ids(setup))

    (pr,) = scm.prs.values()
    summary = pr.body.splitlines()[2]
    assert len(summary) <= SUMMARY_LENGTH and summary.endswith("credit …")


@pytest.mark.parametrize("answer", ["public", "private"])
async def test_a_description_somebody_wrote_stays(setup: Fixture, answer: str) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup, [])
    scm = setup.adapters.scm
    _visible(scm, primary=answer)
    # A person opens the pull request of the branch before the platform gets there.
    await scm.open_pr(PRIMARY, BRANCH, "main", "fix: the credits", "Deducts them from the total.", True)

    await open_pull_request(_ids(setup))
    await open_pull_request(_ids(setup))

    (pr,) = scm.prs.values()
    assert (pr.title, pr.body) == ("fix: the credits", "Deducts them from the total.")
    assert pr.draft is False, "the rest of the step still applies"


async def test_a_description_rewritten_by_hand_stays_and_the_platform_s_is_refreshed(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup, [])
    scm = setup.adapters.scm
    _visible(scm, primary="private")
    await open_pull_request(_ids(setup))
    (pr,) = scm.prs.values()

    _visible(scm, primary="public")  # the repository was opened meanwhile
    await open_pull_request(_ids(setup))
    _is_short(pr, await _title(setup))

    pr.body = "Written again by a person."
    await open_pull_request(_ids(setup))
    assert pr.body == "Written again by a person."


async def test_an_empty_description_is_filled(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup, [])
    scm = setup.adapters.scm
    _visible(scm, primary="private")
    await scm.open_pr(PRIMARY, BRANCH, "main", "fix: the credits", "", False)

    await open_pull_request(_ids(setup))

    (pr,) = scm.prs.values()
    assert SECRET in pr.body


# ───────────────────────── every member counts ─────────────────────────


async def test_a_private_member_not_pushed_yet_still_protects_the_public_one(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    scm.delete_branch(PRIMARY, BRANCH)  # no pull request, no row for the private member
    _visible(scm, primary="private", client="public", handbook="private")

    await open_pull_request(_ids(setup))

    (public,) = scm.prs.values()
    _is_minimal(public)


async def test_a_merged_private_member_is_not_linked_from_the_public_pull_request(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    _visible(scm, primary="private", client="public", handbook="private")
    await open_pull_request(_ids(setup))
    scm.merge(_pr(scm, PRIMARY).ref)  # merged on the forge, no webhook

    await open_pull_request(_ids(setup))  # the public one is rewritten

    public = _pr(scm, CLIENT)
    _is_minimal(public)
    _says_nothing_private(public.title, public.body, _pr(scm, PRIMARY).ref.url)


async def test_two_private_members_and_a_public_one(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    members = [CLIENT_MEMBER, {**HANDBOOK_MEMBER, "access": "write"}]
    await _scene(setup, members)
    scm = setup.adapters.scm
    scm.set_diff(HANDBOOK, "main", BRANCH, [("guide.md", 1, 0)])
    _visible(scm, primary="private", client="public", handbook="private")

    await open_pull_request(_ids(setup))

    _is_minimal(_pr(scm, CLIENT))
    _says_nothing_private(_pr(scm, CLIENT).title, _pr(scm, CLIENT).body, "handbook")
    for repo in (PRIMARY, HANDBOOK):
        assert SECRET in _pr(scm, repo).body
        assert _pr(scm, CLIENT).ref.url in _pr(scm, repo).body, "a private member may name the public one"


async def test_a_marked_work_item_still_drops_the_links_of_an_exposed_member(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup, marked=True)
    scm = setup.adapters.scm
    _visible(scm, primary="private", client="public", handbook="private")

    await open_pull_request(_ids(setup))

    public = _pr(scm, CLIENT)
    assert "## Change set" not in public.body and SECRET not in public.body
    assert "## Change set" in _pr(scm, PRIMARY).body, "a private member keeps its links"
