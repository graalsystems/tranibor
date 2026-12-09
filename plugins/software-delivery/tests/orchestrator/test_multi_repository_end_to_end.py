# SPDX-License-Identifier: Apache-2.0
"""One ticket, several repositories, from end to end (S58-17, ADR 0275).

The project `platform` holds three repositories: its primary `acme/platform`, and `acme/platform-agents` and
`acme/platform-ee`; its work items change all of them unless they say otherwise (`work_item_scope: all`, the
default). A business need is filed from the console without naming any repository: "Add field X end to
end". The work item then goes through `default-simple` on the real interpreter (Temporal's test server):

- the refiner frames it and a person approves the framing (scripted);
- the implement stage runs the **real runner** with a scripted agent (the fake ACP agent of the runner's
  suite): it is handed the three repositories, each cloned in its own folder, the agent changes `platform` and
  `platform-agents` and leaves `platform-ee` alone, and the runner commits and pushes one branch in each of
  the two it changed;
- `open_pr` opens one pull request per changed repository, each naming the other; the console's work item
  lists its three workspaces, the change set and one `change_request` link per pull request;
- the merge's gates judge the whole change: a red CI on `platform-agents` fails `ci_green` naming it and
  sends the work item back to verification; green, the change set merges in order, `platform-agents` first
  and the primary last, each at the commit the runner pushed; the forge's two merge webhooks deliver
  `scm.pr.merged` to the work item once; the release train deploys it and the work item is done.

A second work item has the forge refuse the primary's merge: `platform-agents` stays merged, the change set is
`partially_merged`, and the work item escalates naming what merged and what did not.

What is faked, hop by hop:

- **the network between the runner and GitHub**: the bench hands the runner the stage input the platform
  prepared with each member's URL replaced by a local bare repository's (`file://`). No git token is minted
  (the platform has no GitHub App here, and a local URL needs none: S58-10's suite proves the grants);
- **the runner's internal API**: the runner talks to an in-memory client (`Internal`) rather than to the API
  over HTTP, and its result reaches the orchestrator through the executor (as `FakeExecutor` does), not
  through `POST /internal/runs/{id}/result`;
- **the forge**: `FakeScm`. What the runner pushed is mirrored into it (each pushed branch's head, at the
  commit the runner made, and its diff, read from the bare repository); CI and reviews are scripted on it;
- **the forge's webhooks** are posted to the real `POST /api/v1/webhooks/github` (the API in process); the
  API's Temporal gateway records each signal and forwards the work item's own to its running interpreter;
- **the release train** is not run: Argo's `cd.rollout.completed` is signalled to the interpreter, as the
  `default-simple` traversal does;
- the refine and verify agents are scripted results, and the spec's approval is a signal.
"""

from __future__ import annotations

import contextlib
import json
import socket
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.executor import FakeExecutor
from tranibor_api.temporal import FakeTemporal
from tranibor_contracts import ContextPack, Finding, LaunchSpec, StageInput, StageResult
from tranibor_core.domain import ExecRef, ExecStatus, StageJobSpec, utcnow
from tranibor_testkit.api import admin, app, client, org  # noqa: F401 - the API's fixtures, by name
from tranibor_testkit.escalation import requests_of
from tranibor_testkit.interpreter import query_status, wait_state, wait_until
from tranibor_testkit.orchestrator import Fixture, stage_result

pytestmark = pytest.mark.asyncio

ROOT = Path(__file__).resolve().parents[4]
FAKE_AGENT = ROOT / "packages" / "runner" / "tests" / "fixtures" / "fake_agent.py"

OWNER = "acme"
PRIMARY, AGENTS, EE = "platform", "platform-agents", "platform-ee"
NAMES = [PRIMARY, AGENTS, EE]
CHANGED = [PRIMARY, AGENTS]


def _url(name: str) -> str:
    return f"https://github.com/{OWNER}/{name}.git"


