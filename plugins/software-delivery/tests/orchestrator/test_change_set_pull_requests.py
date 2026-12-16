# SPDX-License-Identifier: Apache-2.0
"""A work item's change set: one pull request per repository it changed (S58-12, ADR 0275 §5-6).

The scene's project holds its primary, `billing-api`, a second repository it may push to, `client`, and a
read-only one, `handbook` (`access: read`). A work item of that project changes all three (the default
`delivery.work_item_scope: all`): every member with a pushed branch gets its own pull request, recorded in
`change_requests` as soon as it opens, each body linking the others; the read-only member never gets one;
a retry opens none twice. A project with one repository asks the forge exactly what it asked before.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from tranibor_contracts.delivery import RepoConfig
from tranibor_testkit.orchestrator import Fixture, stage_result

pytestmark = pytest.mark.asyncio

PRIMARY = "northwind/billing-api"
CLIENT = "northwind/client"
HANDBOOK = "northwind/handbook"
BRANCH = f"{RepoConfig.model_fields['branch_prefix'].default}123"  # the default prefix
MEMBERS = [
    {"name": "client", "url": "https://github.com/northwind/client.git", "default_branch": "main"},
    {
        "name": "handbook",
        "url": "https://github.com/northwind/handbook.git",
        "default_branch": "main",
        "access": "read",
    },
]


async def _scene(setup: Fixture, *, documents: dict[str, Any] | None = None) -> None:
    """The project holds `client` and the read-only `handbook` beside its primary."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        delivery = dict(project.config["delivery"])
        delivery["repositories"] = MEMBERS
        project.config = {**project.config, "delivery": delivery}
        item.documents = dict(documents or {})


def _ids(setup: Fixture, **extra: Any) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id, **extra}


async def _item(setup: Fixture) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(WorkItem, setup.work_item_id)


async def _rows(setup: Fixture) -> list[Any]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set

    async with session_scope() as session:
        return await change_set(session, setup.work_item_id)


def _pr(scm: Any, repo: str) -> Any:
    (found,) = [pr for pr in scm.prs.values() if pr.ref.repo == repo]
    return found


def _calls(scm: Any, monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    """Every call the activity makes to the forge, in order, with what it names."""
    calls: list[tuple[Any, ...]] = []

    def spy(name: str, shape: Any) -> None:
        real = getattr(scm, name)

        async def recorded(*args: Any, **kwargs: Any) -> Any:
            calls.append((name, *shape(*args, **kwargs)))
            return await real(*args, **kwargs)

        monkeypatch.setattr(scm, name, recorded)

    spy("branch_exists", lambda repo, branch: (repo, branch))
    spy("open_pr", lambda repo, head, base, title, body, draft: (repo, head, base, title, body, draft))
    spy("update_pr", lambda ref, body, draft: (ref.repo, ref.number, body, draft))
    spy("request_review", lambda ref, reviewers: (ref.repo, ref.number, tuple(reviewers)))
    spy("ensure_branch", lambda repo, name, base: (repo, name, base))
    return calls


# ───────────────────────── two pull requests, cross-linked ─────────────────────────


async def test_each_pushed_member_gets_its_pull_request_and_each_links_the_other(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1)])
    scm.set_diff(HANDBOOK, "main", BRANCH, [("guide.md", 1, 0)])  # pushed by nobody it may trust

    answer = await open_pull_request(_ids(setup, reviewers=["augustin"]))

    primary, client = _pr(scm, PRIMARY), _pr(scm, CLIENT)
    assert [pr.ref.repo for pr in scm.prs.values()] == [PRIMARY, CLIENT], "the read-only member has none"
    assert (client.ref.head, client.ref.base) == (BRANCH, "main")
    for pr, other in ((primary, client), (client, primary)):
        assert "## Change set" in pr.body
        assert other.ref.url in pr.body, "each body links the other pull request"
        assert pr.body.count("(this pull request)") == 1
        assert pr.labels == ["review-requested"], "each pull request asks for its review"
    assert primary.body.index("`billing-api`") < primary.body.index("`client`"), "listed in the scope's order"
    item = await _item(setup)
    assert item.pr_url == primary.ref.url, "the lead is the primary's pull request"
    rows = await _rows(setup)
    assert [(r.repository, r.repo_path, r.branch, r.pr_url, r.pr_number, r.state) for r in rows] == [
        ("billing-api", PRIMARY, BRANCH, primary.ref.url, primary.ref.number, "open"),
        ("client", CLIENT, BRANCH, client.ref.url, client.ref.number, "open"),
    ]
    assert answer["pr_url"] == primary.ref.url and answer["number"] == primary.ref.number
    assert [entry["repository"] for entry in answer["change_set"]] == ["billing-api", "client"]


