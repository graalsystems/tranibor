"""A push that failed for good never gives a step that says "done" (TRANIBOR-23).

The step used to end `done` with "(push refused: ...)" in its summary and commits in `delivery` that never
left the pod; the next step then found nothing. It now ends `failed`, `push_failed`, with nothing listed as
delivered, for one repository and for a scope of several, whether the forge refused or the network cut
every try.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageResult, StageStatus
from tranibor_contracts.delivery import Repository, ScopeMember, StageDelivery
from tranibor_runner import workspace as workspace_module
from tranibor_runner.exits import Exit
from tranibor_runner.git_retry import FETCH_BASE_RETRY_DELAYS, GIT_RETRY_DELAYS
from tranibor_runner.runner import PUSH_FAILED, Runner
from tranibor_runner.workspace import CommandResult, Workspace, git_dir_for

from .conftest import FakeInternalClient, agent_script, loopback_ports, port_of, valid_result
from .test_multi_repository_workspace import _origin

CUT = "fatal: unable to access 'https://github.com/acme/api.git/': Failed to connect to proxy port 3128"
NON_FAST_FORWARD = " ! [rejected]        work -> work (non-fast-forward)\nerror: failed to push some refs"
TOKEN = "ghs_s3cret"  # gitleaks:allow
WORK_BRANCH = "feature/1-total"
NOTHING_LEFT = "nothing of this attempt is on the remote"
ORDERS = "def total(lines):\n    return 0\n"


class Pushes:
    """`run_command` where the pushes of the repository named `only` (every one when `None`) fail with
    `output`, the first `cuts` of them; every push is counted by the repository it came from."""

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        output: str,
        *,
        cuts: int = 999,
        only: str | None = None,
    ) -> None:
        self.output, self.cuts, self.only = output, cuts, only
        self.calls: dict[str, int] = {}
        self.real = workspace_module.run_command
        monkeypatch.setattr(workspace_module, "run_command", self._run)

    async def _run(self, command: Any, **kwargs: Any) -> CommandResult:
        if isinstance(command, list) and "push" in command:
            where = Path(command[command.index("--work-tree") + 1]).name
            self.calls[where] = seen = self.calls.get(where, 0) + 1
            if self.only in (None, where) and seen <= self.cuts:
                return CommandResult(128, "", self.output)
        return await self.real(command, **kwargs)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Workspace, "git_retry_delays", (0.0,) * len(GIT_RETRY_DELAYS))
    monkeypatch.setattr(Workspace, "base_retry_delays", (0.0,) * len(FETCH_BASE_RETRY_DELAYS))


def _remote_head(origin: Path, branch: str = WORK_BRANCH) -> str:
    found = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=origin,
        capture_output=True,
        text=True,
        check=False,
    )
    return found.stdout.strip()


# One repository ------------------------------------------------------------------------------------------


async def _run(stage_input: StageInput, settings: Any, **result: Any) -> tuple[Any, FakeInternalClient]:
    agent_script(
        {
            "turns": [
                {"writes": [{"path": "src/orders.py", "content": ORDERS}], "result": valid_result(**result)}
            ]
        },
        stage_input,
        settings.workspace,
    )
    client = FakeInternalClient(stage_input)
    client.git_token = TOKEN
    runner = Runner(settings, client)  # type: ignore[arg-type]
    runner.loopback_ports = loopback_ports(avoid=[port_of(settings.tools_url)])
    return await runner.execute(stage_input, client), client  # type: ignore[arg-type]


def _pushes(client: FakeInternalClient) -> list[dict[str, Any]]:
    return [event["payload"] for event in client.events if event["type"] == "git.push"]


@pytest.mark.parametrize(
    "output",
    [
        CUT,
        "error: RPC failed; HTTP 500 curl 22 The requested URL returned error: 503",
    ],
    ids=["cut", "rpc-503"],
)
async def test_a_push_the_network_cut_every_time_ends_the_step_failed(
    stage_input: StageInput,
    toy_repo: Path,
    runner_settings: Any,
    monkeypatch: pytest.MonkeyPatch,
    output: str,
) -> None:
    pushes = Pushes(monkeypatch, output)

    outcome, client = await _run(stage_input, runner_settings)

    result = outcome.result
    assert result is not None
    assert result.status is StageStatus.FAILED and result.reason == PUSH_FAILED
    assert NOTHING_LEFT in result.summary and "push refused" not in result.summary
    assert result.artifacts.delivery is not None
    assert result.artifacts.delivery.commits == [] and result.artifacts.delivery.branch
    assert pushes.calls == {"workspace": 1 + len(GIT_RETRY_DELAYS)}
    journaled = _pushes(client)
    assert [(p["ok"], p["retryable"]) for p in journaled] == [(False, True)]
    assert outcome.exit_code is Exit.OK, "the result carries the failure; the run itself ended"
    assert _remote_head(toy_repo) == "", "nothing reached the remote"
    assert client.results and client.results[0].status is StageStatus.FAILED


async def test_a_push_the_forge_refused_ends_the_step_failed_after_one_try(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pushes = Pushes(monkeypatch, NON_FAST_FORWARD)

    outcome, client = await _run(stage_input, runner_settings)

    result = outcome.result
    assert result is not None
    assert result.status is StageStatus.FAILED and result.reason == PUSH_FAILED
    assert NOTHING_LEFT in result.summary and "non-fast-forward" in result.summary
    assert pushes.calls == {"workspace": 1}
    assert [e for e in client.events if e["type"] == "git.retry"] == []


async def test_a_failed_push_keeps_the_reason_the_agent_already_gave(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A step that failed for its own reason keeps it: the push note is added to the summary, not over it."""
    Pushes(monkeypatch, NON_FAST_FORWARD)

    outcome, _ = await _run(stage_input, runner_settings, status="failed", reason="tests_failed")

    result = outcome.result
    assert result is not None
    assert result.status is StageStatus.FAILED and result.reason == "tests_failed"
    assert NOTHING_LEFT in result.summary


