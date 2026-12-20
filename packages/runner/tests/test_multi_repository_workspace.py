"""A stage works in every repository of its scope (ADR 0275 §3-4, §8; S58-09).

A stage input whose `delivery.repositories` lists several repositories clones each into `<root>/<path>/`,
with its own git directory; the agent works at the root; the project's checks run in each member; allowed
and forbidden paths, and the diff, are written from the root; each `write` member with commits is pushed on
its own work branch, a `read` member never. Without `delivery.repositories`, the one repository is the root,
exactly as before: the last test pins the git commands of that layout.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput, StageResult, StageStatus
from tranibor_contracts.delivery import Commands, Repository, ScopeMember, StageDelivery
from tranibor_runner import run_dir
from tranibor_runner import workspace as workspace_module
from tranibor_runner.dod import run_checks
from tranibor_runner.exits import Exit
from tranibor_runner.runner import Runner
from tranibor_runner.workspace import Workspace, WorkspaceError, git_dir_for
from tranibor_tools_mcp.client import GitGrant

from .conftest import FakeInternalClient, agent_script, git, valid_result

WORK_BRANCH = "feature/1-total"


def _origin(tmp_path: Path, name: str, source: str) -> Path:
    """A bare origin holding a Makefile (`make test` fails while `BROKEN` exists) and `src/<name>.py`."""
    origin = tmp_path / f"{name}-origin.git"
    origin.mkdir()
    git("init", "--bare", "--initial-branch=main", cwd=origin)
    seed = tmp_path / f"{name}-seed"
    seed.mkdir()
    git("init", "--initial-branch=main", cwd=seed)
    git("config", "user.email", "seed@test", cwd=seed)
    git("config", "user.name", "seed", cwd=seed)
    (seed / "Makefile").write_text(
        "test:\n\t@test ! -f BROKEN && echo '2 passed, 0 failed' || (echo '1 failed, 1 passed'; exit 1)\n"
        "lint:\n\t@echo lint ok\n"
        "typecheck:\n\t@echo typecheck ok\n",
        encoding="utf-8",
    )
    (seed / "src").mkdir()
    (seed / "src" / f"{name}.py").write_text(source, encoding="utf-8")
    git("add", "-A", cwd=seed)
    git("commit", "-m", "init", cwd=seed)
    git("remote", "add", "origin", str(origin), cwd=seed)
    git("push", "-u", "origin", "main", cwd=seed)
    return origin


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
    """`stage_input` over the scope `api` (the lead) and `web`, each in its own directory."""
    api, web = _member("api", origins["api"]), _member("web", origins["web"], access=web_access)
    lead = Repository(url=api.url, base_branch="main", work_branch=WORK_BRANCH, clone_depth=10)
    assert stage_input.delivery is not None
    stage_input.delivery = StageDelivery(
        repo=lead, repositories=[api, web], commands=stage_input.delivery.commands
    )
    stage_input.allowed_paths = ["api/src/**", "web/src/**"]
    stage_input.permissions.write_paths = ["api/src/**", "web/src/**"]
    return stage_input


async def _execute(
    stage_input: StageInput, settings: Any, script: dict[str, Any], client: FakeInternalClient | None = None
) -> tuple[Any, FakeInternalClient]:
    agent_script(script, stage_input, settings.workspace)
    client = client or FakeInternalClient(stage_input)
    runner = Runner(settings, client)  # type: ignore[arg-type]
    outcome = await runner.execute(stage_input, client)  # type: ignore[arg-type]
    return outcome, client


def _branch_head(origin: Path, branch: str = WORK_BRANCH) -> str | None:
    found = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
        cwd=origin,
        capture_output=True,
        check=False,
        text=True,
    )
    return found.stdout.strip() or None


def _file_on(origin: Path, path: str, branch: str = WORK_BRANCH) -> str:
    return subprocess.run(
        ["git", "show", f"{branch}:{path}"], cwd=origin, capture_output=True, text=True, check=True
    ).stdout


def _pushes(client: FakeInternalClient) -> list[dict[str, Any]]:
    return [event["payload"] for event in client.events if event["type"] == "git.push"]


async def test_both_members_changed_are_both_pushed_and_named(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path]
) -> None:
    """Each member is cloned in its own directory; the agent writes in both from the root; both are
    committed and pushed on their work branch, and the result names both, branch and head."""
    outcome, client = await _execute(
        _scope(stage_input, origins),
        runner_settings,
        {
            "turns": [
                {
                    "writes": [
                        {
                            "path": "api/src/api.py",
                            "content": "def total(lines):\n    return sum(lines) - 1\n",
                        },
                        {"path": "web/src/web.py", "content": "LABEL = 'grand total'\n"},
                    ],
                    "result": valid_result(),
                }
            ]
        },
    )
    assert outcome.exit_code is Exit.OK, outcome.detail
    result = outcome.result
    assert result is not None and result.status is StageStatus.DONE, result
    root = Path(runner_settings.workspace)
    assert not (root / ".git").exists(), "the root is no repository"
    assert (root / "api" / ".git").is_dir() and (root / "web" / ".git").is_dir()

    assert [push["repository"] for push in _pushes(client)] == ["api", "web"]
    assert all(push["ok"] for push in _pushes(client))
    assert "sum(lines) - 1" in _file_on(origins["api"], "src/api.py")
    assert "grand total" in _file_on(origins["web"], "src/web.py")

    delivery = result.artifacts.delivery
    assert delivery is not None and delivery.repositories is not None
    assert [(m.name, m.branch, m.head) for m in delivery.repositories] == [
        ("api", WORK_BRANCH, _branch_head(origins["api"])),
        ("web", WORK_BRANCH, _branch_head(origins["web"])),
    ]
    assert delivery.branch == WORK_BRANCH and delivery.commits and delivery.commits[0].startswith("feat(1):")
    # The diff is the whole change, its paths written from the root; the checks ran in each member.
    facts = result.evidence.facts or {}
    assert facts["diff_files"] == 2 and facts["tests_passed"] is True and facts["tests_run"] == 4
    assert result.artifacts.reports["start_commit:api"] == result.artifacts.reports["start_commit"]
    assert "start_commit:web" in result.artifacts.reports
    task = (root / ".tranibor" / "task.md").read_text(encoding="utf-8")
    assert "## Repositories" in task and "- `web/`: `web`" in task


async def test_only_the_changed_member_is_pushed(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path]
) -> None:
    """A member the step did not change pushes nothing; the result names the one pushed, and its branch is
    the result's `branch`, since the lead pushed nothing."""
    outcome, client = await _execute(
        _scope(stage_input, origins),
        runner_settings,
        {
            "turns": [
                {
                    "writes": [{"path": "web/src/web.py", "content": "LABEL = 'sum'\n"}],
                    "result": valid_result(),
                }
            ]
        },
    )
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert [push["repository"] for push in _pushes(client)] == ["web"]
    assert _branch_head(origins["api"]) is None, "nothing pushed to the member left unchanged"
    delivery = outcome.result.artifacts.delivery if outcome.result else None
    assert delivery is not None and delivery.repositories is not None
    assert [m.name for m in delivery.repositories] == ["web"]
    assert delivery.branch == WORK_BRANCH and delivery.commits


