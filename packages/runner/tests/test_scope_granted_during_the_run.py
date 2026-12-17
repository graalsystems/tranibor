"""A path granted during the run is writable for the rest of it (#3262).

A run started with two allowed files asked for `README.md`, and the API granted it (`GET /runs/{id}`
showed three paths). The agent wrote its README section, and the end-of-run scope check reverted it: the
runner judged the diff against the scope the run started with, and never widened its guard rails. The
`docs_updated` gate then saw no documentation updated.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
from tranibor_contracts import Permissions, StageInput
from tranibor_runner import run_dir
from tranibor_runner.client import InternalClient
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner, guard_rails
from tranibor_runner.workspace import Workspace

from .conftest import FakeInternalClient, agent_script
from .test_runner_flow import valid_result

API = "http://api.test/internal"


async def _execute(
    stage_input: StageInput, settings: Any, script: dict[str, Any], *, granted: list[str]
) -> tuple[Any, FakeInternalClient]:
    """The run, its API holding `granted` more than the run started with, as a grant during it leaves it."""
    agent_script(script, stage_input, settings.workspace)
    client = FakeInternalClient(stage_input)
    client.stage_input = stage_input.model_copy(
        update={"allowed_paths": [*stage_input.allowed_paths, *granted]}
    )
    runner = Runner(settings, client)  # type: ignore[arg-type]
    return await runner.execute(stage_input, client), client  # type: ignore[arg-type]


def _readme_by_the_shell(workspace: Path) -> dict[str, Any]:
    return {"turns": [{"unasked": [{"write": f"{workspace}/README.md"}], "result": valid_result()}]}


async def test_a_change_under_a_path_granted_during_the_run_is_kept(
    stage_input: StageInput, runner_settings: Any
) -> None:
    workspace = Path(runner_settings.workspace)

    outcome, client = await _execute(
        stage_input, runner_settings, _readme_by_the_shell(workspace), granted=["README.md"]
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    assert (workspace / "README.md").read_text(encoding="utf-8") == "unasked\n", "the granted change stays"
    assert not [e for e in client.events if e["type"] == "scope.reverted"]
    widened = [e["payload"] for e in client.events if e["type"] == "scope.widened"]
    assert widened == [{"paths": ["README.md"]}]


async def test_without_a_grant_the_same_change_is_reverted(
    stage_input: StageInput, runner_settings: Any
) -> None:
    """The control: what the grant changes, and nothing else."""
    workspace = Path(runner_settings.workspace)

    outcome, client = await _execute(
        stage_input, runner_settings, _readme_by_the_shell(workspace), granted=[]
    )

    assert outcome.exit_code is Exit.OK, outcome.detail
    reverted = [e["payload"]["paths"] for e in client.events if e["type"] == "scope.reverted"]
    assert reverted and "README.md" in reverted[0], reverted
    assert not [e for e in client.events if e["type"] == "scope.widened"]


def _granting(asked: list[dict[str, Any]]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        asked.append(body)
        if request.url.path.endswith("/scope-change"):
            return httpx.Response(
                200,
                json={"decision": "granted", "allowed_paths": body["paths"], "reason": "granted"},
            )
        verdict = "granted" if body["name"] == "docs/guide.md" else "pending"
        return httpx.Response(200, json={"decision": verdict, "reason": verdict, "expires": "run"})

    return httpx.MockTransport(handle)


async def test_a_grant_through_the_runs_client_is_writable_at_once(
    stage_input: StageInput, tmp_path: Path
) -> None:
    """The tools server shares the runner's client: a grant it receives widens the guard rails and the
    file the Claude Code hook reads at each write, before the run ends."""
    scope = list(stage_input.allowed_paths)
    workspace = Workspace(tmp_path)
    workspace.write_allowed_paths(scope)
    asked: list[dict[str, Any]] = []
    async with InternalClient(API, "r1", "tok", transport=_granting(asked)) as client:
        guards = guard_rails(client, stage_input, workspace, "")
        assert not guards.check_write("README.md").allowed

        await client.request_scope_change(["README.md"], "the section lives there")
        await client.request_capability("scope", "docs/guide.md", "the guide too")
        await client.request_capability("scope", "docs/other.md", "waits for a person")

    assert guards.check_write("README.md").allowed
    assert guards.check_write("docs/guide.md").allowed
    assert not guards.check_write("docs/other.md").allowed, "a pending request grants nothing"
    for directory in run_dir.DIRECTORIES:  # the former name too, for an agent on an older SDK
        hook_file = (tmp_path / directory / "allowed_paths.txt").read_text(encoding="utf-8").split()
        assert hook_file == [*scope, "README.md", "docs/guide.md"], directory


def test_widening_a_run_without_a_declared_scope_never_narrows_it() -> None:
    from tranibor_runner.guardrails import GuardRails

    rails = GuardRails(Permissions(write_paths=[]), [])
    assert rails.extend_scope(["README.md"]) == []
    assert rails.check_write("anything/else.py").allowed
