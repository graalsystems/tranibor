"""A stage receives every repository of its work item's scope (ADR 0275 §3, §8; S58-11).

A scope of ONE repository is today's stage input, byte for byte: a golden, read off the orchestrator
before S58-11 (`goldens/stage_input_single_repository.json`), pins the agent step and the job step of a
project with one repository, and of a work item that names one repository of a project that holds two.
A scope of several gets `delivery.repositories` (each member's name, URL, base, its own work branch,
its folder and its access), `delivery.repo` its lead member, and the run's network every member's
host; an owner its organisation did not claim refuses the stage before any budget is spent.

Not proved here: the runner cloning the members (S58-09's suite), the git token per owner (S58-10's), the
pull requests the recorded branches open (S58-12).
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
from typing import Any

import pytest
from temporalio.exceptions import ApplicationError
from tranibor_contracts.delivery import RepoConfig

from .conftest import Fixture
from .test_interpreter import _runs
from .test_several_repositories import DIAMCTL, PRIMARY_URL, _allow_only_pypi, _item, _plan, _scene

pytestmark = pytest.mark.asyncio

GOLDEN = Path(__file__).parent / "goldens" / "stage_input_single_repository.json"
#: `TRANIBOR_WRITE_GOLDEN=1` rewrites the golden from the code as it is: only ever on the code before a
#: change, never to make a failing comparison pass.
WRITE = os.environ.get("TRANIBOR_WRITE_GOLDEN") == "1"

#: The primary's work branch: the default prefix the project does not override, and the issue's number.
LEAD_BRANCH = f"{RepoConfig.model_fields['branch_prefix'].default}123"

LEDGER = {
    "name": "ledger",
    "url": "https://git.finance.example/northwind/ledger.git",
    "default_branch": "develop",
    "branch_prefix": "ledger/",
    "access": "read",
}


def _normalised(value: Any, setup: Fixture, run_id: str) -> Any:
    """`value` with what a scene draws at random (its ids, the run's) replaced by names."""
    text = json.dumps(value)
    for drawn, name in ((run_id, "<run>"), (setup.work_item_id, "<item>"), (setup.project_id, "<project>")):
        text = text.replace(drawn, name)
    normalised = json.loads(text)
    normalised.pop("trace_parent", None)  # derived from the run id
    return normalised


async def _in_english(setup: Fixture) -> None:
    """The scene's work item, titled in English: the golden holds the prompt that quotes it."""
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        item = await session.get(WorkItem, setup.work_item_id)
        assert item is not None
        item.title = "Credit notes are not deducted from the total"
        item.body_snapshot = "When an order carries a credit note, the total shown ignores the discount."


async def _stage_input(setup: Fixture, **plan: Any) -> Any:
    from tranibor_orchestrator.activities.stage import prepare_stage

    prepared = await prepare_stage({**_plan(setup), **plan})
    return _normalised(prepared["stage_input"], setup, str(prepared["run_id"]))


async def test_a_scope_of_one_is_today_s_stage_input_byte_for_byte(setup: Fixture) -> None:
    """Three scenes of one repository, agent and job steps: what S58-11 emits is what was emitted before."""
    await _scene(setup, repositories=[])
    await _allow_only_pypi(setup)
    await _in_english(setup)
    emitted = {"one repository, agent step": await _stage_input(setup)}
    emitted["one repository, job step"] = await _stage_input(
        setup, attempt=2, job={"command": ["make", "scan"]}
    )
    await _scene(setup, fields={"repository": "diamctl"})
    emitted["two repositories, the work item names one"] = await _stage_input(setup, attempt=3)
    written = json.dumps(emitted, indent=2) + "\n"  # in the order it is written, keys included
    if WRITE:
        assert SOFTWARE_DELIVERY, "the golden is written with the plugins, as the pull request's jobs run"
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(written, encoding="utf-8")
    assert written == _golden()


#: The golden's `diff` display is the `software-delivery` plugin's: the nightly's core-without-plugins job
#: leaves the plugin out (ADR 0181, round D), and the core alone declares no display of that name.
SOFTWARE_DELIVERY = importlib.util.find_spec("tranibor_software_delivery") is not None


def _golden() -> str:
    """The golden as this environment emits it: as written, or without the plugin's `diff` display."""
    text = GOLDEN.read_text(encoding="utf-8")
    if SOFTWARE_DELIVERY:
        return text
    scenes = json.loads(text)
    for scene in scenes.values():
        assert scene["transition"]["artifact_displays"].pop("diff")["type"] == "diff"
        # The bound `diff_size_max` holds is told only where the plugin judges it (ADR 0317).
        (scene.get("delivery") or {}).pop("diff_bound", None)
        # The step's gates are the plugin's: without it, none says anything of itself (#3252).
        scene["transition"].pop("gates", None)
        # Nor does the core know them: a guarantee it cannot name may read the code checks (ADR 0400).
        scene["transition"].pop("checks_unread", None)
    return json.dumps(scenes, indent=2) + "\n"


# ───────────────────────── a scope of several repositories ─────────────────────────


def _member(
    name: str, url: str, base: str, branch: str, access: str = "write", test: str | None = None
) -> dict[str, Any]:
    """A member as `delivery.repositories` writes it, in its fields' order; `commands` only when its
    repository declares one (#2915)."""
    return {
        "url": url,
        "base_branch": base,
        "work_branch": branch,
        "clone_depth": 50,
        "name": name,
        "access": access,
        "path": name,
        **({"commands": {"test": test, "lint": None, "typecheck": None}} if test else {}),
    }


THREE = [
    _member("billing-api", PRIMARY_URL, "main", LEAD_BRANCH, test="make test"),
    _member("diamctl", str(DIAMCTL["url"]), "trunk", "fix/123", test=str(DIAMCTL["test_command"])),
    _member("ledger", LEDGER["url"], "develop", "ledger/123", access="read"),
]


async def _bundle(setup: Fixture) -> Any:
    from tranibor_api.db.session import session_scope
    from tranibor_orchestrator.activities.base import project_bundle

    async with session_scope() as session:
        return await project_bundle(session, setup.project_id)


async def test_a_scope_of_several_clones_every_member_on_its_own_branch(setup: Fixture) -> None:
    await _scene(setup, repositories=[DIAMCTL, LEDGER])
    await _allow_only_pypi(setup)
    stage_input = await _stage_input(setup)
    delivery = stage_input["delivery"]
    assert delivery["repositories"] == THREE, (
        "name, URL, base, its own branch, its folder, its access and its own commands (#2915)"
    )
    member_only = ("name", "access", "path", "commands")
    assert delivery["repo"] == {k: v for k, v in THREE[0].items() if k not in member_only}, (
        "`repo` is the lead member, the primary"
    )
    assert delivery["commands"]["test"] == "make test", "the lead's commands"
    assert "commands" not in delivery["repositories"][2], "a member that declares none carries none"
    reachable = stage_input["permissions"]["allow_domains"]
    assert {"github.com", "git.acme.example", "git.finance.example"} <= set(reachable), (
        "every member's host is on the run's network (ADR 0275 §8)"
    )
    assert (await _item(setup)).documents["repository_fixed"] == ["billing-api", "diamctl", "ledger"]


async def test_a_job_step_clones_the_whole_scope_too(setup: Fixture) -> None:
    await _scene(setup, fields={"repository": ["diamctl", "ledger"]}, repositories=[DIAMCTL, LEDGER])
    await _allow_only_pypi(setup)
    stage_input = await _stage_input(setup, job={"command": ["make", "scan"]})
    assert stage_input["delivery"]["repositories"] == THREE[1:], "the primary is no member: diamctl leads"
    assert stage_input["delivery"]["repo"]["url"] == DIAMCTL["url"]
    assert stage_input["delivery"]["commands"]["test"] == "go test ./..."
    reachable = stage_input["permissions"]["allow_domains"]
    assert {"git.acme.example", "git.finance.example"} <= set(reachable)
    assert "github.com" not in reachable, "the primary is not in the scope: its host is not the run's"
    assert (await _item(setup)).documents["repository_fixed"] == ["diamctl", "ledger"]


async def test_an_agent_that_clones_nothing_gets_no_member(setup: Fixture) -> None:
    from tranibor_orchestrator.activities import stage
    from tranibor_orchestrator.activities.repositories import scope_of

    await _scene(setup, repositories=[DIAMCTL, LEDGER])
    bundle, item = await _bundle(setup), await _item(setup)
    section, repo = stage._scope_section(
        bundle,
        item,
        stage.StagePlan(**_plan(setup)),
        "none",
        scope_of(bundle, item),
        remote=False,
        hosted=None,
    )
    assert repo is None and section is not None and section.repositories is None
    assert section.commands.test == "make test", "the lead's commands still measure the step"
    assert "repository_fixed" not in (item.documents or {}), "nothing cloned, nothing fixed"


# ───────────────────────── an owner the organisation did not claim ─────────────────────────


@pytest.fixture
def unclaimed(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The API's check answers that `northwind` is not claimed; what it was asked is kept. Placement, the
    first step on the way to the money, fails the test if it is reached."""
    from tranibor_orchestrator.activities import job, stage

    asked: list[list[str]] = []

    async def owners(session: Any, org_id: str, urls: Any) -> list[str]:
        asked.append(list(urls))
        return ["northwind"] if len(asked[-1]) > 1 else []

    async def placed(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("placed, on the way to the budget: the owner was not refused first")

    for module in (stage, job):
        monkeypatch.setattr(module, "unclaimed_owners", owners, raising=False)  # S58-11 imports it
    monkeypatch.setattr(stage, "place_stage", placed)
    monkeypatch.setattr(job, "place_run", placed)
    monkeypatch.setattr(stage, "_reserved_budget", placed)
    return asked


@pytest.mark.parametrize("step", ["agent", "job"])
async def test_an_unclaimed_owner_is_refused_before_any_budget(
    setup: Fixture, unclaimed: list[list[str]], step: str
) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _scene(setup)
    plan = {**_plan(setup), **({"job": {"command": ["make", "scan"]}} if step == "job" else {})}
    with pytest.raises(ApplicationError) as refused:
        await prepare_stage(plan)
    assert refused.value.type == "RepositoryRefused" and refused.value.non_retryable
    assert "`northwind`" in str(refused.value)
    assert unclaimed == [[PRIMARY_URL, DIAMCTL["url"]]], "the scope's URLs, the lead's first"
    assert await _runs(setup) == 0, "no run row, no reservation"
    assert "repository_fixed" not in ((await _item(setup)).documents or {}), "nothing fixed"


async def test_a_scope_of_one_never_asks_for_its_owner(setup: Fixture, unclaimed: list[list[str]]) -> None:
    from tranibor_orchestrator.activities.stage import prepare_stage

    await _scene(setup, fields={"repository": "diamctl"})
    with pytest.raises(AssertionError, match="placed"):
        await prepare_stage(_plan(setup))  # it reaches placement: nothing refused it
    assert unclaimed == [], "a scope of one keeps today's way: one token, or none"


# ───────────────────────── what each member was pushed at ─────────────────────────


async def _recorded(setup: Fixture, run_id: str, delivery: dict[str, Any]) -> Any:
    from tranibor_api.db.models import Run
    from tranibor_api.db.session import session_scope
    from tranibor_contracts.stage import Artifacts
    from tranibor_orchestrator.activities.outcome import record_run_outcome

    from .conftest import stage_result

    async with session_scope() as session:
        session.add(
            Run(
                id=run_id,
                work_item_id=setup.work_item_id,
                project_id=setup.project_id,
                stage_role="implement",
                status="running",
                stage_input={"transition": {"outputs": []}},
            )
        )
    result = stage_result(artifacts=Artifacts.model_validate({"delivery": delivery}))
    payload = {"project_id": setup.project_id, "run_id": run_id}
    await record_run_outcome({**payload, "result": result.model_dump(mode="json", by_alias=True)})
    return (await _item(setup)).documents or {}


async def test_the_outcome_records_each_member_s_branch_and_head(setup: Fixture) -> None:
    from tranibor_core.domain import REPOSITORIES_DOCUMENT

    await _scene(setup)
    both = {
        "branch": LEAD_BRANCH,
        "commits": ["a1"],
        "repositories": [
            {"name": "billing-api", "branch": LEAD_BRANCH, "head": "a1"},
            {"name": "diamctl", "branch": "fix/123", "head": "b2"},
        ],
    }
    documents = await _recorded(setup, "run-both", both)
    assert documents[REPOSITORIES_DOCUMENT] == {
        "billing-api": {"branch": LEAD_BRANCH, "head": "a1"},
        "diamctl": {"branch": "fix/123", "head": "b2"},
    }
    # A later step pushes diamctl alone: the lead's entry stays, diamctl's moves.
    later = {"branch": "fix/123", "repositories": [{"name": "diamctl", "branch": "fix/123", "head": "c3"}]}
    documents = await _recorded(setup, "run-later", later)
    assert documents[REPOSITORIES_DOCUMENT] == {
        "billing-api": {"branch": LEAD_BRANCH, "head": "a1"},
        "diamctl": {"branch": "fix/123", "head": "c3"},
    }


async def test_a_scope_of_one_records_no_member(setup: Fixture) -> None:
    from tranibor_core.domain import REPOSITORIES_DOCUMENT

    await _scene(setup, repositories=[])
    documents = await _recorded(setup, "run-one", {"branch": LEAD_BRANCH, "commits": ["a1"]})
    assert REPOSITORIES_DOCUMENT not in documents, "its branch stays the result's, as before"


def test_a_step_may_name_a_scope_of_several_repositories() -> None:
    from tranibor_orchestrator.activities.repositories import adopted

    declared = ["repository"]
    assert adopted({"repository": ["diamctl", " ledger", "diamctl"]}, declared) == ["diamctl", "ledger"]
    assert adopted({"repository": ["diamctl", ""]}, declared) is None, "a blank name answers nothing"
    assert adopted({"repository": []}, declared) is None
    assert adopted({"repository": ["diamctl"]}, ["severity"]) is None