async def test_the_checks_run_in_each_member(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path]
) -> None:
    """The project's checks run in each member's directory: one member's red test fails the step's checks,
    and the repair the agent is sent names that member and how to run its command from the root."""
    scoped = _scope(stage_input, origins)
    scoped.allowed_paths.append("web/BROKEN")
    scoped.permissions.write_paths.append("web/BROKEN")
    outcome, client = await _execute(
        scoped,
        runner_settings,
        {
            "turns": [
                {"writes": [{"path": "web/BROKEN", "content": "x\n"}], "result": valid_result()},
                {"result": valid_result()},
                {"result": valid_result()},
            ]
        },
    )
    retries = [e["payload"] for e in client.events if e["type"] == "dod.retry"]
    assert retries and retries[0]["failures"] == ["tests"]
    assert outcome.result is not None and outcome.result.evidence.value("tests_passed") is False
    assert (outcome.result.evidence.facts or {})["tests_failed"] == 1
    report = await run_checks(scoped, Path(runner_settings.workspace), members=["api", "web"])
    tests = report.get("tests")
    assert tests is not None and tests.command == "cd api && make test ; cd web && make test"
    assert tests.output.startswith("[web]\n1 failed"), "the failing member, named"
    assert "cd web && make test" in report.prompt_for_repair()