PROJECT = {
    "slug": "platform",
    "name": "Platform",
    "config": {
        "slug": "platform",
        "org": "northwind",
        "delivery": {
            "repo": {
                "name": PRIMARY,
                "url": _url(PRIMARY),
                "default_branch": "main",
                "language": "python",
                "test_command": "make test",
                "lint_command": "make lint",
                "typecheck_command": "make typecheck",
            },
            "repositories": [
                {"name": AGENTS, "url": _url(AGENTS), "default_branch": "main"},
                {"name": EE, "url": _url(EE), "default_branch": "main"},
            ],
            "gitops": {"repo_url": f"https://github.com/{OWNER}/gitops.git", "apps": ["platform"]},
        },
    },
}
#: The business need: it names no repository.
NEED = {
    "title": "Add field X end to end",
    "body": "Field X must be stored by the platform and shown by its agents.",
    "start": False,
}
#: What the agent writes, from the workspace's root: one file in each of two repositories.
WRITES = {
    PRIMARY: ("src/platform.py", "FIELDS = ['name', 'x']\n"),
    AGENTS: ("src/platform_agents.py", "SHOWN = ['name', 'x']\n"),
}


# ───────────────────────── the repositories, as the forge would hold them ─────────────────────────


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _origin(root: Path, name: str) -> Path:
    """A bare repository holding a Makefile whose checks pass and `src/<name>.py`."""
    origin = root / f"{name}.git"
    origin.mkdir(parents=True)
    git("init", "--bare", "--initial-branch=main", cwd=origin)
    seed = root / f"{name}-seed"
    seed.mkdir()
    git("init", "--initial-branch=main", cwd=seed)
    (seed / "Makefile").write_text(
        "test:\n\t@echo '2 passed, 0 failed'\nlint:\n\t@echo lint ok\ntypecheck:\n\t@echo typecheck ok\n",
        encoding="utf-8",
    )
    (seed / "src").mkdir()
    (seed / "src" / f"{name.replace('-', '_')}.py").write_text("FIELDS = ['name']\n", encoding="utf-8")
    git("add", "-A", cwd=seed)
    git("-c", "user.email=seed@acme.test", "-c", "user.name=seed", "commit", "-m", "init", cwd=seed)
    git("push", str(origin), "main", cwd=seed)
    return origin


def _branches(origin: Path) -> dict[str, str]:
    """`{branch: head}` of a bare repository, `main` left out."""
    listed = git("for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads", cwd=origin)
    pairs = (line.split(" ", 1) for line in listed.splitlines() if line)
    return {name: sha for name, sha in pairs if name != "main"}


def _numstat(origin: Path, base: str, head: str) -> list[tuple[str, int, int]]:
    rows = git("diff", "--numstat", base, head, cwd=origin).splitlines()
    return [(path, int(added), int(removed)) for added, removed, path in (row.split("\t") for row in rows)]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


# ───────────────────────── the runner's side ─────────────────────────


class Internal:
    """The runner's internal API, in memory: it records what the runner publishes (S58-17's faked hop)."""

    def __init__(self, stage_input: StageInput) -> None:
        self.stage_input = stage_input
        self.events: list[dict[str, Any]] = []
        self.results: list[StageResult] = []

    async def fetch_input(self) -> StageInput:
        return self.stage_input

    async def fetch_context(self) -> ContextPack:
        return ContextPack.empty(self.stage_input.work_item.title)

    async def fetch_ticket(self) -> dict[str, Any]:
        item = self.stage_input.work_item
        return {"key": item.key, "title": item.title, "body": item.body}

    async def fetch_skills(self) -> list[dict[str, Any]]:
        return []

    async def fetch_knowledge(self) -> list[dict[str, Any]]:
        return []

    async def fetch_inputs(self) -> list[dict[str, Any]]:
        return []

    async def fetch_input_content(self, name: str) -> bytes:
        raise KeyError(name)

    async def fetch_ci_logs(self, tail: int = 500) -> str:
        return ""

    async def fetch_git_token(self) -> str | None:
        return None

    async def fetch_git_grants(self) -> list[Any]:
        return []

    async def fetch_egress_token(self) -> str:
        return "egress-token"

    async def relay_tools(self) -> Any:
        from tranibor_tools_mcp.client import Relayed

        return Relayed(200, b'{"tools": []}', "application/json")

    async def relay_tool_call(
        self, name: str, arguments: bytes, *, script: str | None, within_s: float
    ) -> Any:
        from tranibor_tools_mcp.client import Relayed

        return Relayed(404, b'{"detail": "no tool"}', "application/json")

    async def put_output(self, name: str, type_: str, data: bytes, digest: str) -> dict[str, Any]:
        return {"name": name, "type": type_, "digest": digest, "size": len(data), "version": 1}

    async def post_events(self, events: list[dict[str, Any]]) -> int:
        self.events.extend(events)
        return len(events)

    async def post_result(self, result: StageResult) -> dict[str, Any]:
        self.results.append(result)
        return {"status": "recorded"}

    async def report_finding(self, finding: Finding) -> dict[str, Any]:
        return {"accepted": True, "finding_id": "f1", "remaining": 2}

    async def request_scope_change(self, paths: list[str], justification: str) -> dict[str, Any]:
        return {"decision": "refused", "allowed_paths": []}

    async def ask_human(self, text: str, options: list[str] | None = None) -> dict[str, Any]:
        return {"status": "accepted"}

    async def aclose(self) -> None:
        return None


