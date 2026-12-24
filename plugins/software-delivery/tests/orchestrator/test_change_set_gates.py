# SPDX-License-Identifier: Apache-2.0
"""A work item's gates judge every pull request of its change set (S58-13, ADR 0275 §6).

The scene's project holds its primary, `billing-api`, a second repository it may push to, `client`, and a
read-only one, `handbook`. The work item changes `billing-api` and `client`: each gets its pull request
(S58-12). Its gates then read ONE set of facts for the whole change: the diff combined, each member's
paths prefixed with its name, so the scope and the size bounds hold over the whole change; the checks,
the review, the scans and the provenance the worst of the members', the verdict naming the member it
comes from. The judged commits are recorded per repository, and the verdicts marked on each pull request
at its own head. A project with one repository reads exactly the facts it read before.
"""

from __future__ import annotations

from typing import Any

import pytest
from tranibor_contracts.delivery import RepoConfig
from tranibor_testkit.orchestrator import Fixture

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
#: What the primary's branch holds (the fixture's diff), and what the client's does.
PRIMARY_FILES = ["src/orders/total.py", "tests/orders/test_total.py"]
CLIENT_FILES = [("src/api.ts", 4, 1)]
PR_GATES = [{"name": "ci_green"}, {"name": "review_approved"}]


def _ids(setup: Fixture, **extra: Any) -> dict[str, Any]:
    return {"project_id": setup.project_id, "work_item_id": setup.work_item_id, **extra}


async def _change_set(setup: Fixture, *, client: list[tuple[Any, ...]] | None = None) -> dict[str, Any]:
    """The project holds `client` and the read-only `handbook`; the work item's two pull requests open,
    one per changed member; the work item's paths are workspace-relative, as a scope of several writes
    them (ADR 0275 §3). Returns the pull requests by repository."""
    from tranibor_api.db.models import Project, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_software_delivery.source_control import open_pull_request

    async with session_scope() as session:
        project = await session.get(Project, setup.project_id)
        item = await session.get(WorkItem, setup.work_item_id)
        assert project is not None and item is not None
        delivery = dict(project.config["delivery"])
        delivery["repositories"] = MEMBERS
        project.config = {**project.config, "delivery": delivery}
        item.allowed_paths = ["billing-api/src/**", "billing-api/tests/**", "client/src/**"]
    scm = setup.adapters.scm
    scm.set_diff(CLIENT, "main", BRANCH, client or CLIENT_FILES)
    scm.set_diff(HANDBOOK, "main", BRANCH, [("guide.md", 1, 0)])  # read-only: never part of the change
    await open_pull_request(_ids(setup))
    found = {pr.ref.repo: pr.ref for pr in scm.prs.values()}
    assert sorted(found) == [PRIMARY, CLIENT], "one pull request per changed member, none for `handbook`"
    return found


