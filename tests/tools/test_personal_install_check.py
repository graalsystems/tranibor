"""`tools/personal_install_check.py` (S89-32): the driver of the personal-install job, without Docker.

The job proves the real thing on a runner with Docker. What is proven here is what the job's verdict is
made of: a door that follows the console's routes, played in process, and the pieces the job builds: the
manifest naming the images, the scripted agent the runner launches, and each refusal that must turn the
job red (a run placed elsewhere, an item that stops, a token that reaches a container).
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import threading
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
WORKFLOW = (
    ROOT
    / "apps/api/tests/fixtures/personal-assistant/templates/personal-request/workflows/personal-request.yaml"
)


class Door:
    """The routes `drive` calls, with the states of `personal-request`: each approval moves the item on."""

    def __init__(
        self, *, executed_at: str = "outpost:abc", stuck_in: str | None = None, orgs: int = 1
    ) -> None:
        self.state = "awaiting_brief_approval"
        self.executed_at = executed_at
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
            return 200, {"id": OWNER, "memberships": orgs}
        if path == f"/api/v1/projects/org0:{personal_slug(OWNER)}/work-items" and method == "POST":
            return 201, {"id": "w1", "tracker_key": "PERS-1", "state": "inbox"}
        if path == "/api/v1/work-items/w1":
            return 200, {"id": "w1", "state": self.stuck_in or self.state}
        if path == "/api/v1/work-items/w1/runs":
            return 200, {
                "items": [{"id": "r1", "executed_at": self.executed_at, "credential": "subscription"}]
            }
        if path == "/api/v1/work-items/w1/decisions":
            self.decisions.append(body.get("kind"))
            self.state = {"awaiting_brief_approval": "awaiting_acceptance", "awaiting_acceptance": "done"}[
                self.state
            ]
            return 202, {"id": "hr", "decided_by": OWNER}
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
                if self.path == "/api/v1/auth/owner" and status == 204:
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
    with pytest.raises(check.CheckError, match="needs_human"):
        check.drive(
            serve(Door(stuck_in="needs_human")), lambda: "t-x", stage_timeout=5, clock=lambda: next(ticks),
            sleep=lambda _s: None,
        )  # fmt: skip


def test_an_item_that_never_arrives_times_out(serve: Any) -> None:
    ticks = iter(range(0, 1000, 3))
    with pytest.raises(check.CheckError, match="after 5 s, expected"):
        check.drive(
            serve(Door(stuck_in="inbox")), lambda: "t-x", stage_timeout=5, clock=lambda: float(next(ticks)),
            sleep=lambda _s: None,
        )  # fmt: skip


def test_a_refused_ticket_fails_the_check(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="refused the owner's ticket"):
        check.drive(serve(Door()), lambda: "bad", stage_timeout=1, sleep=lambda _s: None)


def test_two_organisations_are_not_a_personal_installation(serve: Any) -> None:
    with pytest.raises(check.CheckError, match="2 organisations"):
        _drive(serve(Door(orgs=2)))


def test_the_token_is_found_in_an_inspect_in_each_form_it_may_take() -> None:
    token = check.FAKE_SUBSCRIPTION
    assert check.holders_of(token, json.dumps([{"Env": [f"X={token}"]}]))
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