@dataclass
class Implemented:
    """What one implement stage was handed, and what its runner did."""

    stage_input: StageInput
    client: Internal
    outcome: Any = None


class Bench(FakeExecutor):
    """The executor of the bench: the implement stage runs the real runner over local bare repositories, the
    other stages are the scripted results queued on the fake."""

    def __init__(self, origins: dict[str, Path], root: Path, scm: Any) -> None:
        super().__init__()
        self.origins, self.root, self.scm = origins, root, scm
        self.implemented: list[Implemented] = []
        #: Called when a verify stage starts, with how many started before it.
        self.on_verify: list[Callable[[int], None]] = []
        self.verified = 0

    async def start(self, spec: StageJobSpec) -> ExecRef:
        assert spec.stage_input is not None
        role = spec.stage_input.transition.role
        if role == "verify" and spec.run_id not in self.statuses:
            for hook in self.on_verify:
                hook(self.verified)
            self.verified += 1
        if role != "implement" or spec.run_id in self.statuses:
            return await super().start(spec)
        ref = ExecRef(
            kind=self.kind, name=f"bench-{spec.run_id}", namespace=spec.namespace, run_id=spec.run_id
        )
        self.started.append(spec)
        result = await self._run(spec)
        self.results[spec.run_id] = result
        self.statuses[spec.run_id] = ExecStatus(
            state="succeeded", exit_code=0, started_at=utcnow(), ended_at=utcnow()
        )
        return ref

    async def _run(self, spec: StageJobSpec) -> StageResult:
        from tranibor_runner.config import RunnerSettings
        from tranibor_runner.runner import Runner

        assert spec.stage_input is not None
        sent = spec.stage_input
        workspace = self.root / "workspaces" / spec.run_id
        stage_input = self._over_local_repositories(sent, workspace)
        internal = Internal(stage_input)
        done = Implemented(stage_input=sent, client=internal)
        self.implemented.append(done)
        settings = RunnerSettings(
            run_id=spec.run_id,
            api_url="http://127.0.0.1:0/internal",
            run_token="run-token",
            workspace=workspace,
            dry_run=False,
            tools_url=f"http://127.0.0.1:{_free_port()}/mcp",
        )
        done.outcome = await Runner(settings, internal).execute(stage_input, internal)  # type: ignore[arg-type]
        result = done.outcome.result
        assert result is not None, done.outcome.detail
        self._mirror(result)
        return StageResult.model_validate(result.model_dump(mode="json", by_alias=True))

    def _over_local_repositories(self, sent: StageInput, workspace: Path) -> StageInput:
        """The stage input the platform prepared, each member's URL replaced by its local bare repository's
        (the network hop), and the agent the scripted one."""
        stage_input = sent.model_copy(deep=True)
        delivery = stage_input.delivery
        assert delivery is not None and delivery.repositories, "a scope of several repositories"
        local = {member.url: self.origins[member.name].as_uri() for member in delivery.repositories}
        stage_input.delivery = delivery.model_copy(
            update={
                "repo": delivery.repo.model_copy(update={"url": local[delivery.repo.url]}),
                "repositories": [m.model_copy(update={"url": local[m.url]}) for m in delivery.repositories],
            }
        )
        script = {
            "turns": [
                {
                    "writes": [
                        {"path": f"{name}/{path}", "content": text} for name, (path, text) in WRITES.items()
                    ],
                    "result": {
                        "schema": "tranibor/StageResult/v1",
                        "status": "done",
                        "summary": "field X stored by the platform and shown by its agents",
                        "evidence": {"tests_passed": True, "tests_run": 4},
                    },
                }
            ]
        }
        stage_input.agent.launch = LaunchSpec(
            command=[sys.executable, str(FAKE_AGENT)],
            env={"FAKE_AGENT_SCRIPT": json.dumps(script), "TRANIBOR_WORKSPACE_PATH": str(workspace)},
        )
        return stage_input

    def _mirror(self, result: StageResult) -> None:
        """What the runner pushed, as the forge then holds it: each branch at the commit the runner made, with
        its diff against `main` and against the commit the run started from (the forge hop)."""
        delivery = result.artifacts.delivery
        assert delivery is not None and delivery.repositories is not None
        for member in delivery.repositories:
            origin = self.origins[member.name]
            head = _branches(origin)[member.branch]
            start = result.artifacts.reports[f"start_commit:{member.name}"]
            files = _numstat(origin, start, head)
            repository = f"{OWNER}/{member.name}"
            self.scm.set_diff(repository, start, member.branch, files)
            self.scm.push(repository, member.branch, files, sha=head)