async def test_a_member_runs_the_commands_its_own_repository_declares(
    stage_input: StageInput, tmp_path: Path, origins: dict[str, Path]
) -> None:
    """#2915 (ADR 0275 §3): `web` declares its own test command, which runs in its directory instead of the
    stage's (the lead's); a command it does not declare is still the stage's, and `api`, which declares
    none, runs the stage's."""
    scoped = _scope(stage_input, origins)
    assert scoped.delivery is not None and scoped.delivery.repositories is not None
    scoped.delivery.commands = Commands(test="echo stage-test", lint="echo stage-lint", typecheck="-")
    api, web = scoped.delivery.repositories
    scoped.delivery.repositories = [api, web.model_copy(update={"commands": Commands(test="echo web-test")})]
    for member in ("api", "web"):
        (tmp_path / "root" / member).mkdir(parents=True)
    report = await run_checks(scoped, tmp_path / "root", members=["api", "web"])
    tests, lint = report.get("tests"), report.get("lint")
    assert tests is not None and tests.command == "cd api && echo stage-test ; cd web && echo web-test"
    assert lint is not None and lint.command == "cd api && echo stage-lint ; cd web && echo stage-lint"
    assert "web-test" in tests.output and tests.ok


def test_a_member_s_commands_are_left_out_of_the_input_when_it_declares_none(
    stage_input: StageInput, origins: dict[str, Path]
) -> None:
    """A member without commands is written as before #2915; one with commands carries them."""
    scoped = _scope(stage_input, origins)
    assert scoped.delivery is not None and scoped.delivery.repositories is not None
    api, web = scoped.delivery.repositories
    assert "commands" not in api.model_dump(mode="json")
    web = web.model_copy(update={"commands": Commands(test="make check")})
    assert web.model_dump(mode="json")["commands"] == {"test": "make check", "lint": None, "typecheck": None}
    assert StageDelivery(repo=scoped.delivery.repo, repositories=[api, web]).repositories is not None


async def test_a_read_member_is_never_changed_nor_pushed(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path]
) -> None:
    """A `read` member is cloned for the agent to read: its directory is a forbidden path, so the guard
    refuses a write there and the scope check reverts one that got through; it is never pushed, while the
    `write` member is."""
    stray = Path(runner_settings.workspace) / "web" / "src" / "web.py"
    outcome, client = await _execute(
        _scope(stage_input, origins, web_access="read"),
        runner_settings,
        {
            "turns": [
                {
                    "writes": [
                        {"path": "api/src/api.py", "content": "def total(lines):\n    return 0\n"},
                        {"path": "web/src/web.py", "content": "LABEL = 'asked'\n"},
                    ],
                    "unasked": [{"write": str(stray)}],
                    "result": valid_result(),
                },
                {"result": valid_result()},
            ]
        },
    )
    denials = [
        e["payload"]
        for e in client.events
        if e["type"] == "session/request_permission" and not e["payload"]["allowed"]
    ]
    assert any("web/src/web.py" in denial["target"] for denial in denials), denials
    reverted = [e["payload"] for e in client.events if e["type"] == "scope.reverted"]
    assert reverted and reverted[0]["paths"] == ["web/src/web.py"]
    assert stray.read_text(encoding="utf-8") == "LABEL = 'total'\n", "reverted"
    assert [push["repository"] for push in _pushes(client)] == ["api"]
    assert _branch_head(origins["web"]) is None, "a read member is never pushed"
    assert "return 0" in _file_on(origins["api"], "src/api.py"), "the write member is"
    delivery = outcome.result.artifacts.delivery if outcome.result else None
    assert delivery is not None and [m.name for m in delivery.repositories or []] == ["api"]
    task = (Path(runner_settings.workspace) / ".tranibor" / "task.md").read_text(encoding="utf-8")
    assert "- `web/`: `web` (read only" in task and "- `web/**`" in task


class _Journal:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    async def record(self, type_: str, payload: dict[str, Any]) -> None:
        self.events.append((type_, payload))