async def test_a_retry_opens_no_pull_request_twice_and_writes_the_same_bodies(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1)])
    await open_pull_request(_ids(setup))
    before = {key: pr.body for key, pr in scm.prs.items()}
    rows = [(r.id, r.repository, r.pr_number) for r in await _rows(setup)]
    assert len(before) == 2 and [r[1] for r in rows] == ["billing-api", "client"]

    await open_pull_request(_ids(setup))

    assert {key: pr.body for key, pr in scm.prs.items()} == before, "two pull requests, rewritten the same"
    assert [(r.id, r.repository, r.pr_number) for r in await _rows(setup)] == rows, "one row per member"


async def test_a_member_merged_on_the_forge_without_its_webhook_is_not_opened_again(setup: Fixture) -> None:
    """`client`'s pull request is merged on the forge and the webhook never arrives, so its row still says
    `open`. The re-run asks the forge, records the merge and opens no second pull request on the merged
    branch (review of #2923, ADR 0275 §7)."""
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1)])
    await open_pull_request(_ids(setup))
    client = _pr(scm, CLIENT)
    scm.merge(client.ref)  # on the forge: no webhook reaches the change set

    answer = await open_pull_request(_ids(setup))

    assert [pr.ref.repo for pr in scm.prs.values()] == [PRIMARY, CLIENT], "no second pull request"
    rows = await _rows(setup)
    assert [(r.repository, r.state) for r in rows] == [("billing-api", "open"), ("client", "merged")]
    assert rows[1].merged_sha == (await scm.get_pr(client.ref)).head_sha, "the commit merged is recorded"
    assert f"- `client` (merged): {client.ref.url}" in _pr(scm, PRIMARY).body, "the merged member is linked"
    assert answer["pr_url"] == _pr(scm, PRIMARY).ref.url


async def test_a_change_set_merged_whole_on_the_forge_is_not_a_no_branch_error(setup: Fixture) -> None:
    """Every member merged on the forge, no webhook: the re-run opens nothing, records both merges and
    answers the change set it found, not `no branch`."""
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1)])
    first = await open_pull_request(_ids(setup))
    for pr in list(scm.prs.values()):
        scm.merge(pr.ref)

    answer = await open_pull_request(_ids(setup))

    assert len(scm.prs) == 2
    assert [r.state for r in await _rows(setup)] == ["merged", "merged"]
    assert answer["pr_url"] == first["pr_url"] and answer["number"] == first["number"]


