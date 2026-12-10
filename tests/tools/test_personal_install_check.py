"""`tools/personal_install_check.py` (S89-32): the driver of the personal-install job, without Docker.

The job proves the real thing on a runner with Docker. What is proven here is what the job's verdict is
made of: a door that follows the console's routes, played in process, and the pieces the job builds: the
manifest naming the images, the scripted agent the runner launches, and each refusal that must turn the
job red (a run placed elsewhere, an item that stops, a token that reaches a container).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import urllib.parse
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_api.services.personal_spaces import personal_slug
from tranibor_cli.local import release
from tranibor_contracts import StageResult

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location(
    "personal_install_check", ROOT / "tools" / "personal_install_check.py"
)
assert _spec and _spec.loader
check = importlib.util.module_from_spec(_spec)
sys.modules["personal_install_check"] = check
_spec.loader.exec_module(check)
OWNER = "user-1"
OWNER_EMAIL = "owner@personal.invalid"
ABSENT = object()
WORKFLOW = (
    ROOT
    / "apps/api/tests/fixtures/personal-assistant/templates/personal-request/workflows/personal-request.yaml"
)


class Door:
    """The routes `drive` calls, with the states of `personal-request`: each approval moves the item on."""

    def __init__(
        self,
        *,
        executed_at: str = "outpost:abc",
        credential: Any = "subscription",
        stuck_in: str | None = None,
        orgs: int = 1,
        runs: list[dict[str, Any]] | None = None,
        decided_by: Any = OWNER_EMAIL,
        decision: Any = None,
        decision_status: int = 202,
        filing_status: int = 201,
        set_cookie: bool = True,
    ) -> None:
        self.state = "awaiting_brief_approval"
        self.executed_at = executed_at
        self.credential = credential
        self.runs = runs
        self.decided_by = decided_by
        # The mark the API writes on a sole member's decision (`personal_installation.decided_alone`).
        self.decision = {"sole_member": True, "rule_asked": ["group"]} if decision is None else decision
        self.decision_status = decision_status
        self.filing_status = filing_status
        self.set_cookie = set_cookie
        self.stuck_in = stuck_in
        self.orgs = orgs
        self.decisions: list[str | None] = []
        self.tickets: list[str] = []
        self.signed = False

    def answer(self, method: str, path: str, body: dict[str, Any], cookie: str | None) -> tuple[int, Any]:
        if path == "/api/v1/auth/owner":
            self.tickets.append(body["ticket"])
            self.signed = body["ticket"].startswith("t-")
            return (204, None) if self.signed else (401, None)
        if not cookie:
            return 401, None
        if path == "/api/v1/me":
            orgs = [{"org": f"org{n}", "role": "owner"} for n in range(self.orgs)]
            return 200, {"id": OWNER, "email": OWNER_EMAIL, "memberships": orgs}
        if path == f"/api/v1/projects/org0:{personal_slug(OWNER)}/work-items" and method == "POST":
            if self.filing_status != 201:
                return self.filing_status, {"detail": "no"}
            return 201, {"id": "w1", "tracker_key": "PERS-1", "state": "inbox"}
        if path == "/api/v1/work-items/w1":
            return 200, {"id": "w1", "state": self.stuck_in or self.state}
        if path == "/api/v1/work-items/w1/runs":
            if self.runs is not None:
                return 200, {"items": self.runs}
            return 200, {
                "items": [{"id": "r1", "executed_at": self.executed_at, "credential": self.credential}]
            }
        if path == "/api/v1/work-items/w1/decisions":
            if self.decision_status != 202:
                return self.decision_status, {"detail": "no"}
            self.decisions.append(body.get("kind"))
            self.state = {"awaiting_brief_approval": "awaiting_acceptance", "awaiting_acceptance": "done"}[
                self.state
            ]
            answer: dict[str, Any] = {"id": "hr", "decision": self.decision}
            if self.decided_by is not ABSENT:
                answer["decided_by"] = self.decided_by
            return 202, answer
        return 404, None


@pytest.fixture
def serve() -> Iterator[Any]:
    servers: list[ThreadingHTTPServer] = []

    def start(door: Door) -> check.Console:
        class Handler(BaseHTTPRequestHandler):
            def _go(self) -> None:
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else {}
                cookie = (self.headers.get("Cookie") or "").removeprefix(f"{check.SESSION_COOKIE}=") or None
                status, payload = door.answer(self.command, self.path, body, cookie)
                self.send_response(status)
                if self.path == "/api/v1/auth/owner" and status == 204 and door.set_cookie:
                    self.send_header("Set-Cookie", f"{check.SESSION_COOKIE}=s; Secure; HttpOnly")
                data = b"" if payload is None else json.dumps(payload).encode()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _go  # noqa: N815

            def log_message(self, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return check.Console(f"http://127.0.0.1:{server.server_address[1]}")

    yield start
    for server in servers:
        server.shutdown()


def _drive(console: check.Console, **kw: Any) -> list[str]:
    return check.drive(console, lambda: "t-ticket", stage_timeout=1, sleep=lambda _s: None, **kw)


def test_a_request_goes_from_the_owner_s_ticket_to_done(serve: Any) -> None:
    door = Door()
    held = _drive(serve(door))
    assert door.decisions == ["approve", "approve"], (
        "the one person decides twice, the brief then the deliverable"
    )
    assert held[-1] == "the item is `done`"
    assert len(door.tickets) == 3, "a fresh sign-in at the start and before each decision"


def test_a_run_placed_off_the_owner_s_runner_fails_the_check(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="not on the owner's runner and subscription"):
        _drive(serve(Door(executed_at="platform")))


def test_an_item_that_stops_fails_naming_its_state(serve: Any) -> None:
    ticks = iter(range(100))
    with pytest.raises(check.CheckError, match="went to `needs_human`"):
        check.drive(
            serve(Door(stuck_in="needs_human")), lambda: "t-x", stage_timeout=5, clock=lambda: next(ticks),
            sleep=lambda _s: None,
        )  # fmt: skip


@pytest.mark.parametrize("state", ["needs_human", "abandoned"])
def test_a_stopped_item_fails_at_once_not_at_the_deadline(serve: Any, state: str) -> None:
    calls = iter([0.0])  # the deadline is read once; a second read means it went on waiting

    def clock() -> float:
        try:
            return next(calls)
        except StopIteration:
            raise AssertionError("the wait went on past a state that never ends well") from None

    with pytest.raises(check.CheckError, match=f"went to `{state}`"):
        check.drive(
            serve(Door(stuck_in=state)), lambda: "t-x", stage_timeout=5, clock=clock, sleep=lambda _s: None
        )  # fmt: skip


def test_an_item_that_never_arrives_times_out(serve: Any) -> None:
    ticks = iter(range(0, 1000, 3))
    with pytest.raises(check.CheckError, match="after 5 s, expected"):
        check.drive(
            serve(Door(stuck_in="inbox")), lambda: "t-x", stage_timeout=5, clock=lambda: float(next(ticks)),
            sleep=lambda _s: None,
        )  # fmt: skip


@pytest.mark.parametrize("credential", ["api_key", None])
def test_a_run_on_another_credential_fails_the_check(serve: Any, credential: str | None) -> None:
    with pytest.raises(check.CheckError, match="not on the owner's runner and subscription"):
        _drive(serve(Door(credential=credential)))


def test_an_item_with_no_run_fails_the_check(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="with 0 runs"):
        _drive(serve(Door(runs=[])))


def test_a_refused_decision_fails_the_check(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="approval answered 403"):
        _drive(serve(Door(decision_status=403)))


def test_a_refused_filing_fails_the_check(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="filing the request answered 500"):
        _drive(serve(Door(filing_status=500)))


def test_a_ticket_accepted_without_a_session_fails_the_check(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="refused the owner's ticket"):
        _drive(serve(Door(set_cookie=False)))


@pytest.mark.parametrize(
    "decided_by", ["someone@else.invalid", None, ABSENT], ids=["another", "null", "absent"]
)
def test_an_approval_not_recorded_for_the_owner_fails_the_check(serve: Any, decided_by: Any) -> None:
    with pytest.raises(check.CheckError, match="not recorded for the owner"):
        _drive(serve(Door(decided_by=decided_by)))


@pytest.mark.parametrize(
    "decision",
    [{}, {"sole_member": False}, {"rule_asked": ["group"]}, "sole_member"],
    ids=["empty", "false", "no-mark", "not-a-dict"],
)
def test_an_approval_without_the_sole_member_mark_fails_the_check(serve: Any, decision: Any) -> None:
    with pytest.raises(check.CheckError, match="sole member"):
        _drive(serve(Door(decision=decision)))


def test_a_refused_ticket_fails_the_check(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="refused the owner's ticket"):
        check.drive(serve(Door()), lambda: "bad", stage_timeout=1, sleep=lambda _s: None)


def test_two_organisations_are_not_a_personal_installation(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="2 organisations"):
        _drive(serve(Door(orgs=2)))


def test_the_token_is_found_in_an_inspect_in_each_form_it_may_take() -> None:
    token = check.FAKE_SUBSCRIPTION
    assert check.holders_of(token, json.dumps([{"Env": [f"X={token}"]}]))
    # A token with characters JSON escapes and a URL quotes: the three forms differ, each is found alone.
    odd = 'a"b/c+d'
    assert check.holders_of(odd, "x " + odd + " y")
    assert check.holders_of(odd, json.dumps({"Env": [f"X={odd}"]}))
    assert check.holders_of(odd, "https://h/?t=" + urllib.parse.quote(odd, safe=""))
    assert not check.holders_of(odd, "nothing here")
    assert not check.holders_of(token, json.dumps([{"Env": ["X=sk-ant-oat01-other"]}]))
    assert re.fullmatch(r"sk-ant-oat01-[0-9a-f]{128}", token), "the shape the runner's login accepts"


def test_the_manifest_names_every_image_the_cli_resolves() -> None:
    digests = {check.image_ref(c, "1.2.3"): "sha256:" + f"{i}" * 64 for i, c in enumerate(check.IMAGES)}
    manifest = check.manifest_for("1.2.3", digests.__getitem__)
    needed = release.components()
    assert set(manifest["images"]) == set(needed), "an image the bundle runs the manifest does not name"
    assert release._from_manifest(manifest, "1.2.3", needed)  # the CLI accepts it


def test_an_image_id_is_not_a_digest() -> None:
    with pytest.raises(check.CheckError, match="no manifest digest"):
        check.manifest_for("1.2.3", lambda _ref: "sha256:short")


def test_the_images_are_built_as_the_ci_images_job_builds_them() -> None:
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    matrix = {
        e["image"] + ":" + str(e.get("target")): e["file"]
        for e in ci["jobs"]["images"]["strategy"]["matrix"]["include"]
    }
    for component, (dockerfile, target) in check.IMAGES.items():
        built = component if target is None else target
        assert matrix[f"{component}:{target}"] == dockerfile, built
    argv = check.build_argv("orchestrator", "1.2.3")
    assert argv[-3:-1] == ["--target", "worker"] and "tranibor-orchestrator:1.2.3" in " ".join(argv)


def test_the_shim_is_the_adapter_and_plays_the_acp_protocol(tmp_path: Path) -> None:
    shim = check.agent_shim(tmp_path / "bin")
    assert shim.name == "claude-agent-acp"
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 1}}
    done = subprocess.run(
        [str(shim)], input=json.dumps(hello) + "\n", capture_output=True, text=True, timeout=30, check=False
    )
    first = json.loads(done.stdout.splitlines()[0])
    assert first["id"] == 1 and "result" in first, done.stderr


def test_what_the_agent_writes_meets_the_workflow_s_gates() -> None:
    result = check.SCENARIO["turns"][0]["result"]
    outputs = StageResult.model_validate(result).outputs
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    gates = {
        t["id"]: next(g for g in t["gates"] if isinstance(g, dict))["params"]["patterns"]
        for t in workflow["transitions"]
        if t.get("gates")
    }
    for transition, patterns in gates.items():
        for output, patterns_of in patterns.items():
            assert all(re.search(p, getattr(outputs, output)) for p in patterns_of), (transition, output)


def test_run_check_wires_the_token_the_ticket_and_the_inspect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[dict[str, Any]] = []

    def fake_cli(tranibor: Any, data_dir: Path, *args: str, **kw: Any) -> subprocess.CompletedProcess[str]:
        calls.append({"tranibor": list(tranibor), "data_dir": data_dir, "args": args, **kw})
        out = "http://127.0.0.1:8700/#a-ticket\n" if args[:1] == ("open",) else ""
        return subprocess.CompletedProcess([], 0, out, "")

    seen: dict[str, Any] = {}

    def fake_drive(console: Any, ticket: Any, **kw: Any) -> list[str]:
        seen.update(ticket=ticket(), timeout=kw["stage_timeout"], base=console.base_url)
        return ["held"]

    monkeypatch.setenv("TRANIBOR_VERSION", "9.9.9")
    monkeypatch.setattr(check, "cli", fake_cli)
    monkeypatch.setattr(check, "drive", fake_drive)
    monkeypatch.setattr(check, "port_of", lambda _d: 8701)
    inspected = ["[]"]
    monkeypatch.setattr(check, "platform_inspect", lambda *_a: inspected[0])
    data = tmp_path / "data"
    args = argparse.Namespace(
        tranibor="uv run tranibor", data_dir=str(data), email="o@x.invalid", port=8702, stage_timeout=7.0
    )

    assert check.run_check(args) == 0

    assert [c["args"][0] for c in calls] == ["init", "up", "runner", "open"]
    init, up, login, opened = calls
    assert all(c["tranibor"] == ["uv", "run", "tranibor"] and c["data_dir"] == data.resolve() for c in calls)
    assert init["args"][-4:] == ("--email", "o@x.invalid", "--port", "8702")
    for call in (up, login):
        # The runs start in the runner image (`runs.mode: docker`): an adapter on the host's PATH is never
        # started, and the one in the image is `images`' (#3011).
        assert call["env"]["PATH"] == os.environ["PATH"], "nothing is put on the runner's PATH"
        assert "TRANIBOR_VERSION" not in call["env"], "the CLI resolves the images from its own manifest"
    assert not (tmp_path / "data-agent").exists()
    assert login["args"][:3] == ("runner", "login", "claude")
    assert login["stdin"] == check.FAKE_SUBSCRIPTION + "\n", "the token goes on standard input"
    assert check.FAKE_SUBSCRIPTION not in " ".join(a for c in calls for a in c["args"]), "never in argv"
    assert opened["args"] == ("open", "--print-url")
    assert seen == {"ticket": "a-ticket", "timeout": 7.0, "base": "http://127.0.0.1:8701"}
    assert "no `docker inspect`" in capsys.readouterr().out

    inspected[0] = json.dumps([{"Env": ["X=" + check.FAKE_SUBSCRIPTION]}])
    with pytest.raises(check.CheckError, match="in the `docker inspect`"):
        check.run_check(args)


def test_run_check_names_a_missing_runner_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_cli(_t: Any, _d: Path, *args: str, **_kw: Any) -> subprocess.CompletedProcess[str]:
        if args[0] == "up":
            return subprocess.CompletedProcess([], 1, "", "the API serves no runner manifest")
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(check, "cli", fake_cli)
    args = argparse.Namespace(
        tranibor="t", data_dir=str(tmp_path / "d"), email="o@x.invalid", port=1, stage_timeout=1.0
    )
    with pytest.raises(check.CheckError, match=r"S89-26b"):
        check.run_check(args)


def test_the_api_image_can_carry_the_runner_it_serves(tmp_path: Path) -> None:
    # The desktop app's runner is its own sidecar (S89-49): the stack it starts must serve that very file at
    # `/downloads/outpost/`, or `tranibor local up --runner-binary` refuses it against the manifest. Only the
    # image that serves it is given the build context (`docker/api.Dockerfile`'s `outpost` stage).
    plain = check.build_argv("api", "1.2.3")
    assert "--build-context" not in plain
    bundled = check.build_argv("api", "1.2.3", outpost_dir=tmp_path)
    assert bundled[bundled.index("--build-context") + 1] == f"outpost={tmp_path}"
    assert "--build-context" in check.build_argv("orchestrator", "1.2.3", outpost_dir=tmp_path)
    for component in ("web", "outpost", "relay"):
        assert "--build-context" not in check.build_argv(component, "1.2.3", outpost_dir=tmp_path)


def test_images_command_hands_the_runner_directory_to_the_builds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The wiring of `images --outpost-dir` (argparse, then `main`) and not only `build_argv`: dropping either
    # leaves the API image without the runner the app carries.
    builds: list[list[str]] = []

    def fake_run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        builds.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(check.subprocess, "run", fake_run)
    assert check.main(["images", "--version", "1.2.3", "--outpost-dir", str(tmp_path)]) == 0
    bundled = [build for build in builds if "--build-context" in build]
    assert {build[build.index("-t") + 1] for build in bundled} == {
        check.image_ref("api", "1.2.3"),
        check.image_ref("orchestrator", "1.2.3"),
    }
    assert all(build[build.index("--build-context") + 1] == f"outpost={tmp_path}" for build in bundled)
    builds.clear()
    assert check.main(["images", "--version", "1.2.3"]) == 0
    assert builds and all("--build-context" not in build for build in builds)


def test_the_runs_start_in_the_runner_image_the_outpost_names() -> None:
    # `tranibor local up` writes `runs.mode: docker` and no `runs.image`: the outpost starts each run in the
    # runner image of its own release, by tag. The check builds that very tag, or the runs start in the
    # published image, whose adapter is the vendor's and signs the fake subscription out (exit 76, #3011).
    from tranibor_outpost.runhost_docker import default_image

    assert check.image_ref("runner", "1.2.3") == default_image("1.2.3")
    argv = check.runner_build_argv("1.2.3")
    assert argv[argv.index("-f") + 1] == check.RUNNER_DOCKERFILE
    assert (ROOT / check.RUNNER_DOCKERFILE).is_file()
    assert argv[argv.index("-t") + 1] == default_image("1.2.3") and argv[-1] == "."


def test_images_builds_the_runner_then_the_scripted_agent_over_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    builds: list[list[str]] = []
    layers: list[str] = []

    def fake_run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        builds.append(argv)
        if "-f" not in argv:
            layers.append((Path(argv[-1]) / "Dockerfile").read_text(encoding="utf-8"))
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(check.subprocess, "run", fake_run)
    assert check.main(["images", "--version", "1.2.3"]) == 0
    runner = check.image_ref("runner", "1.2.3")
    tags = [build[build.index("-t") + 1] for build in builds]
    assert tags[: len(check.IMAGES)] == [check.image_ref(c, "1.2.3") for c in check.IMAGES]
    assert tags[len(check.IMAGES) :] == [runner, runner], "the runner from this tree, then the layer over it"
    assert builds[-2] == check.runner_build_argv("1.2.3")
    (layer,) = layers
    assert layer.splitlines()[0] == f"FROM {runner}"

    builds.clear()
    layers.clear()
    assert check.main(["scripted-runner", "--version", "4.5.6"]) == 0
    (only,) = builds
    assert only[only.index("-t") + 1] == check.image_ref("runner", "4.5.6"), "the release's runner, overlaid"
    assert layers[0].splitlines()[0] == f"FROM {check.image_ref('runner', '4.5.6')}"


def test_a_runner_image_that_does_not_build_fails_the_check(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(argv, 1 if "-f" not in argv else 0)

    monkeypatch.setattr(check.subprocess, "run", fake_run)
    assert check.main(["scripted-runner", "--version", "1.2.3"]) == 1
    monkeypatch.setattr(
        check.subprocess,
        "run",
        lambda argv, **_k: subprocess.CompletedProcess(argv, int(check.RUNNER_DOCKERFILE in argv)),
    )
    assert check.main(["images", "--version", "1.2.3"]) == 1


def test_the_scripted_layer_replaces_the_adapter_for_the_agent_s_uid(tmp_path: Path) -> None:
    context = check.scripted_runner_context(tmp_path / "ctx", "base:1")
    dockerfile = (context / "Dockerfile").read_text(encoding="utf-8")
    lines = dockerfile.splitlines()
    assert lines[0] == "FROM base:1" and lines[1] == "USER 0" and lines[-1] == "USER 1000"
    # Both names a stage may launch, linked where the image's `PATH` finds them first.
    for name in ("claude-agent-acp", "claude-code-acp"):
        assert f"{check.SCRIPTED_AGENT_DIR}/claude-agent-acp /usr/local/bin/{name}" in dockerfile
    # The agent's own container runs it as another uid (ADR 0146): readable and executable by all.
    assert "chmod 0755" in dockerfile and "chmod 0644" in dockerfile
    assert (context / "fake_agent.py").read_bytes() == check.FAKE_AGENT.read_bytes()
    script = (context / "claude-agent-acp").read_text(encoding="utf-8")
    assert f"python3 {check.SCRIPTED_AGENT_DIR}/fake_agent.py" in script
    assert "/home/" not in script and sys.executable not in script, "nothing of this machine in the image"
    # The same script, pointed at this machine's copy, plays the protocol with the check's scenario.
    local = script.replace(f"{check.SCRIPTED_AGENT_DIR}/fake_agent.py", str(context / "fake_agent.py"))
    (tmp_path / "local").write_text(local, encoding="utf-8")
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": 1}}
    done = subprocess.run(
        ["sh", str(tmp_path / "local")],
        input=json.dumps(hello) + "\n",
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert json.loads(done.stdout.splitlines()[0])["id"] == 1, done.stderr
    command = shlex.split(script.splitlines()[1].removeprefix("exec "))
    assert command[1] == "FAKE_AGENT_SCRIPT=" + json.dumps(check.SCENARIO), "the check's scenario"