class Gateway(FakeTemporal):
    """The API's Temporal gateway: it records every signal, as `FakeTemporal` does, and forwards the work
    item's own to its running interpreter, so a forge's webhook reaches the workflow."""

    def __init__(self, temporal: Any) -> None:
        super().__init__()
        self.temporal = temporal

    async def signal(self, workflow_id: str, name: str, payload: Any) -> None:
        await super().signal(workflow_id, name, payload)
        if workflow_id.startswith("wi-"):
            with contextlib.suppress(Exception):  # a workflow the scene did not start
                await self.temporal.get_workflow_handle(workflow_id).signal(name, payload)


# ───────────────────────── the scene ─────────────────────────


@dataclass
class Scene:
    client: AsyncClient
    project_id: str
    adapters: Any
    bench: Bench
    origins: dict[str, Path]
    gateway: Gateway
    temporal: Any
    deliveries: list[str] = field(default_factory=list)

    @property
    def scm(self) -> Any:
        return self.adapters.scm

    async def file(self) -> dict[str, Any]:
        """The business need, filed from the console without naming a repository."""
        created = await self.client.post(f"/api/v1/projects/{self.project_id}/work-items", json=NEED)
        assert created.status_code == 201, created.text
        item = dict(created.json())
        # The fake tracker holds the work item too, so that the interpreter's state mirror has a ticket.
        from tranibor_core.domain import WorkItemData

        key = item["tracker_key"]
        self.adapters.tracker.items[key] = WorkItemData(key=key, title=item["title"], state="Todo")
        return item

    async def read(self, item_id: str) -> dict[str, Any]:
        read = await self.client.get(f"/api/v1/work-items/{item_id}")
        assert read.status_code == 200, read.text
        return dict(read.json())

    async def webhook(self, event: str, body: dict[str, Any]) -> None:
        self.deliveries.append(f"{event}-{len(self.deliveries)}")
        sent = await self.client.post(
            "/api/v1/webhooks/github",
            content=json.dumps(body).encode(),
            headers={
                "X-GitHub-Event": event,
                "X-GitHub-Delivery": self.deliveries[-1],
                "content-type": "application/json",
            },
        )
        assert sent.status_code == 202, sent.text

    async def check_completed(self, name: str, conclusion: str) -> None:
        """GitHub says the checks of `name`'s pull request completed."""
        pr = self.pull_requests()[name]
        await self.webhook(
            "check_suite",
            {
                "action": "completed",
                "repository": {"full_name": f"{OWNER}/{name}"},
                "check_suite": {
                    "conclusion": conclusion,
                    "head_branch": pr.ref.head,
                    "head_sha": pr.head_sha,
                    "pull_requests": [{"number": pr.ref.number}],
                },
                "sender": {"login": "github-actions"},
            },
        )

    async def merged_on_the_forge(self, name: str) -> None:
        """GitHub says `name`'s pull request was merged, at the commit the forge merged."""
        pr = self.pull_requests()[name]
        await self.webhook(
            "pull_request",
            {
                "action": "closed",
                "repository": {"full_name": f"{OWNER}/{name}"},
                "pull_request": {
                    "number": pr.ref.number,
                    "html_url": pr.ref.url,
                    "head": {"ref": pr.ref.head, "sha": pr.head_sha},
                    "base": {"ref": "main"},
                    "labels": [],
                    "merged": True,
                    "merge_commit_sha": self.scm.merged_at[(pr.ref.repo, pr.ref.number)],
                },
                "sender": {"login": "github-actions"},
            },
        )

    def pull_requests(self) -> dict[str, Any]:
        """The forge's pull requests, by repository name."""
        return {pr.ref.repo.split("/", 1)[1]: pr for pr in self.scm.prs.values()}

    def signals(self, workflow_id: str, kind: str) -> list[dict[str, Any]]:
        return [
            payload
            for target, name, payload in self.gateway.signals
            if target == workflow_id and name == "inbound" and payload.get("type") == kind
        ]

    async def start(self, item: dict[str, Any]) -> Any:
        from tranibor_api.temporal import interpreter_id

        return await self.temporal.client.start_workflow(
            "WorkflowInterpreter",
            {
                "project_id": self.project_id,
                "project_slug": PROJECT["slug"],
                "work_item_id": item["id"],
                "tracker_key": item["tracker_key"],
            },
            id=interpreter_id(str(PROJECT["slug"]), item["tracker_key"]),
            task_queue="test",
        )


