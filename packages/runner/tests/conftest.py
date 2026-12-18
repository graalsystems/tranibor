"""Runner fixtures: toy repository, StageInput, simulated internal API, fake ACP agent."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
from collections.abc import Callable, Collection, Iterator
from pathlib import Path
from socket import SO_REUSEADDR, SOL_SOCKET
from typing import Any
from urllib.parse import urlsplit

import pytest
from tranibor_contracts import (
    AgentRef,
    Budget,
    Callbacks,
    ContextPack,
    Finding,
    LaunchSpec,
    ModelRef,
    Permissions,
    PlaybookRef,
    ProjectRef,
    StageInput,
    StageResult,
    TransitionRef,
    WorkItemRef,
)
from tranibor_contracts.delivery import Commands, Repository, StageDelivery
from tranibor_tools_mcp.client import GitGrant, Relayed

FAKE_AGENT = Path(__file__).parent / "fixtures" / "fake_agent.py"


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def toy_repo(tmp_path: Path) -> Path:
    """Local toy repository: a Makefile whose `make test` passes or fails on command."""
    origin = tmp_path / "origin"
    origin.mkdir()
    git("init", "--bare", "--initial-branch=main", cwd=origin)

    work = tmp_path / "seed"
    work.mkdir()
    git("init", "--initial-branch=main", cwd=work)
    git("config", "user.email", "seed@test", cwd=work)
    git("config", "user.name", "seed", cwd=work)
    (work / "Makefile").write_text(
        "test:\n\t@test ! -f BROKEN && echo '3 passed, 0 failed' || (echo '1 failed, 2 passed'; exit 1)\n"
        "lint:\n\t@echo lint ok\n"
        "typecheck:\n\t@echo typecheck ok\n",
        encoding="utf-8",
    )
    (work / "src").mkdir()
    (work / "src" / "orders.py").write_text("def total(lines):\n    return sum(lines)\n", encoding="utf-8")
    (work / "src" / "billing.py").write_text("RATE = 0.2\n", encoding="utf-8")
    git("add", "-A", cwd=work)
    git("commit", "-m", "init", cwd=work)
    git("remote", "add", "origin", str(origin), cwd=work)
    git("push", "-u", "origin", "main", cwd=work)
    return origin


@pytest.fixture(autouse=True)
def workers_temporary_directory(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """The system's temporary directory, as a test of the runner sees it: its pytest worker's own (#3117).

    The runner names an agent's home after the run, `<temporary directory>/tranibor-<run id>`, and every
    stage of this kit carries the same run id. Two workers therefore shared one home, which `test_rtk_hook.py`
    removes, and a second account of the machine could not write to it at all. The worker's directory holds
    every `tmp_path`, so what the confinement lets an agent write still covers the test's workspace. A file
    whose tests need a directory each sets its own over this one (`own_tmp`)."""
    own = tmp_path_factory.getbasetemp()
    monkeypatch.setattr(tempfile, "tempdir", str(own))
    return own


@pytest.fixture
def stage_input(toy_repo: Path, tmp_path: Path) -> StageInput:
    return StageInput(
        run_id="run-test-1",
        attempt=1,
        project=ProjectRef(slug="demo", org="northwind"),
        work_item=WorkItemRef(
            key="northwind/demo#1",
            title="Corriger le total",
            body="The total ignores credit notes.",
            size="M",
            risk="low",
        ),
        transition=TransitionRef(id="t-implement", role="implement", **{"from": "ready"}, to="in_progress"),
        delivery=StageDelivery(
            repo=Repository(
                url=str(toy_repo), base_branch="main", work_branch="choregos/1-total", clone_depth=10
            ),
            commands=Commands(test="make test", lint="make lint", typecheck="make typecheck"),
        ),
        agent=AgentRef(backend="codex", launch=LaunchSpec(command=[sys.executable, str(FAKE_AGENT)])),
        model=ModelRef(
            litellm_model="platform/standard", base_url="http://litellm:4000", api_format="openai"
        ),
        gateway_key="sk-fake",
        budget=Budget(usd=5, max_turns=20, max_minutes=5),
        allowed_paths=["src/orders.py", "src/orders/**", "tests/**"],
        playbook=PlaybookRef(ref="implement@test", prompt="You implement the fix."),
        permissions=Permissions(
            write_paths=["src/orders.py", "src/orders/**", "tests/**"],
            deny_commands=["kubectl", "terraform apply"],
            allow_domains=["github.com"],
            dod_iterations=2,
            max_findings=3,
        ),
        callbacks=Callbacks(api_url="http://localhost:0/internal", run_token="tok"),
    )


class FakeInternalClient:
    """In-memory internal API: records what the runner publishes."""

    def __init__(self, stage_input: StageInput, *, context: ContextPack | None = None) -> None:
        self.stage_input = stage_input
        self.context = context or ContextPack.empty(stage_input.work_item.title)
        self.events: list[dict[str, Any]] = []
        self.results: list[StageResult] = []
        self.findings: list[Finding] = []
        self.questions: list[dict[str, Any]] = []
        self.scope_requests: list[dict[str, Any]] = []
        self.scope_decision = {"decision": "granted", "allowed_paths": []}
        self.scope_listeners = []
        self.ticket = {"key": stage_input.work_item.key, "title": stage_input.work_item.title, "body": ""}
        self.ci_logs = ""
        #: The skills that the internal API would deliver (ADR 0033).
        self.skills: list[dict[str, Any]] = []
        #: The knowledge bases the internal API would deliver (ADR 0051).
        self.knowledge: list[dict[str, Any]] = []
        #: The git token that the API would mint for this run (S22-07), and how many times it was requested.
        self.git_token: str | None = None
        self.git_token_calls = 0
        #: The grants it would mint for a scope of several repositories (ADR 0275 §8), and how often asked.
        self.git_grants: list[GitGrant] = []
        self.git_grants_calls = 0
        #: The egress token the internal API would mint (ADR 0115); an exception: an older API.
        self.egress_token: str | BaseException = "egress-tok"
        self.egress_token_calls = 0
        #: What `getRunTools` and `callRunTool` would answer the tool bridge (ADR 0122), and the calls
        #: it relayed: `{name, arguments, script}`.
        self.run_tools: list[dict[str, Any]] = []
        self.tool_answer = Relayed(
            200, b'{"status_code":200,"result":{"ok":true},"remaining":null}', "application/json"
        )
        #: A tool's own answer, by its name; `tool_answer` for any other.
        self.tool_answers: dict[str, Relayed] = {}
        self.relayed: list[dict[str, Any]] = []

    async def relay_tools(self) -> Relayed:
        return Relayed(200, json.dumps({"tools": self.run_tools}).encode(), "application/json")

    async def relay_tool_call(
        self, name: str, arguments: bytes, *, script: str | None, within_s: float
    ) -> Relayed:
        self.relayed.append({"name": name, "arguments": arguments, "script": script})
        return self.tool_answers.get(name, self.tool_answer)

    async def fetch_skills(self) -> list[dict[str, Any]]:
        return list(self.skills)

    #: The declared inputs the internal API would list (ADR 0049): name → (entry, bytes served).
    inputs: dict[str, tuple[dict[str, Any], bytes]]

    async def fetch_inputs(self) -> list[dict[str, Any]]:
        return [entry for entry, _ in getattr(self, "inputs", {}).values()]

    async def fetch_input_content(self, name: str) -> bytes:
        return getattr(self, "inputs", {})[name][1]

    async def put_output(self, name: str, type_: str, data: bytes, digest: str) -> dict[str, Any]:
        """What the internal API would store (S31-05): refuses on demand, else keeps the bytes."""
        refused: set[str] = getattr(self, "refuse_outputs", set())
        if name in refused:
            raise RuntimeError(f"internal API: 503 — object store unavailable for {name}")
        if not hasattr(self, "outputs"):
            self.outputs: dict[str, tuple[str, bytes, str]] = {}
        self.outputs[name] = (type_, data, digest)
        return {"name": name, "type": type_, "digest": digest, "size": len(data), "version": 1}

    async def fetch_knowledge(self) -> list[dict[str, Any]]:
        return list(self.knowledge)

    async def fetch_input(self) -> StageInput:
        return self.stage_input

    async def post_events(self, events: list[dict[str, Any]]) -> int:
        self.events.extend(events)
        return len(events)

    async def post_result(self, result: StageResult) -> dict[str, Any]:
        self.results.append(result)
        return {"status": "recorded"}

    async def report_finding(self, finding: Finding) -> dict[str, Any]:
        self.findings.append(finding)
        return {"accepted": True, "finding_id": f"f{len(self.findings)}", "remaining": 2}

    async def request_scope_change(self, paths: list[str], justification: str) -> dict[str, Any]:
        self.scope_requests.append({"paths": paths, "justification": justification})
        if self.scope_decision.get("decision") == "granted":
            for listener in self.scope_listeners:
                listener([*self.scope_decision.get("allowed_paths", []), *paths])
        return self.scope_decision

    #: Who the runner asked to be told of a scope granted during the run (#3262).
    scope_listeners: list[Callable[[list[str]], None]]

    def on_scope_granted(self, listener: Callable[[list[str]], None]) -> None:
        self.scope_listeners.append(listener)

    async def ask_human(self, text: str, options: list[str] | None = None, **_: Any) -> dict[str, Any]:
        self.questions.append({"text": text, "options": options or []})
        return {"status": "accepted"}

    async def fetch_context(self) -> ContextPack:
        return self.context

    async def fetch_ticket(self) -> dict[str, Any]:
        return self.ticket

    async def fetch_ci_logs(self, tail: int = 500) -> str:
        return self.ci_logs

    async def fetch_git_token(self) -> str | None:
        self.git_token_calls += 1
        return self.git_token

    async def fetch_git_grants(self) -> list[GitGrant]:
        """The per-owner tokens of a scope of several repositories (ADR 0275 §8), `git_grants`."""
        self.git_grants_calls += 1
        return list(self.git_grants)

    async def fetch_egress_token(self) -> str:
        self.egress_token_calls += 1
        if isinstance(self.egress_token, BaseException):
            raise self.egress_token
        return self.egress_token

    async def aclose(self) -> None:
        return None


def agent_script(script: dict[str, Any], stage_input: StageInput, workspace: Path) -> None:
    """Inject the fake agent's scenario into its launch environment."""
    stage_input.agent.launch.env.update(
        {
            "FAKE_AGENT_SCRIPT": json.dumps(script, ensure_ascii=False),
            "TRANIBOR_WORKSPACE_PATH": str(workspace),
        }
    )


#: What the fake agent reads its scenario from: the test's variables, never the platform's.
FAKE_AGENT_VARIABLES = ("FAKE_AGENT_SCRIPT", "FAKE_AGENT_PROMPTS", "TRANIBOR_WORKSPACE_PATH")


def scenario_in_the_command(stage_input: StageInput) -> StageInput:
    """The fake agent's scenario moved from the step's launch environment to its command (`env NAME=VALUE
    ... python fake_agent.py`). A subscription run's agent gets nothing of the step's launch environment (ADR
    0264 §4-5): its command is how the test's scenario still reaches it. Every other variable of the launch
    environment stays where the test put it. Called again, it replaces what it moved before."""
    launch = stage_input.agent.launch
    moved = {name: launch.env.pop(name) for name in FAKE_AGENT_VARIABLES if name in launch.env}
    if not moved:
        return stage_input
    env = shutil.which("env") or "/usr/bin/env"
    command = list(launch.command)
    if command[:1] == [env]:
        command.pop(0)
        while command and command[0].split("=", 1)[0] in FAKE_AGENT_VARIABLES and "=" in command[0]:
            name, value = command.pop(0).split("=", 1)
            moved.setdefault(name, value)
    launch.command = [env, *(f"{name}={value}" for name, value in moved.items()), *command]
    return stage_input


#: The variable `adapter_on_the_path` names its directory in, for `scenario_in_the_adapter` to write to.
ADAPTER_DIRECTORY_VARIABLE = "FAKE_ADAPTER_DIRECTORY"


@pytest.fixture
def adapter_on_the_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A directory first on the runner's `PATH`, where `scenario_in_the_adapter` writes the fake agent under
    the name of the backend's own adapter (`claude-agent-acp` for Claude Code): the vendor's CLI of a
    subscription run keeps the runner's `PATH` (`vendor_cli_base`) and nothing of the step's launch."""
    directory = tmp_path / "adapter"
    directory.mkdir()
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv(ADAPTER_DIRECTORY_VARIABLE, str(directory))
    return directory


def adapter_of(stage_input: StageInput) -> list[str]:
    """The command the step's backend starts when the step names none: its own adapter."""
    from tranibor_runner.backends import get_backend

    held_back = stage_input.model_copy(deep=True)
    held_back.agent.launch = LaunchSpec()
    return list(get_backend(stage_input.agent.backend).launch_plan(held_back, Path("/nonexistent")).command)


def scenario_in_the_adapter(stage_input: StageInput) -> StageInput:
    """The fake agent stands in for the backend's own adapter: its command (`scenario_in_the_command`: the
    scenario's variables, then `python fake_agent.py`) is written as an executable named after the adapter,
    in the directory of `adapter_on_the_path`, and the step names no command. A subscription run's agent gets
    nothing of the step's launch, and a command other than its backend's adapter stops the run (ADR 0264
    §4-5): the runner's `PATH` is then how the test's agent is found. Called once per step."""
    scenario_in_the_command(stage_input)
    launch = stage_input.agent.launch
    directory = Path(os.environ[ADAPTER_DIRECTORY_VARIABLE])
    shim = directory / adapter_of(stage_input)[0]
    shim.write_text(f"#!/bin/sh\nexec {shlex.join(launch.command)}\n", encoding="utf-8")
    shim.chmod(0o755)
    launch.command = []
    return stage_input


def valid_result(summary: str = "fix applied", **kwargs: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "schema": "tranibor/StageResult/v1",
        "status": "done",
        "summary": summary,
        "evidence": {"tests_passed": True, "tests_run": 3},
    }
    payload.update(kwargs)
    return payload


@pytest.fixture
def runner_settings(tmp_path: Path) -> Any:
    from tranibor_runner.config import RunnerSettings

    os.environ.setdefault("TRANIBOR_RUNNER_DRY_RUN", "0")
    return RunnerSettings(
        run_id="run-test-1",
        api_url="http://localhost:0/internal",
        run_token="tok",
        workspace=tmp_path / "workspace",
        dry_run=False,
        # Each run serves its tool server on a port of its own: on the shared default (7777), one
        # test could find it taken by the one before (#474).
        tools_url=f"http://127.0.0.1:{free_port()}/mcp",
    )


#: The sockets that hold the ports `free_port` and `loopback_ports` handed out, until the test ends.
_reserved: list[Any] = []


def _reserve() -> Any:
    """A loopback port bound with `SO_REUSEADDR` and never listened on: the kernel hands it to no one else
    who asks for a port, and refuses it to anyone who names it without `SO_REUSEADDR`, while a server the
    test starts there (uvicorn and asyncio set it) binds and listens on it. A port drawn, closed and bound
    later could be taken in between by any process of the machine: the step then failed on `address
    already in use` before it began (#1102, #3182)."""
    s = socket.socket()
    s.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", 0))
    return s


@pytest.fixture(autouse=True)
def _release_reserved_ports() -> Iterator[None]:
    yield
    release_ports()


def release_ports() -> None:
    """The reserved ports given back: at the end of each test, or sooner by a test that draws many."""
    while _reserved:
        _reserved.pop().close()


def free_port() -> int:
    """A loopback port nobody listens on, reserved for the test until it ends (`_reserve`)."""
    s = _reserve()
    _reserved.append(s)
    return int(s.getsockname()[1])


def port_of(url: str) -> int:
    """The port `url` names: `runner_settings.tools_url`'s is the tools server's."""
    port = urlsplit(url).port
    assert port is not None, f"no port in {url}"
    return port


def loopback_ports(*, avoid: Collection[int] = ()) -> tuple[int, int, int]:
    """Three distinct loopback ports nobody listens on, none of them in `avoid`, for a runner's
    model, MCP and CONNECT proxies. Asked one at a time, the kernel may hand a just-closed port back:
    the same one twice, or one drawn earlier and released, such as a tools server's port. The loopback
    then fails with 'address in use' before the step starts. So every socket stays open, an avoided
    port's too, until three acceptable ports are drawn: at most `len(avoid) + 3` sockets. The three stay
    reserved until the test ends (`_reserve`); the others are closed at once."""
    sockets: list[Any] = []
    ports: list[int] = []
    try:
        while len(ports) < 3:
            s = _reserve()
            port = int(s.getsockname()[1])
            if port in avoid:
                sockets.append(s)
            else:
                _reserved.append(s)
                ports.append(port)
        model, mcp, connect = ports
        return model, mcp, connect
    finally:
        for s in sockets:
            s.close()