def _verdicts(raw: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {v["name"]: v for v in raw}


async def _item(setup: Fixture) -> Any:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        return await session.get(WorkItem, setup.work_item_id)


# ───────────────────────── the pull requests' facts: the worst member's ─────────────────────────


async def test_a_red_ci_on_the_second_member_is_a_red_ci_naming_it(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates

    prs = await _change_set(setup)
    scm = setup.adapters.scm
    scm.set_checks(prs[PRIMARY], "success")
    scm.set_checks(prs[CLIENT], "failure")

    ci = _verdicts(await evaluate_gates(_ids(setup, gates=PR_GATES)))["ci_green"]

    assert not ci["passed"] and not ci["pending"], ci
    assert ci["detail"] == "CI failure in `client`"


async def test_a_pending_ci_on_the_second_member_keeps_the_change_pending(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates

    prs = await _change_set(setup)
    scm = setup.adapters.scm
    scm.set_checks(prs[PRIMARY], "success")  # the lead alone is green

    ci = _verdicts(await evaluate_gates(_ids(setup, gates=PR_GATES)))["ci_green"]

    assert ci["pending"] and not ci["passed"], ci
    assert ci["detail"] == "no check of the project's CI on the pull request yet in `client`"


async def test_a_review_approved_on_one_member_only_is_not_approved(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates

    prs = await _change_set(setup)
    scm = setup.adapters.scm
    scm.submit_review(prs[PRIMARY], "augustin", "approved")

    review = _verdicts(await evaluate_gates(_ids(setup, gates=PR_GATES)))["review_approved"]
    assert not review["passed"] and review["pending"], review
    assert review["detail"] == "review pending in `client`"

    scm.submit_review(prs[CLIENT], "augustin", "changes_requested")
    review = _verdicts(await evaluate_gates(_ids(setup, gates=PR_GATES)))["review_approved"]
    assert not review["passed"] and not review["pending"], review
    assert review["detail"] == "review changes_requested in `client`"

    scm.submit_review(prs[CLIENT], "augustin", "approved")
    review = _verdicts(await evaluate_gates(_ids(setup, gates=PR_GATES)))["review_approved"]
    assert review["passed"] and review["detail"] == "review approved"


async def test_the_scans_and_the_provenance_are_the_worst_member_s(setup: Fixture) -> None:
    from tranibor_core.domain import CheckRun
    from tranibor_orchestrator.activities.gates import evaluate_gates

    prs = await _change_set(setup)
    scm = setup.adapters.scm
    scm.set_checks(prs[PRIMARY], "success")
    scm.set_checks(prs[CLIENT], "success")
    scm.prs[(CLIENT, prs[CLIENT].number)].checks[2] = CheckRun(
        name="trivy", status="completed", conclusion="failure"
    )
    for repo, conclusion in ((PRIMARY, "success"), (CLIENT, "failure")):
        scm.prs[(repo, prs[repo].number)].checks.append(
            CheckRun(name="slsa-provenance", status="completed", conclusion=conclusion)
        )

    verdicts = _verdicts(
        await evaluate_gates(_ids(setup, gates=[{"name": "scans_ok"}, {"name": "provenance_signed"}]))
    )

    assert not verdicts["scans_ok"]["passed"], verdicts
    assert verdicts["scans_ok"]["detail"] == "failed: trivy in `client`"
    assert not verdicts["provenance_signed"]["passed"]
    assert verdicts["provenance_signed"]["detail"] == "not signed in `client`"


async def test_every_member_is_read_again_on_each_evaluation(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wait for an asynchronous guarantee re-evaluates the gates on a timer, so it survives a missed
    event (`_await_async_gates`): each evaluation reads every member's pull request, and the change turns
    green when the last member does."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    prs = await _change_set(setup)
    scm = setup.adapters.scm
    read: list[str] = []
    get_pr = scm.get_pr

    async def counted(ref: Any) -> Any:
        read.append(ref.repo)
        return await get_pr(ref)

    monkeypatch.setattr(scm, "get_pr", counted)
    scm.set_checks(prs[PRIMARY], "success")

    first = _verdicts(await evaluate_gates(_ids(setup, gates=[{"name": "ci_green"}])))["ci_green"]
    assert first["pending"] and read == [PRIMARY, CLIENT]

    scm.set_checks(prs[CLIENT], "success")  # its event never arrived: the next poll finds it
    again = _verdicts(await evaluate_gates(_ids(setup, gates=[{"name": "ci_green"}])))["ci_green"]
    assert again["passed"] and again["detail"] == "CI success"
    assert read == [PRIMARY, CLIENT, PRIMARY, CLIENT]


# ───────────────────────── the diff: one change, prefixed ─────────────────────────


async def test_a_file_out_of_scope_in_the_second_member_fails_the_scope(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates

    await _change_set(setup, client=[("src/api.ts", 4, 1), ("deploy/prod.yaml", 1, 1)])

    scope = _verdicts(await evaluate_gates(_ids(setup, gates=[{"name": "scope_respected"}])))[
        "scope_respected"
    ]

    assert not scope["passed"], scope
    assert scope["annotations"] == ["client/deploy/prod.yaml"]


async def test_a_run_s_scope_is_what_it_wrote_in_each_member(setup: Fixture) -> None:
    """The runner reports where the run began in each member (`start_commit:<name>`, S58-09): the scope a
    run is held to is what it wrote there, not what an earlier step left on the client's branch."""
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_testkit.orchestrator import stage_result

    await _change_set(setup, client=[("src/api.ts", 4, 1), ("deploy/prod.yaml", 1, 1)])
    scm = setup.adapters.scm
    scm.set_diff(PRIMARY, "p0", BRANCH, [("src/orders/total.py", 20, 4)])
    scm.set_diff(CLIENT, "c0", BRANCH, [("src/api.ts", 4, 1)])  # `deploy/prod.yaml` came before the run
    result = stage_result("implemented", artifacts={"branch": BRANCH, "commits": ["c0ffee"]})
    result.artifacts.reports.update(
        {"start_commit": "p0", "start_commit:billing-api": "p0", "start_commit:client": "c0"}
    )
    async with session_scope() as session:
        session.add(
            Run(
                id="run-scope",
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                status="succeeded",
                allowed_paths=["billing-api/src/**", "client/src/**"],
                result=result.model_dump(mode="json", by_alias=True),
            )
        )

    gates = [{"name": "scope_respected"}, {"name": "scope_respected", "params": {"over": "work_item"}}]
    on_run, on_item = await evaluate_gates(_ids(setup, run_id="run-scope", gates=gates))

    assert on_run["passed"] and on_run["detail"] == "within the allowed paths", on_run
    assert on_item["passed"], "the whole change holds only the forbidden paths without `paths`"
    widened = await evaluate_gates(
        _ids(
            setup,
            run_id="run-scope",
            gates=[{"name": "scope_respected", "params": {"over": "work_item", "paths": ["*/src/**"]}}],
        )
    )
    assert widened[0]["annotations"] == ["billing-api/tests/orders/test_total.py", "client/deploy/prod.yaml"]


async def test_a_colliding_record_in_the_second_member_fails_naming_it(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`adr_number_free`, written for one repository (`docs/adr/...`), runs in each member that adds a
    record, against THAT member's default branch, listed through its own adapter: a number taken in
    another repository is free, one taken in the same repository fails, naming it."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    await _change_set(setup, client=[("src/api.ts", 4, 1), ("docs/adr/0004-cache.md", 10, 0)])
    scm = setup.adapters.scm
    scm.files[(PRIMARY, "main")] = {"docs/adr/0004-other.md": "# taken in billing-api"}
    listed: list[tuple[str, str, str]] = []
    list_files = scm.list_files

    async def recorded(repo: str, ref: str, directory: str) -> list[str]:
        listed.append((repo, ref, directory))
        return await list_files(repo, ref, directory)

    monkeypatch.setattr(scm, "list_files", recorded)
    gates = [{"name": "adr_number_free"}]

    free = (await evaluate_gates(_ids(setup, gates=gates)))[0]
    assert free["passed"], free
    assert listed == [(CLIENT, "main", "docs/adr")], "only the member that adds a record, in its own folder"

    scm.files[(CLIENT, "main")] = {"docs/adr/0004-old.md": "# taken in client"}
    taken = (await evaluate_gates(_ids(setup, gates=gates)))[0]
    assert not taken["passed"], taken
    assert taken["annotations"] == ["client/docs/adr/0004-cache.md"]
    assert taken["detail"] == (
        "client/docs/adr/0004-cache.md: number 0004 is already taken on the default branch of `client` by "
        "docs/adr/0004-old.md — renumber it (next free number in `client`: 0005)"
    )


async def test_a_documentation_pattern_for_one_repository_holds_in_each_member(setup: Fixture) -> None:
    """`docs_updated` declared with `docs/**`, as a workflow written for one repository says it: the
    client's `docs/x.md` updates the change's documentation."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    await _change_set(setup, client=[("src/api.ts", 4, 1), ("docs/x.md", 3, 0, "+# API\n+new call\n")])
    gates = [{"name": "docs_updated", "params": {"docs": ["docs/**"]}}]

    verdict = (await evaluate_gates(_ids(setup, gates=gates)))[0]

    assert verdict["passed"], verdict
    assert verdict["detail"] == "1 documentation file(s) updated: client/docs/x.md"


async def test_the_size_bound_holds_over_the_whole_change(setup: Fixture) -> None:
    """Three files in all: within a bound of two per repository, beyond it for the change."""
    from tranibor_orchestrator.activities.gates import evaluate_gates

    await _change_set(setup)
    gates = [{"name": "diff_size_max", "params": {"files": 2}}, {"name": "scope_respected"}]

    verdicts = _verdicts(await evaluate_gates(_ids(setup, gates=gates)))

    assert (
        verdicts["diff_size_max"]["detail"]
        == "3 files changed > 2 for size M "
        "(the workflow's declaration; the policy says 60 files / 3000 lines)"
        and not verdicts["diff_size_max"]["passed"]
    )
    assert verdicts["scope_respected"]["passed"], "every file is within its member's allowed paths"


# ───────────────────────── what is judged: each member's head ─────────────────────────


async def test_each_member_s_commit_is_judged_and_marked_on_its_own_pull_request(setup: Fixture) -> None:
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_orchestrator.activities.judged import judged_commit

    await _change_set(setup, client=[("src/api.ts", 4, 1), ("deploy/prod.yaml", 1, 1)])
    scm = setup.adapters.scm
    heads = {repo: await scm.head_of(repo, BRANCH) for repo in (PRIMARY, CLIENT)}
    assert heads[PRIMARY] != heads[CLIENT]

    await evaluate_gates(_ids(setup, gates=[{"name": "scope_respected"}]))

    item = await _item(setup)
    assert {repo: judged_commit(item, repo) for repo in (PRIMARY, CLIENT, HANDBOOK)} == {
        PRIMARY: heads[PRIMARY],
        CLIENT: heads[CLIENT],
        HANDBOOK: None,
    }
    marks = {
        (run["repo"], run["sha"], run["conclusion"], tuple(run["annotations"])) for run in scm.check_runs
    }
    assert ("northwind/billing-api", heads[PRIMARY], "failure", ()) in marks
    assert (CLIENT, heads[CLIENT], "failure", ("deploy/prod.yaml",)) in marks, "its own file, as it names it"
    assert {run["repo"] for run in scm.check_runs} == {PRIMARY, CLIENT}


async def test_a_judgment_without_facts_still_names_each_member_s_commit(setup: Fixture) -> None:
    """A merge transition whose gates are all the core's reads no delivery facts: the hook reads each
    member's head itself, and records it for the merge to name."""
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_orchestrator.activities.judged import judged_commits

    await _change_set(setup)
    scm = setup.adapters.scm
    heads = {repo: await scm.head_of(repo, BRANCH) for repo in (PRIMARY, CLIENT)}

    await evaluate_gates(_ids(setup, gates=[{"name": "flag_present", "params": {"flag": "x"}}]))

    assert judged_commits(await _item(setup)) == heads


# ───────────────────────── one repository: exactly as before ─────────────────────────


async def test_a_project_with_one_repository_reads_the_facts_it_read_before(
    setup: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The snapshot of a single repository's delivery facts, unchanged by ADR 0275: no `members`, no
    prefix, the pull request's own facts."""
    from tranibor_orchestrator.activities import gates as gate_activity
    from tranibor_orchestrator.activities.gates import evaluate_gates
    from tranibor_software_delivery.source_control import open_pull_request

    seen: list[dict[str, Any]] = []
    provide = gate_activity.provide_facts

    async def captured(*args: Any, **kwargs: Any) -> Any:
        facts = await provide(*args, **kwargs)
        seen.append(dict(facts["delivery"]))
        return facts

    monkeypatch.setattr(gate_activity, "provide_facts", captured)
    scm = setup.adapters.scm
    await open_pull_request(_ids(setup))
    ((_, pr),) = scm.prs.items()
    scm.set_checks(pr.ref, "success")
    scm.submit_review(pr.ref, "augustin", "approved")
    head = await scm.head_of(PRIMARY, BRANCH)
    gates = [
        {"name": "scope_respected"},
        {"name": "diff_size_max"},
        {"name": "no_secrets"},
        {"name": "ci_green"},
        {"name": "review_approved"},
        {"name": "scans_ok"},
        {"name": "provenance_signed"},
    ]

    verdicts = _verdicts(await evaluate_gates(_ids(setup, gates=gates)))

    assert seen == [
        {
            "diff_available": True,
            "changed_files": PRIMARY_FILES,
            "additions": 50,
            "deletions": 4,
            "run_changed_files": None,
            "allowed_paths": ["src/orders/**", "tests/orders/**"],
            "denied_paths": seen[0]["denied_paths"],
            "secrets_found": [],
            "added_text": {},
            "default_branch_files": None,
            "max_diff": seen[0]["max_diff"],
            "size": "M",
            "diff_exclude": seen[0]["diff_exclude"],
            "file_lines": {"src/orders/total.py": 24, "tests/orders/test_total.py": 30},
            "ci_status": "success",
            "project_ci": "success",
            "review_state": "approved",
            "scans": {"semgrep": "ok", "trivy": "ok", "gitleaks": "ok"},
            "signed": None,
            "branch_pushed": None,
            "head_sha": head,
            "repository": PRIMARY,
            "branch": BRANCH,
        }
    ]
    assert {name: (v["passed"], v["detail"]) for name, v in verdicts.items()} == {
        "scope_respected": (True, "within the allowed paths"),
        "diff_size_max": (True, "2 files ≤ 60 / 54 lines ≤ 3000 for size M (the policy's bound)"),
        "no_secrets": (True, "no secret detected"),
        "ci_green": (True, "CI success"),
        "review_approved": (True, "review approved"),
        "scans_ok": (True, "scans OK"),
        "provenance_signed": (
            False,
            "no provenance check on the pull request: add one to the CI (a check named `provenance`), "
            "or remove the `provenance_signed` guarantee from the workflow",
        ),
    }
    assert (await _item(setup)).documents["judged_commit"] == {
        "sha": head,
        "repository": PRIMARY,
        "branch": BRANCH,
        "state": "inbox",
    }