async def test_a_dry_run_pushes_nothing_and_changes_nothing(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    pushes = Pushes(monkeypatch, CUT)
    runner_settings.dry_run = True

    outcome, client = await _run(stage_input, runner_settings)

    result = outcome.result
    assert result is not None and result.status is StageStatus.DONE and result.reason is None
    assert pushes.calls == {} and _pushes(client) == []


async def test_what_a_failed_push_says_holds_no_token(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    Pushes(monkeypatch, f"{CUT} (Authorization: Basic {TOKEN})")

    outcome, client = await _run(stage_input, runner_settings)

    result = outcome.result
    assert result is not None and result.status is StageStatus.FAILED
    assert TOKEN not in result.summary
    assert TOKEN not in str([e["payload"] for e in client.events])


# A scope of several repositories -------------------------------------------------------------------------


@pytest.fixture
def origins(tmp_path: Path) -> dict[str, Path]:
    return {
        "api": _origin(tmp_path, "api", "def total(lines):\n    return sum(lines)\n"),
        "web": _origin(tmp_path, "web", "LABEL = 'total'\n"),
    }


def _member(name: str, origin: Path, *, access: str = "write") -> ScopeMember:
    return ScopeMember(
        name=name,
        path=name,
        access=access,  # type: ignore[arg-type]
        url=origin.as_uri(),
        base_branch="main",
        work_branch=WORK_BRANCH,
        clone_depth=10,
    )


def _scope(stage_input: StageInput, origins: dict[str, Path], *, web_access: str = "write") -> StageInput:
    api, web = _member("api", origins["api"]), _member("web", origins["web"], access=web_access)
    lead = Repository(url=api.url, base_branch="main", work_branch=WORK_BRANCH, clone_depth=10)
    assert stage_input.delivery is not None
    stage_input.delivery = StageDelivery(
        repo=lead, repositories=[api, web], commands=stage_input.delivery.commands
    )
    stage_input.allowed_paths = ["api/src/**", "web/src/**"]
    stage_input.permissions.write_paths = ["api/src/**", "web/src/**"]
    return stage_input


class _Journal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def record(self, type_: str, payload: dict[str, Any]) -> None:
        self.events.append((type_, payload))


async def _publish(
    stage_input: StageInput, settings: Any, origins: dict[str, Path], *, web_access: str = "write"
) -> StageResult:
    """Both members changed in their work tree, then published as a step's end does."""
    scoped = _scope(stage_input, origins, web_access=web_access)
    client = FakeInternalClient(scoped)
    runner = Runner(settings, client)  # type: ignore[arg-type]
    root = Path(settings.workspace)
    workspace = Workspace(root, git_dir=git_dir_for(root))
    await workspace.prepare(scoped, tokens=runner._member_tokens(scoped))
    base, start = await workspace.base_sha("main"), await workspace.head_sha()
    (root / "api" / "src" / "api.py").write_text("def total(lines):\n    return 2\n", encoding="utf-8")
    (root / "web" / "src" / "web.py").write_text("LABEL = 'grand total'\n", encoding="utf-8")
    result = StageResult.model_validate(valid_result())
    await runner._publish_scope(_Journal(), workspace, scoped, result, base, start)  # type: ignore[arg-type]
    return result


def _delivered(result: StageResult) -> list[str]:
    assert result.artifacts.delivery is not None
    return [member.name for member in result.artifacts.delivery.repositories or []]


async def test_a_member_cut_once_and_then_answered_is_pushed_and_the_step_is_done(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    pushes = Pushes(monkeypatch, CUT, cuts=1, only="web")

    result = await _publish(stage_input, runner_settings, origins)

    assert result.status is StageStatus.DONE and result.reason is None
    assert _remote_head(origins["api"]) and _remote_head(origins["web"])
    assert _delivered(result) == ["api", "web"]
    assert pushes.calls == {"api": 1, "web": 2}


async def test_a_member_the_forge_refused_fails_the_step_and_the_other_is_still_pushed(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    pushes = Pushes(monkeypatch, NON_FAST_FORWARD, only="web")

    result = await _publish(stage_input, runner_settings, origins)

    assert result.status is StageStatus.FAILED and result.reason == PUSH_FAILED
    assert "`web`" in result.summary and "`api`" not in result.summary and NOTHING_LEFT in result.summary
    assert _remote_head(origins["api"]) and _remote_head(origins["web"]) == ""
    assert _delivered(result) == ["api"]
    assert pushes.calls == {"api": 1, "web": 1}


async def test_a_member_the_network_cut_through_the_whole_schedule_fails_the_step(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    pushes = Pushes(monkeypatch, CUT, only="web")

    result = await _publish(stage_input, runner_settings, origins)

    assert result.status is StageStatus.FAILED and result.reason == PUSH_FAILED
    assert "`web`" in result.summary
    assert _remote_head(origins["api"]) and _remote_head(origins["web"]) == ""
    assert _delivered(result) == ["api"]
    assert pushes.calls == {"api": 1, "web": 1 + len(GIT_RETRY_DELAYS)}


async def test_a_lead_the_forge_refused_does_not_keep_the_next_member_from_being_pushed(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    Pushes(monkeypatch, NON_FAST_FORWARD, only="api")

    result = await _publish(stage_input, runner_settings, origins)

    assert result.status is StageStatus.FAILED and result.reason == PUSH_FAILED
    assert "`api`" in result.summary
    assert _remote_head(origins["api"]) == "" and _remote_head(origins["web"])
    assert _delivered(result) == ["web"]


async def test_a_read_only_change_and_a_failed_push_are_both_named_under_the_scope_reason(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    Pushes(monkeypatch, NON_FAST_FORWARD, only="api")

    result = await _publish(stage_input, runner_settings, origins, web_access="read")

    assert result.status is StageStatus.FAILED and result.reason == "scope"
    assert "web/src/web.py" in result.summary
    assert "`api`" in result.summary and NOTHING_LEFT in result.summary