@pytest.fixture
async def scene(
    client: AsyncClient,  # noqa: F811 - the API's fixture
    admin: str,  # noqa: F811
    temporal_env: Any,
    tmp_path: Path,
) -> AsyncIterator[Scene]:
    from tranibor_adapters import AdapterSet
    from tranibor_api.temporal import set_temporal
    from tranibor_orchestrator.activities.base import set_adapters_override
    from tranibor_orchestrator.config import reset_settings_cache as reset_orchestrator_cache
    from tranibor_orchestrator.train_client import clear_fake_signals

    reset_orchestrator_cache()
    clear_fake_signals()
    created = await client.post("/api/v1/orgs/northwind/projects", json=PROJECT)
    assert created.status_code == 201, created.text
    origins = {name: _origin(tmp_path / "forge", name) for name in NAMES}
    adapters = AdapterSet.fakes()
    adapters.gateway.auto_usage = True
    bench = Bench(origins, tmp_path / "bench", adapters.scm)
    adapters.executor = bench
    adapters.cd.set_health("platform", "Healthy")
    set_adapters_override(adapters)
    gateway = Gateway(temporal_env.client)
    set_temporal(gateway)
    try:
        yield Scene(
            client=client,
            project_id=str(created.json()["id"]),
            adapters=adapters,
            bench=bench,
            origins=origins,
            gateway=gateway,
            temporal=temporal_env,
        )
    finally:
        set_adapters_override(None)


def _framed(scene: Scene) -> None:
    """The refiner frames the need over the three repositories' folders, and the checker verifies (twice:
    after the implementation, and after the CI sent the work item back)."""
    scene.adapters.executor.queue_result(
        stage_result(
            "field X: stored by the platform, shown by the agents",
            outputs={
                "spec_markdown": "## Spec\n\nField X, stored and shown.",
                "size": "M",
                "risk": "low",
                "allowed_paths": [f"{name}/src/**" for name in NAMES],
            },
        )
    )
    for _ in range(2):
        scene.adapters.executor.queue_result(stage_result("verified"))


async def _to_pull_requests(scene: Scene, handle: Any) -> None:
    """From the inbox to the pull requests: the framing approved, the implementation run, verified."""
    await wait_state(handle, "awaiting_spec_approval")
    await handle.signal("human_decision", {"approved": True, "decided_by": "augustin", "kind": "approval"})
    await wait_state(handle, "pr_open", timeout=120)


async def _gate_verdicts(name: str) -> list[dict[str, Any]]:
    """The verdicts of the gate `name`, as the runs' journals hold them (`gate.outcome`), oldest first."""
    from sqlalchemy import select
    from tranibor_api.db.models import RunEvent
    from tranibor_api.db.session import session_scope
    from tranibor_core.run_journal import GATE_OUTCOME

    async with session_scope(orgs="*") as session:
        rows = await session.execute(
            select(RunEvent.payload).where(RunEvent.type == GATE_OUTCOME).order_by(RunEvent.ts, RunEvent.seq)
        )
        return [dict(p) for p in rows.scalars() if p.get("name") == name]


async def _change_set_rows(item_id: str) -> dict[str, tuple[str, str | None]]:
    from tranibor_api.db.session import session_scope
    from tranibor_api.services.change_requests import change_set

    async with session_scope(orgs="*") as session:
        return {row.repository: (row.state, row.merged_sha) for row in await change_set(session, item_id)}


# ───────────────────────── the ticket, from the need to production ─────────────────────────