async def test_a_change_left_in_a_read_member_fails_the_step_and_is_not_pushed(
    stage_input: StageInput, runner_settings: Any, origins: dict[str, Path]
) -> None:
    """Whatever step left it (a job, a hosted agent: no scope check of the agent's turns), a change in a
    `read` member at publication is a scope violation: the step fails, saying which file, the member is
    not pushed, and the `write` member's work still is."""
    scoped = _scope(stage_input, origins, web_access="read")
    client = FakeInternalClient(scoped)
    runner = Runner(runner_settings, client)  # type: ignore[arg-type]
    root = Path(runner_settings.workspace)
    workspace = Workspace(root, git_dir=git_dir_for(root))
    await workspace.prepare(scoped, tokens=runner._member_tokens(scoped))
    base, start = await workspace.base_sha("main"), await workspace.head_sha()
    (root / "api" / "src" / "api.py").write_text("def total(lines):\n    return 2\n", encoding="utf-8")
    (root / "web" / "src" / "web.py").write_text("LABEL = 'left'\n", encoding="utf-8")
    result = StageResult.model_validate(valid_result())
    journal = _Journal()
    await runner._publish_scope(journal, workspace, scoped, result, base, start)  # type: ignore[arg-type]
    assert result.status is StageStatus.FAILED and result.reason == "scope"
    assert "web/src/web.py" in result.summary
    assert ("git.push", {"repository": "web", "ok": False, "refused": "read_only"}) in journal.events
    assert _branch_head(origins["web"]) is None
    assert "return 2" in _file_on(origins["api"], "src/api.py")
    assert result.artifacts.delivery is not None
    assert [m.name for m in result.artifacts.delivery.repositories or []] == ["api"]