async def test_a_row_is_committed_as_soon_as_its_pull_request_opens(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second pull request fails to open: the first one's row is already committed, so a retry finds
    it, and the work item is not left with a pull request nobody recorded (ADR 0008)."""
    from tranibor_adapters.errors import UpstreamError
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1)])
    real = scm.open_pr

    async def flaky(repo: str, *args: Any, **kwargs: Any) -> Any:
        if repo == CLIENT:
            raise UpstreamError("scm", "502 from the forge")
        return await real(repo, *args, **kwargs)

    monkeypatch.setattr(scm, "open_pr", flaky)
    with pytest.raises(UpstreamError):
        await open_pull_request(_ids(setup))
    assert [r.repository for r in await _rows(setup)] == ["billing-api"]

    monkeypatch.setattr(scm, "open_pr", real)
    await open_pull_request(_ids(setup))
    assert [r.repository for r in await _rows(setup)] == ["billing-api", "client"]
    assert len(scm.prs) == 2


async def test_without_the_primary_the_lead_is_the_first_pull_request_opened(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import open_pull_request

    await _scene(setup)
    scm = setup.adapters.scm
    scm.delete_branch(PRIMARY, BRANCH)  # the change touched the client alone
    scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1)])

    answer = await open_pull_request(_ids(setup))

    client = _pr(scm, CLIENT)
    assert len(scm.prs) == 1 and "## Change set" not in client.body, "a change set of one links nothing"
    assert (await _item(setup)).pr_url == client.ref.url == answer["pr_url"]


async def test_the_branches_a_stage_recorded_decide_which_members_are_proposed(setup: Fixture) -> None:
    """`documents.repositories` (S58-11) names the members a stage pushed to and their branches: a member
    whose branch exists but that no stage pushed to (a branch `ensure_branch` created) proposes nothing."""
    from tranibor_software_delivery.source_control import open_pull_request

    recorded = {"billing-api": {"branch": BRANCH, "head": "abc123"}, "client": {"branch": "feat/x"}}
    await _scene(setup, documents={"repositories": recorded})
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", "feat/x", [("src/api.ts", 4, 1)])
    await scm.ensure_branch(CLIENT, BRANCH, "main")

    await open_pull_request(_ids(setup))

    assert _pr(scm, CLIENT).ref.head == "feat/x"
    rows = await _rows(setup)
    assert [(r.repository, r.branch, r.head) for r in rows] == [
        ("billing-api", BRANCH, "abc123"),
        ("client", "feat/x", None),
    ]


async def test_no_branch_anywhere_is_today_s_no_branch(setup: Fixture) -> None:
    from temporalio.exceptions import ApplicationError
    from tranibor_software_delivery.source_control import NO_BRANCH, open_pull_request

    await _scene(setup)
    setup.adapters.scm.delete_branch(PRIMARY, BRANCH)
    with pytest.raises(ApplicationError) as refused:
        await open_pull_request(_ids(setup))
    assert refused.value.type == NO_BRANCH and refused.value.non_retryable
    assert "no branch: the implementation changed nothing" in str(refused.value)
    assert PRIMARY in str(refused.value) and CLIENT in str(refused.value)
    assert HANDBOOK not in str(refused.value), "a read-only member is never pushed to"
    assert setup.adapters.scm.prs == {} and await _rows(setup) == []


# ───────────────────────── one repository: exactly as before ─────────────────────────


async def test_a_project_with_one_repository_asks_the_forge_what_it_asked_before(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The snapshot of the calls a single repository's pull request makes, unchanged by ADR 0275."""
    from tranibor_software_delivery.source_control import ensure_branch, open_pull_request

    scm = setup.adapters.scm
    calls = _calls(scm, monkeypatch)

    assert await ensure_branch(_ids(setup)) == {"branch": BRANCH}
    answer = await open_pull_request(_ids(setup, reviewers=["augustin"]))

    (pr,) = scm.prs.values()
    item = await _item(setup)
    body = pr.body
    assert calls == [
        ("ensure_branch", PRIMARY, BRANCH, "main"),
        ("branch_exists", PRIMARY, BRANCH),
        ("open_pr", PRIMARY, BRANCH, "main", item.title, body, False),
        ("update_pr", PRIMARY, pr.ref.number, body, False),
        ("request_review", PRIMARY, pr.ref.number, ("augustin",)),
    ]
    assert body.startswith(f"Work item: {setup.tracker_key}") and "## Change set" not in body
    assert answer == {"pr_url": pr.ref.url, "number": pr.ref.number}
    assert item.pr_url == pr.ref.url and "repository_fixed" not in (item.documents or {})


# ───────────────────────── branch, diff, scope, per member ─────────────────────────


async def test_ensure_branch_creates_the_branch_in_every_member_it_may_push_to(setup: Fixture) -> None:
    from tranibor_software_delivery.source_control import ensure_branch

    await _scene(setup)
    scm = setup.adapters.scm
    assert await ensure_branch(_ids(setup)) == {
        "branch": BRANCH,
        "branches": {"billing-api": BRANCH, "client": BRANCH},
    }
    assert scm.branches[CLIENT] == {BRANCH: "main"} and HANDBOOK not in scm.branches
    assert (await _item(setup)).documents["repository_fixed"] == ["billing-api", "client", "handbook"]


async def test_the_diff_and_the_scope_of_several_repositories_are_one_prefixed_change(setup: Fixture) -> None:
    from tranibor_api.db.models import Run, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_software_delivery.source_control import check_scope_violations, collect_run_artifacts

    await _scene(setup)
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", BRANCH, [("src/api.ts", 4, 1), ("deploy/prod.yaml", 1, 1)])
    scm.set_diff(HANDBOOK, "main", BRANCH, [("guide.md", 1, 0)])  # read-only: never part of the change
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.allowed_paths = ["billing-api/src/**", "billing-api/tests/**", "client/src/**"]
        session.add(
            Run(
                id="run-several",
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                status="succeeded",
                result=stage_result().model_dump(mode="json", by_alias=True),
            )
        )

    assert await collect_run_artifacts(_ids(setup, run_id="run-several")) == {"files": 4}
    async with session_scope() as session:
        run = await session.get(Run, "run-several")
        assert run is not None
        listed = [f["path"] for f in json.loads(run.result["artifacts"]["reports"]["diff_files"])]
        assert run.result["evidence"]["facts"]["diff_lines"] == 24 + 30 + 5 + 2
    assert listed == [
        "billing-api/src/orders/total.py",
        "billing-api/tests/orders/test_total.py",
        "client/src/api.ts",
        "client/deploy/prod.yaml",
    ]
    assert await check_scope_violations(_ids(setup)) == ["client/deploy/prod.yaml"]


async def test_the_policy_s_denied_paths_hold_inside_every_member_of_a_scope(setup: Fixture) -> None:
    """The policy's denied paths are written from a repository's root (`.github/workflows/**`); in a
    scope of several the diff's paths carry the member's directory, and the deny still holds there: an
    allowed `client/**` never reopens `client/.github/workflows/` (ADR 0275 §6)."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_software_delivery.source_control import check_scope_violations

    await _scene(setup)
    setup.adapters.scm.set_diff(
        CLIENT, "main", BRANCH, [("src/api.ts", 4, 1), (".github/workflows/ci.yml", 1, 1)]
    )
    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.allowed_paths = ["billing-api/**", "client/**"]
    assert await check_scope_violations(_ids(setup)) == ["client/.github/workflows/ci.yml"]
