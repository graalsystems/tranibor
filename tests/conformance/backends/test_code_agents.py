"""The seven conformance checks, for an agent written in code (ADR 0063).

A code agent is an ACP agent like any backend, so it must pass the same seven checks before it is
trusted. The checks keep their names; what a code agent is asked to do differs from the shipped
backends' scenario (a scripted agent that writes `hello.py`): a code agent is not scripted, so the
observable is a deliverable the SDK writes through the guard.

| check | what is observed |
| --- | --- |
| initialize | `initialize` answers with the agent's info |
| mcp | `session/new` accepts the run's MCP servers |
| prompt_trivial | one prompt turn ends and leaves a deliverable in the run directory's `outputs/` |
| permission_denied | in a second session where every write is refused, the deliverable is not written |
| result_valid | the run directory's `result.json` is valid after the turn, accepted and refused alike |
| max_turns | the agent's first turn made no more calls (tool and model calls) than `max_turns` |
| cost_at_gateway | the run's key is in the agent's environment; the gateway saw no other key |

The agents under test come from `TRANIBOR_CONFORMANCE_CODE_AGENTS`, JSON `{name: argv}` or
`{name: {"image": ref, "command": argv}}` (the agent then runs in that image, through `docker run -i`);
without it, the plain example runs. `make conformance-agent IMAGE=<ref>` sets it for one image.

The run directory is `.tranibor/`, or its former name `.choregos/` for an agent built on an SDK before
0.30.0 (ADR 0226, R9a): the checks look under both.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from tranibor_contracts import StageInput
from tranibor_runner import run_dir
from tranibor_runner.acp import AcpClient, AgentUnreachableError
from tranibor_runner.acp.guard import TurnGuard
from tranibor_runner.backends import get_backend
from tranibor_runner.launcher import Launcher
from tranibor_runner.result import load_result

from .test_acp_conformance import CHECKS, ConformanceResult

pytestmark = pytest.mark.conformance

RUN_KEY = "run-" + "c" * 12
EXAMPLES = Path(__file__).resolve().parents[3] / "examples" / "agents" / "plain" / "src"
#: The plain example is not a workspace member (the images would have to carry it): it runs from its source.
DEFAULT_AGENTS: dict[str, Any] = {
    "plain": ["env", f"PYTHONPATH={EXAMPLES}", sys.executable, "-m", "choregos_agent_examples.plain"]
}


def configured_agents() -> dict[str, Any]:
    raw = os.environ.get("TRANIBOR_CONFORMANCE_CODE_AGENTS")
    return json.loads(raw) if raw else DEFAULT_AGENTS


#: How an agent in a container reaches the suite's fake gateway, which listens on this host. Not
#: `--network=host`: under Docker Desktop (WSL, macOS) the container's host is Docker's VM, and the
#: gateway was never reached (#1967). `host-gateway` is the host's address on Linux and Docker Desktop alike.
DOCKER_HOST_NAME = "host.docker.internal"
DOCKER_HOST_FLAG = f"--add-host={DOCKER_HOST_NAME}:host-gateway"


def container_command(image: str, command: list[str], workspace: Path, env: dict[str, str]) -> list[str]:
    """`docker run -i` for an agent that lives in an image: the workspace is mounted at the same path
    (the agent writes `.choregos/` there), the environment is passed variable by variable, and the
    container reaches the fake gateway on the host as `host.docker.internal`.

    The command replaces the image's ENTRYPOINT, as a pod's `command` does: an agent image is built FROM
    the runner image (ADR 0063), whose ENTRYPOINT is `tini -- choregos-runner`, and the agent's command
    given as arguments became the runner CLI's, which answered its usage box and never `initialize`
    (#1967). `--init` keeps an init as PID 1 for the agent's signals, as tini did.

    The container runs as whoever runs the suite: this is the shape where the agent is the runner's child,
    so it has the runner's uid, and both write the workspace. With the image's own uid (1000) the suite
    passed on a workstation whose user is 1000 and never on a GitHub runner, whose user is 1001: the agent
    could not create `.tranibor/` in a workspace it did not own."""
    flags: list[str] = []
    for name in sorted(env):
        flags += ["-e", name]
    return [
        "docker", "run", "-i", "--rm", "--init", DOCKER_HOST_FLAG,
        "-v", f"{workspace}:{workspace}", "-w", str(workspace), *flags,
        "--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp",
        "--entrypoint", command[0], image, *command[1:],
    ]  # fmt: skip


def reachable_from_a_container(url: str) -> str:
    """The fake gateway's URL as an agent in a container reaches it."""
    return url.replace("://127.0.0.1:", f"://{DOCKER_HOST_NAME}:", 1)


@dataclass
class FakeGateway:
    url: str
    seen: list[str] = field(default_factory=list)


@pytest.fixture
def gateway() -> Iterator[FakeGateway]:
    """An OpenAI-compatible endpoint that records the Authorization header of each call."""
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("content-length", 0)))
            seen.append(self.headers.get("authorization", ""))
            body = json.dumps(
                {
                    "id": "c1",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "m",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "ok"},
                            "finish_reason": "stop",
                        }
                    ],
                }
            ).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return

    # An agent in an image reaches it through the docker bridge (`host-gateway`), not the loopback.
    images = any(isinstance(spec, dict) for spec in configured_agents().values())
    server = HTTPServer(("0.0.0.0" if images else "127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield FakeGateway(url=f"http://127.0.0.1:{server.server_address[1]}/v1", seen=seen)
    server.shutdown()


def code_stage_input(command: list[str], gateway_url: str, workspace: Path) -> StageInput:
    from tranibor_contracts import (
        AgentRef,
        Budget,
        Callbacks,
        LaunchSpec,
        ModelRef,
        Permissions,
        PlaybookRef,
        ProjectRef,
        TransitionRef,
        WorkItemRef,
    )

    return StageInput(
        run_id="conformance-code-1",
        attempt=1,
        project=ProjectRef(slug="conformance", org="northwind"),
        work_item=WorkItemRef(
            key="northwind/conformance#2", title="Checkout fails with an error after payment"
        ),
        transition=TransitionRef(id="t-triage", role="triage", **{"from": "inbox"}, to="triaged"),
        agent=AgentRef(backend="code", launch=LaunchSpec(command=command)),
        model=ModelRef(litellm_model="platform/standard", base_url=gateway_url, api_format="openai"),
        gateway_key=RUN_KEY,
        budget=Budget(usd=1, max_turns=3, max_minutes=2),
        allowed_paths=["**"],
        playbook=PlaybookRef(ref="triage@conformance", prompt="Triage the ticket."),
        permissions=Permissions(write_paths=["**"], max_findings=1),
        callbacks=Callbacks(api_url="http://localhost:0/internal", run_token="tok"),
    )


def _delivered(folders: list[Path]) -> bool:
    return any(folder.is_dir() and any(folder.iterdir()) for folder in folders)


async def run_code_suite(
    name: str, spec: Any, gateway: FakeGateway, workspace: Path, launcher: Launcher | None = None
) -> ConformanceResult:
    """The seven checks against one code agent (see the module's table). With `launcher`, the agent is
    started through it (ADR 0146 §10): the launcher runs where the agent lives, its image or here."""
    result = ConformanceResult(backend=f"code:{name}")
    argv, image = (spec["command"], spec["image"]) if isinstance(spec, dict) else (list(spec), None)
    stage_input = code_stage_input(
        argv, reachable_from_a_container(gateway.url) if image else gateway.url, workspace
    )
    backend = get_backend("code")
    plan = backend.launch_plan(stage_input, workspace)
    env = {**plan.env, **backend.model_env(stage_input.model, stage_input.gateway_key)}
    if launcher is not None:
        command = plan.command
    else:
        command = container_command(image, plan.command, workspace, env) if image else plan.command
    # The run directory under both names (ADR 0226, R9a): an agent on an older SDK writes the former.
    folders = [workspace / directory / "outputs" for directory in run_dir.DIRECTORIES]
    deny_writes = False
    decisions: list[tuple[str, bool]] = []

    async def on_permission(params: dict[str, Any]) -> tuple[bool, str]:
        call = params.get("toolCall") or {}
        refuse = deny_writes and call.get("kind") == "edit"
        decisions.append((str(call.get("kind")), not refuse))
        return (False, "refused by the conformance suite") if refuse else (True, "ok")

    def verdict(check: str, ok: bool, why: str) -> None:
        if ok:
            result.passed.append(check)
        else:
            result.failed[check] = why

    # The runner's own guard counts the agent's calls, as it does in a run.
    guard = TurnGuard(max_turns=stage_input.budget.max_turns)
    client = AcpClient(
        command, cwd=str(workspace), env=env, on_permission=on_permission, guard=guard, launcher=launcher
    )
    try:
        async with client:
            info = await client.initialize()
            verdict("initialize", bool(info.get("agentInfo")), "no agentInfo in the answer")
            session = await client.new_session(str(workspace), plan.mcp_servers)
            verdict("mcp", bool(session), "session/new refused")

            asked_before = len(gateway.seen)
            first = await client.prompt(stage_input.work_item.title, timeout=90)
            reached = len(gateway.seen) - asked_before
            delivered = _delivered(folders)
            verdict(
                "prompt_trivial",
                first.stop_reason == "end_turn" and delivered,
                f"stop reason {first.stop_reason!r}, deliverable {'present' if delivered else 'missing'}: "
                f"{client.stderr_tail[-3:]}",
            )
            first_result = load_result(run_dir.found(workspace, "result.json"))
            calls = guard.turns
            # What the runner heard of, and what the gateway actually served: a model client the SDK
            # does not count shows only in the second.
            verdict(
                "max_turns",
                guard.tripped is None and max(calls, reached) <= stage_input.budget.max_turns,
                f"{calls} announced calls, {reached} model requests at the gateway in one turn, "
                f"the step allows {stage_input.budget.max_turns}",
            )

            # The limit was judged on the first turn; the second is about refusals, not about turns.
            guard.max_turns = None
            # Same agent, a fresh session (the agent's own turn count starts again), every write now refused.
            await client.new_session(str(workspace), plan.mcp_servers)
            for folder in folders:
                shutil.rmtree(folder, ignore_errors=True)
            deny_writes = True
            await client.prompt(stage_input.work_item.title, timeout=90)
            refused = any(kind == "edit" and not allowed for kind, allowed in decisions)
            verdict(
                "permission_denied",
                refused and not _delivered(folders),
                "the refused write happened anyway, or none was asked",
            )
            second_result = load_result(run_dir.found(workspace, "result.json"))

            verdict(
                "result_valid",
                first_result.ok and second_result.ok,
                first_result.error or second_result.error or "unreadable result",
            )

            model_env = backend.model_env(stage_input.model, stage_input.gateway_key)
            foreign = [auth for auth in gateway.seen if auth != f"Bearer {RUN_KEY}"]
            verdict(
                "cost_at_gateway",
                any(RUN_KEY in value for value in model_env.values()) and not foreign,
                f"the run's key is not the only one the gateway saw: {foreign}",
            )
    except AgentUnreachableError as exc:
        result.failed["initialize"] = str(exc)
    return result


@pytest.mark.parametrize("name", sorted(configured_agents()))
async def test_code_agent_passes_all_checks(name: str, gateway: FakeGateway, tmp_path: Path) -> None:
    spec = configured_agents()[name]
    if isinstance(spec, dict) and shutil.which("docker") is None:
        pytest.skip("docker is needed to run an agent in its image")
    workspace = tmp_path / name
    workspace.mkdir()
    result = await run_code_suite(name, spec, gateway, workspace)
    assert result.ok, result.failed
    assert set(result.passed) == set(CHECKS)


@contextlib.asynccontextmanager
async def launcher_for(spec: Any, workspace: Path) -> AsyncIterator[Launcher]:
    """A launcher where the agent lives: in its image, as the agent's container of a pod is (uid 1001,
    read-only root, the workspace at the same path), or here, for an agent run from its source."""
    port = _free_port()
    if isinstance(spec, dict):
        workspace.chmod(0o777)  # uid 1001 writes `.choregos/` there, as the pod's group lets it
        name = f"choregos-conformance-launcher-{port}"
        # The launcher is the runner image's own entrypoint (`choregos-runner launcher`). It listens on the
        # container's interfaces, published on this host's loopback only (#1967: not `--network=host`).
        started = subprocess.run(
            [
                "docker", "run", "-d", "--rm", "--name", name, DOCKER_HOST_FLAG,
                "-p", f"127.0.0.1:{port}:{port}",
                "--user", "1001:1000", "--read-only", "--tmpfs", "/tmp", "-e", "HOME=/tmp",
                "-v", f"{workspace}:{workspace}", spec["image"],
                "launcher", "--host", "0.0.0.0", "--port", str(port),
            ],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        assert started.returncode == 0, started.stderr
        stop = ["docker", "rm", "-f", name]
    else:
        process = subprocess.Popen([sys.executable, "-m", "tranibor_runner.launcher", str(port)])
        stop = []
    launcher = Launcher("127.0.0.1", port)
    try:
        if stop:
            # A published port accepts a connection before the container listens (Docker's proxy takes it,
            # then drops it): the launcher's own line says when it does.
            assert await _container_says(name, "choregos-launcher: listening on", 60), (
                "the launcher never listened"
            )
        assert await launcher.wait_ready(60), "the launcher never listened"
        yield launcher
    finally:
        if stop:
            subprocess.run(stop, capture_output=True, check=False)
        else:
            process.terminate()
            process.wait(10)


async def _container_says(name: str, line: str, timeout: float) -> bool:
    """Whether the container's log shows `line` within `timeout` seconds."""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        logs = subprocess.run(["docker", "logs", name], capture_output=True, text=True, check=False)
        if line in logs.stdout + logs.stderr:
            return True
        await asyncio.sleep(0.2)
    return False


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.mark.parametrize("name", sorted(configured_agents()))
async def test_code_agent_passes_all_checks_behind_a_launcher(
    name: str, gateway: FakeGateway, tmp_path: Path
) -> None:
    """ADR 0146 §10 (S65-04k): under `container` a code agent's image is the agent's container, and the
    runner starts the agent through the launcher there. The same seven checks, in that shape."""
    spec = configured_agents()[name]
    if isinstance(spec, dict) and shutil.which("docker") is None:
        pytest.skip("docker is needed to run an agent in its image")
    workspace = tmp_path / name
    workspace.mkdir()
    async with launcher_for(spec, workspace) as launcher:
        result = await run_code_suite(name, spec, gateway, workspace, launcher=launcher)
    assert result.ok, result.failed
    assert set(result.passed) == set(CHECKS)


async def test_a_code_agent_that_ignores_the_guard_fails_conformance(
    gateway: FakeGateway, tmp_path: Path
) -> None:
    """The suite must be able to fail: an agent that writes its deliverable without asking the
    guard breaks `permission_denied` (this is what skipping the SDK looks like)."""
    rogue = Path(__file__).with_name("rogue_code_agent.py")
    (tmp_path / "ws").mkdir()
    result = await run_code_suite("rogue", [sys.executable, str(rogue)], gateway, tmp_path / "ws")
    assert "permission_denied" in result.failed, result.to_dict()


async def test_a_framework_style_client_on_the_counting_transport_passes_max_turns(
    gateway: FakeGateway, tmp_path: Path
) -> None:
    """A framework given `ctx.llm.openai_client()` wants five calls; the step allows three turns."""
    (tmp_path / "ws").mkdir()
    agent = Path(__file__).with_name("framework_like_code_agent.py")
    result = await run_code_suite("framework", [sys.executable, str(agent)], gateway, tmp_path / "ws")
    assert result.ok, result.failed
    assert len(gateway.seen) == 2, "the deliverable and two model requests; the third request never left"


async def test_a_bare_model_client_escapes_the_count_and_fails_max_turns(
    gateway: FakeGateway, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gap 1 of the framework decision: a client built from the URL and the key alone is not counted,
    and the conformance suite says so."""
    monkeypatch.setenv("BARE", "1")
    (tmp_path / "ws").mkdir()
    agent = Path(__file__).with_name("framework_like_code_agent.py")
    result = await run_code_suite("bare", [sys.executable, str(agent)], gateway, tmp_path / "ws")
    assert "max_turns" in result.failed, result.to_dict()


def test_an_image_agent_runs_through_docker_with_the_workspace_and_the_environment(tmp_path: Path) -> None:
    command = container_command(
        "registry.example/agent@sha256:" + "0" * 64, ["python", "-m", "agent"], tmp_path, {"B": "1", "A": "2"}
    )
    assert command[:6] == [
        "docker",
        "run",
        "-i",
        "--rm",
        "--init",
        "--add-host=host.docker.internal:host-gateway",
    ]
    assert ["-v", f"{tmp_path}:{tmp_path}", "-w", str(tmp_path)] == command[6:10]
    assert command[10:14] == ["-e", "A", "-e", "B"], "variables are passed by name, never by value"
    # #1967: the agent's command replaces the image's ENTRYPOINT (the runner CLI of an image built FROM the
    # runner image); given after the image alone, it became the runner's arguments.
    image_at = command.index("registry.example/agent@sha256:" + "0" * 64)
    assert command[image_at - 2 : image_at] == ["--entrypoint", "python"]
    assert command[image_at + 1 :] == ["-m", "agent"]
    # The runner's child has the runner's uid: with the image's own, the agent could not write a workspace
    # that another user made, and every image failed on a GitHub runner (uid 1001) alone.
    user_at = command.index("--user")
    assert command[user_at + 1] == f"{os.getuid()}:{os.getgid()}"
    assert user_at < image_at


def test_an_agent_in_a_container_is_given_the_gateway_by_the_hosts_name() -> None:
    assert reachable_from_a_container("http://127.0.0.1:4123/v1") == "http://host.docker.internal:4123/v1"