async def test_a_member_no_grant_covers_fails_the_stage_before_any_clone(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A member reached over the network is cloned with its owner's grant only (ADR 0275 §8): a member no
    grant covers stops the stage before anything is fetched, naming it, never an unauthenticated clone."""
    ran: list[list[str]] = []
    real = workspace_module.run_command

    async def recording(command: Any, **kwargs: Any) -> Any:
        if isinstance(command, list):
            ran.append([str(part) for part in command])
        return await real(command, **kwargs)

    monkeypatch.setattr(workspace_module, "run_command", recording)
    scoped = _scope(stage_input, {"api": Path("/a"), "web": Path("/w")})
    assert scoped.delivery is not None and scoped.delivery.repositories is not None
    api, web = scoped.delivery.repositories
    api.url = "https://github.com/acme/api.git"
    web.url = "https://github.com/someone-else/web.git"
    assert scoped.delivery.repo is not None
    scoped.delivery.repo.url = api.url
    client = FakeInternalClient(scoped)
    client.git_grants = [GitGrant(owner="Acme", repositories=("acme/api",), token="tok-acme")]
    outcome, client = await _execute(scoped, runner_settings, {"turns": [{"result": valid_result()}]}, client)
    assert outcome.exit_code is Exit.CLONE_FAILED
    assert "`web` (someone-else/web)" in outcome.detail
    assert client.git_grants_calls == 1 and client.git_token_calls == 0
    failed = [e["payload"] for e in client.events if e["type"] == "run.failed"]
    assert failed and failed[0]["phase"] == "clone"
    assert not any("fetch" in command for command in ran), "nothing was fetched"


async def test_each_member_is_fetched_with_its_owner_s_grant(
    stage_input: StageInput, runner_settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The grant that names the member's repository (case aside) is the one its fetch and push carry."""
    scoped = _scope(stage_input, {"api": Path("/a"), "web": Path("/w")})
    assert scoped.delivery is not None and scoped.delivery.repositories is not None
    api, web = scoped.delivery.repositories
    api.url = "https://github.com/Acme/api.git"
    web.url = "https://github.com/globex/web"
    assert scoped.delivery.repo is not None
    scoped.delivery.repo.url = api.url
    client = FakeInternalClient(scoped)
    client.git_grants = [
        GitGrant(owner="globex", repositories=("globex/web",), token="tok-globex"),
        GitGrant(owner="acme", repositories=("acme/api",), token="tok-acme"),
    ]
    runner = Runner(runner_settings, client)  # type: ignore[arg-type]
    prepared: list[tuple[str, str | None]] = []

    async def recording(self: Workspace, repo: Repository, token: str | None) -> None:
        prepared.append((repo.url, token))

    monkeypatch.setattr(Workspace, "_prepare_repository", recording)
    await runner._ask_for_git_token(client, None, scoped)  # type: ignore[arg-type]
    workspace = Workspace(runner_settings.workspace, git_dir=git_dir_for(runner_settings.workspace))
    await workspace.prepare(scoped, tokens=runner._member_tokens(scoped))
    assert prepared == [(api.url, "tok-acme"), (web.url, "tok-globex")]
    assert runner.git_tokens == {"api": "tok-acme", "web": "tok-globex"}
    assert [member.name for member in workspace.members] == ["api", "web"] and workspace.lead == "api"


@pytest.mark.parametrize(
    "url",
    [
        "https://gitlab.acme.example/acme/api.git",  # another forge, a group of the same name
        "https://github.com.evil.example/acme/api.git",
        "https://www.github.com/acme/api.git",
        "https://user@github.com/acme/api.git",
        "http://github.com/acme/api.git",
        "git@github.com:acme/api.git",  # ssh: a header token means nothing there
        "https://github.com/acme/other.git",  # the owner's, but not a repository the grant names
    ],
)
async def test_a_grant_goes_only_to_the_github_repository_it_names_never_to_a_lookalike(
    stage_input: StageInput, runner_settings: Any, url: str
) -> None:
    """A grant is matched by the exact `owner/name` of an https github.com URL, never by its owner alone:
    a GitHub token must not travel to another host whose path starts with the same name (ADR 0275 §8)."""
    scoped = _scope(stage_input, {"api": Path("/a"), "web": Path("/w")})
    assert scoped.delivery is not None and scoped.delivery.repositories is not None
    api, web = scoped.delivery.repositories
    api.url = "https://github.com/acme/api.git"
    web.url = url
    assert scoped.delivery.repo is not None
    scoped.delivery.repo.url = api.url
    client = FakeInternalClient(scoped)
    client.git_grants = [GitGrant(owner="acme", repositories=("acme/api", "acme/web"), token="tok-acme")]
    runner = Runner(runner_settings, client)  # type: ignore[arg-type]
    await runner._ask_for_git_token(client, None, scoped)  # type: ignore[arg-type]
    with pytest.raises(WorkspaceError, match="no git token for `web`"):
        runner._member_tokens(scoped)


def test_the_policy_s_denied_paths_hold_inside_every_member(stage_input: StageInput) -> None:
    """The policy's denied paths are written from a repository's root; in a scope of several the agent
    writes under each member's directory, and the deny holds there too: the guard refuses
    `web/.github/workflows/ci.yml` (ADR 0275 §3)."""
    from tranibor_runner.scope import with_read_only_denied

    scoped = _scope(stage_input, {"api": Path("/a"), "web": Path("/w")}, web_access="read")
    scoped.permissions.deny_paths = [".github/workflows/**", "api/secrets/**"]
    denied = with_read_only_denied(scoped).permissions.deny_paths
    assert denied == [
        ".github/workflows/**",
        "api/secrets/**",
        "api/.github/workflows/**",
        "web/.github/workflows/**",
        "web/**",
    ], "a pattern already under a member is kept as it is"


async def test_a_scope_of_several_never_commits_at_the_root(tmp_path: Path) -> None:
    """The root of a scope of several repositories is no repository: a commit or a push asked of it is
    refused out loud, not run on a directory git does not know."""
    workspace = Workspace(tmp_path / "ws", git_dir=tmp_path / "git")
    workspace.members = [object()]  # type: ignore[list-item]
    with pytest.raises(WorkspaceError, match="member by member"):
        await workspace.commit("x")
    with pytest.raises(WorkspaceError, match="member by member"):
        await workspace.push("b")


# --- A scope of one: the root layout, unchanged ------------------------------------------------------

_SHA = re.compile(r"\b[0-9a-f]{40}\b")
_HARDENING = re.compile(r"^(core\.|diff\.|credential\.|filter\.)")


def _normalised(command: list[str], tmp_path: Path, settings: Any, branch: str) -> str:
    """A git command as the golden reads it: without the repository flags and the hardening `-c` every
    command carries; temporary paths, commit ids, the bot's identity, the work branch and the run directory's
    former name replaced by names."""
    words: list[str] = []
    skip = 0
    for index, word in enumerate(command[1:], start=1):
        if skip:
            skip -= 1
            continue
        if word in ("--git-dir", "--work-tree"):
            skip = 1
            continue
        if word == "-c" and index + 1 < len(command) and _HARDENING.match(command[index + 1]):
            skip = 1
            continue
        words.append(word)
    text = " ".join(words).replace(str(tmp_path), "<tmp>")
    text = text.replace(f"user.email {settings.git_user_email}", "user.email <email>")
    text = text.replace(f"user.name {settings.git_user_name}", "user.name <name>")
    text = text.replace(branch, "<branch>").replace(f"){run_dir.FORMER_DIRECTORY}/", ")<former>/")
    return _SHA.sub("<sha>", text)


#: The sweep of the repository's own `filter`/`diff` drivers that precedes each of the runner's git commands.
SWEEP = "config --list --name-only"


#: The git commands the runner ran for a scope of one before ADR 0275, the driver sweep aside (S58-09 pins
#: them, read off the runner before the change): clone at the root, one work branch, one commit, one push.
SINGLE_REPOSITORY_GIT = [
    "init --template= --initial-branch main",
    "config --unset core.worktree",
    "remote add origin <tmp>/origin",
    "rev-parse --show-toplevel",
    "config user.name <name>",
    "config user.email <email>",
    "config commit.gpgsign false",
    "config advice.detachedHead false",
    "fetch --depth 10 origin main",
    "branch -f main FETCH_HEAD",
    "ls-remote --heads origin <branch>",
    "checkout -B <branch> main",
    # The commit the tree starts from, recorded beside it for a run resumed in a new pod (ADR 0315 §8).
    "rev-parse --verify --quiet HEAD^{commit}",
    # The Git LFS files of the tree, read from its attributes (#3254); nothing fetched unless asked.
    "ls-files -z -- :(attr:filter=lfs)",
    "rev-parse --verify --quiet origin/main^{commit}",
    "rev-parse --verify HEAD^{commit}",
    # Which of the backend's files the repository tracks: one it does not is an earlier attempt's, written
    # again and excluded (ADR 0315 §8).
    "ls-files -z --cached -- :(top,literal).mcp.json",
    "diff --name-only <sha> HEAD",
    # Every untracked file, not its directory (#3262): the scope check's list of changed files.
    "status --porcelain --untracked-files=all",
    "status --porcelain",
    "add -A",
    "rev-parse --verify --quiet HEAD^{commit}",
    "reset -q HEAD -- :(top,literal).tranibor/task.md :(top,literal)<former>/task.md "
    ":(top,literal).tranibor/context.md :(top,literal)<former>/context.md "
    ":(top,literal).tranibor/allowed_paths.txt :(top,literal)<former>/allowed_paths.txt "
    ":(top,literal).tranibor/transcript.jsonl :(top,literal)<former>/transcript.jsonl "
    ":(top,literal).tranibor/result.json :(top,literal)<former>/result.json "
    ":(top,literal).tranibor/acp-session.json :(top,literal)<former>/acp-session.json "
    ":(top,literal).tranibor/fields.json :(top,literal)<former>/fields.json "
    ":(top,literal).tranibor/job.json :(top,literal)<former>/job.json "
    ":(top,literal).tranibor/start_commit :(top,literal)<former>/start_commit "
    ":(top,literal).tranibor/outputs :(top,literal)<former>/outputs "
    ":(top,literal).mcp.json",
    # The base fetched again, unless the scope check did, and whether the tree holds its changes, which the
    # commit would then record as its second parent (ADR 0315 §7): here the branch already holds it.
    "rev-parse --is-shallow-repository",
    "fetch origin main",
    "rev-parse --verify --quiet HEAD^{commit}",
    "write-tree",
    "rev-parse --verify --quiet refs/remotes/origin/main^{commit}",
    "rev-parse --verify --quiet refs/heads/main^{commit}",
    "merge-base --is-ancestor <sha> <sha>",
    "commit --no-verify -m feat(1): fix applied",
    "rev-parse HEAD",
    "log --format=%s <sha>..HEAD",
    "diff --numstat <sha> HEAD",
    "diff --name-only <sha> HEAD",
    "status --porcelain --untracked-files=all",
    # The kinds of file the run changed, from where it started, and the head it judged (ADR 0329).
    "diff --name-only <sha> HEAD",
    "status --porcelain --untracked-files=all",
    "rev-parse --verify HEAD^{commit}",
    "push --no-verify --set-upstream origin <branch>",
]


async def test_a_scope_of_one_keeps_the_root_layout_byte_for_byte(
    stage_input: StageInput, runner_settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without `delivery.repositories`, the runner runs exactly the git commands it ran before ADR 0275, at
    the root, asks for one token and no grant, pushes once, and writes the result's `delivery` as before
    (no `repositories`) and the task without a repositories section."""
    ran: list[list[str]] = []
    real = workspace_module.run_command

    async def recording(command: Any, **kwargs: Any) -> Any:
        if isinstance(command, list) and command[:1] == ["git"]:
            ran.append([str(part) for part in command])
        return await real(command, **kwargs)

    monkeypatch.setattr(workspace_module, "run_command", recording)
    outcome, client = await _execute(
        stage_input,
        runner_settings,
        {
            "turns": [
                {
                    "writes": [{"path": "src/orders.py", "content": "def total(lines):\n    return 1\n"}],
                    "result": valid_result(),
                }
            ]
        },
    )
    assert outcome.exit_code is Exit.OK, outcome.detail
    assert stage_input.delivery is not None and stage_input.delivery.repo is not None
    branch = stage_input.delivery.repo.work_branch
    seen = [_normalised(command, tmp_path, runner_settings, branch) for command in ran]
    assert [command for command in seen if command != SWEEP] == SINGLE_REPOSITORY_GIT
    assert seen.count(SWEEP) == 39, "every command but `config --unset core.worktree` is swept for drivers"
    assert client.git_token_calls == 1 and client.git_grants_calls == 0
    assert [set(push) for push in _pushes(client)] == [{"ok", "output"}]
    root = Path(runner_settings.workspace)
    assert (root / ".git").is_dir() and (root / "src" / "orders.py").is_file()
    posted = json.loads(client.results[0].model_dump_json(by_alias=True))
    assert set(posted["artifacts"]["delivery"]) == {"branch", "commits"}
    assert set(posted["artifacts"]["reports"]) == {"start_commit", "end_commit"}
    assert "## Repositories" not in (root / ".tranibor" / "task.md").read_text(encoding="utf-8")


def test_the_agent_s_git_reads_every_member() -> None:
    """Each member is a repository of its own: the agent's git gets a `safe.directory` for each, after the
    entries its environment already carries; one already there is not repeated."""
    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "/ws/api"}
    assert workspace_module.agent_git_env(env, Path("/ws"), Path("/ws/api"), Path("/ws/web")) == {
        "GIT_CONFIG_COUNT": "3",
        "GIT_CONFIG_KEY_1": "safe.directory",
        "GIT_CONFIG_VALUE_1": "/ws",
        "GIT_CONFIG_KEY_2": "safe.directory",
        "GIT_CONFIG_VALUE_2": "/ws/web",
    }


@pytest.mark.parametrize(
    ("url", "local", "owner"),
    [
        ("/srv/repos/api", True, None),
        ("file:///srv/repos/api", True, None),
        ("https://github.com/Acme/api.git", False, "acme"),
        ("https://dev.azure.com/contoso/project/_git/api", False, "contoso"),
        ("git@github.com:globex/web.git", False, "globex"),
        ("https://example.com/api.git", False, None),
    ],
)
def test_a_member_s_url_says_whether_it_needs_a_grant_and_whose(
    url: str, local: bool, owner: str | None
) -> None:
    assert workspace_module.is_local_url(url) is local
    if not local:
        assert workspace_module.owner_of_url(url) == owner