async def test_one_need_changes_two_of_three_repositories_and_reaches_production(
    scene: Scene, worker_factory: Any
) -> None:
    item = await scene.file()
    assert "repository" not in item["fields"], "the need names no repository"
    assert item["workspaces"] == NAMES, "absent, the scope is every repository of the project"
    _framed(scene)
    scm = scene.scm

    def green_again(verified_before: int) -> None:
        if verified_before == 1:  # the work item came back from the red CI: the member's CI is green now
            scm.set_checks(scene.pull_requests()[AGENTS].ref, "success")

    scene.bench.on_verify.append(green_again)

    async with worker_factory():
        handle = await scene.start(item)
        await _to_pull_requests(scene, handle)

        # ── the implement stage: three members handed, two pushed, the third untouched ──
        (implemented,) = scene.bench.implemented
        delivery = implemented.stage_input.delivery
        assert delivery is not None and delivery.repositories is not None
        assert [(m.name, m.url, m.path) for m in delivery.repositories] == [
            (name, _url(name), name) for name in NAMES
        ], "the stage input carried the three repositories, each in its own folder"
        assert implemented.outcome.exit_code == 0, implemented.outcome.detail
        pushes = [e["payload"] for e in implemented.client.events if e["type"] == "git.push"]
        assert [(p["repository"], p["ok"]) for p in pushes] == [(PRIMARY, True), (AGENTS, True)]
        pushed = {name: _branches(origin) for name, origin in scene.origins.items()}
        assert pushed[EE] == {}, "nothing pushed to the repository the agent left alone"
        ((branch, primary_head),) = pushed[PRIMARY].items()
        ((agents_branch, agents_head),) = pushed[AGENTS].items()
        written = git("show", f"{branch}:src/platform.py", cwd=scene.origins[PRIMARY])
        assert written == "FIELDS = ['name', 'x']", "what the agent wrote is what the runner pushed"

        # ── one pull request per changed repository, each naming the other ──
        prs = scene.pull_requests()
        assert sorted(prs) == CHANGED, "exactly two pull requests, none for `platform-ee`"
        assert (prs[PRIMARY].ref.head, prs[AGENTS].ref.head) == (branch, agents_branch)
        assert prs[PRIMARY].head_sha == primary_head and prs[AGENTS].head_sha == agents_head
        assert prs[AGENTS].ref.url in prs[PRIMARY].body and prs[PRIMARY].ref.url in prs[AGENTS].body

        # ── the console's work item: its scope, its change set, one link per pull request ──
        page = await scene.read(item["id"])
        assert page["workspaces"] == NAMES
        assert [(m["workspace"], m["url"], m["ref"], m["state"]) for m in page["change_set"]] == [
            (name, prs[name].ref.url, prs[name].ref.head, "open") for name in CHANGED
        ]
        links = [link["url"] for link in page["links"] if link["rel"] == "change_request"]
        assert links == [prs[PRIMARY].ref.url, prs[AGENTS].ref.url], "the lead's first"
        assert page["change_set_state"] == "open"

        # ── the merge's gates judge the whole change: a red CI on the second member fails, naming it ──
        for name in CHANGED:
            scm.submit_review(prs[name].ref, "marie", "approved")
        scm.set_checks(prs[PRIMARY].ref, "success")
        scm.set_checks(prs[AGENTS].ref, "failure")
        await scene.check_completed(AGENTS, "failure")
        # ── back to verification (the CI green there), then the change set merges in order ──
        await wait_until(
            handle,
            "back from verification after the red CI",
            lambda s: scene.bench.verified == 2 and s["state"] in {"pr_open", "merged"},
            timeout=120,
        )
        if (await query_status(handle) or {}).get("state") == "pr_open":
            await scene.check_completed(AGENTS, "success")
        await wait_state(handle, "merged", timeout=120)
        # Judged on each event and on entering `pr_open`: pending while a member's CI had not run, failed
        # while it was red, then green. Every verdict that is not green names the member it comes from.
        verdicts = [(v["passed"], v["pending"], v["detail"]) for v in await _gate_verdicts("ci_green")]
        settled = [(passed, detail) for passed, pending, detail in verdicts if not pending]
        assert settled[-1] == (True, "CI success"), verdicts
        assert set(settled[:-1]) == {(False, f"CI failure in `{AGENTS}`")}, verdicts
        assert all(AGENTS in detail for passed, _, detail in verdicts if not passed), verdicts
        assert scene.bench.verified == 2, "the red CI sent the work item back to verification once"
        assert [ref.repo for ref in scm.merge_queue] == [f"{OWNER}/{AGENTS}", f"{OWNER}/{PRIMARY}"], (
            "the secondary first, the primary last"
        )
        assert scm.merged_at == {
            (f"{OWNER}/{AGENTS}", prs[AGENTS].ref.number): agents_head,
            (f"{OWNER}/{PRIMARY}", prs[PRIMARY].ref.number): primary_head,
        }, "each member merged at the commit the runner pushed and the gates judged"
        assert await _change_set_rows(item["id"]) == {
            PRIMARY: ("merged", primary_head),
            AGENTS: ("merged", agents_head),
        }

        # ── the forge's two merge webhooks: the work item hears `scm.pr.merged` once ──
        workflow_id = handle.id
        await scene.merged_on_the_forge(AGENTS)
        await scene.merged_on_the_forge(PRIMARY)
        merged = scene.signals(workflow_id, "scm.pr.merged")
        assert len(merged) == 1, merged
        boarded = [payload for _, name, payload in scene.gateway.signals if name == "merged"]
        assert [b["work_item_key"] for b in boarded] == [item["tracker_key"]], "the train is boarded once"

        # ── the train deploys it: the ticket is done ──
        await handle.signal(
            "inbound",
            {
                "type": "cd.rollout.completed",
                "source": "argocd",
                "delivery_id": "s58-17",
                "payload": {"env": "prod"},
            },
        )
        outcome = await handle.result()

    assert outcome["state"] == "deployed_prod"
    page = await scene.read(item["id"])
    assert page["state"] == "deployed_prod" and page["state_display"] == "In production"
    assert [(m["workspace"], m["state"]) for m in page["change_set"]] == [
        (PRIMARY, "merged"),
        (AGENTS, "merged"),
    ]
    assert page["change_set_state"] == "merged"
    assert scene.adapters.tracker.items[item["tracker_key"]].state == "Done", "the ticket is done"


async def test_a_refused_primary_leaves_the_change_partially_merged_and_escalates_naming_both(
    scene: Scene, worker_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_adapters.errors import UpstreamError

    item = await scene.file()
    _framed(scene)
    scm = scene.scm
    real = scm.enqueue_merge

    async def refusing_the_primary(ref: Any, sha: str) -> None:
        if ref.repo == f"{OWNER}/{PRIMARY}":
            raise UpstreamError("github", "PUT merge → 405 Pull Request is not mergeable", status_code=405)
        await real(ref, sha)

    monkeypatch.setattr(scm, "enqueue_merge", refusing_the_primary)

    async with worker_factory():
        handle = await scene.start(item)
        await _to_pull_requests(scene, handle)
        prs = scene.pull_requests()
        assert sorted(prs) == CHANGED
        for name in CHANGED:
            scm.set_checks(prs[name].ref, "success")
            scm.submit_review(prs[name].ref, "marie", "approved")
        await scene.check_completed(AGENTS, "success")
        await wait_state(handle, "needs_human", timeout=120)
        await wait_until(handle, "the work item waits for a person", lambda s: s["pending_request"])

        asked = [r for r in await requests_of(_as_fixture(scene, item)) if (r.payload or {}).get("reason")]
        reasons = {r.payload["reason"] for r in asked}
        assert "partially_merged" in reasons, reasons
        question = next(r for r in asked if r.payload["reason"] == "partially_merged").payload["question"]
        assert f"Merged, and never reverted: `{AGENTS}`" in question and prs[AGENTS].ref.url in question
        assert f"Not merged: `{PRIMARY}` ({prs[PRIMARY].ref.url})" in question
        assert "405" in question
        assert [ref.repo for ref in scm.merge_queue] == [f"{OWNER}/{AGENTS}"], "the agents' merge stays"

        page = await scene.read(item["id"])
        assert page["state"] == "needs_human"
        assert [(m["workspace"], m["state"]) for m in page["change_set"]] == [
            (PRIMARY, "open"),
            (AGENTS, "merged"),
        ]
        assert page["change_set_state"] == "partially_merged"
        await handle.signal("control", {"action": "stop"})
        await handle.result()


def _as_fixture(scene: Scene, item: dict[str, Any]) -> Fixture:
    return Fixture(
        project_id=scene.project_id,
        project_slug=str(PROJECT["slug"]),
        work_item_id=item["id"],
        tracker_key=item["tracker_key"],
        adapters=scene.adapters,
    )
