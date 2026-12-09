"""The personal runner beside the stack (S89-29, ADR 0243 §3-§5): fetched and verified at the stack's
version, its policy written from the key `init` generated, enrolled as the owner with the fingerprint the
daemon reports, started, stopped first by `down`, and signed in to a vendor through standard input only.

Nothing real runs: the stack's door is a loopback HTTP server that answers what the API answers (the
downloads, the owner's ticket, `/me/runners`), the runner is a script that stands in for `tranibor-outpost`
and records what it was given, and `docker` is the harness's fake.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import jsonschema
import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from local_harness import install
from tranibor_cli.local import envfile, release, runner
from tranibor_cli.main import app
from tranibor_core.owner_ticket import verify_owner_ticket
from tranibor_core.subscription_credentials import SUBSCRIPTION_VARIABLES
from typer.testing import CliRunner

VERSION = "1.2.3"
ROOT = Path(__file__).resolve().parents[3]
POLICY_SCHEMA = json.loads(
    (ROOT / "packages/contracts/schemas/outpost-policy.schema.json").read_text(encoding="utf-8")
)
FINGERPRINT = "SHA256:" + "A" * 43
OTHER_FINGERPRINT = "SHA256:" + "B" * 43
TOKEN = "sk-ant-oat01-" + "Q" * 60
ENROLMENT_TOKEN = "enrol-" + "Z" * 30
INSTANCE = "inst-0001"

#: What stands in for `tranibor-outpost`. It records each call in `$FAKE_RUNNER_LOG`, keeps its identity in
#: the `--state-dir` it is given, and answers what `tranibor local` reads: `doctor --json`, `enrol`, `run`,
#: `personal`.
RUNNER = """#!{python}
import json, os, signal, sys, time
argv = sys.argv[1:]
log = os.environ["FAKE_RUNNER_LOG"]
state = argv[argv.index("--state-dir") + 1] if "--state-dir" in argv else ""
verb = next((a for a in argv if a in ("doctor", "enrol", "run", "personal")), None)
record = {{"argv": argv, "verb": verb, "env_names": sorted(os.environ),
          "leaked": [k for k, v in os.environ.items() if "ZZZZZZZZZZ" in v or "QQQQQQQQQQ" in v]}}
identity = os.path.join(state, "identity", "instance.json")
if verb == "doctor":
    if os.path.exists(identity):
        enrolled = json.load(open(identity))
        detail = "{fingerprint}, instance " + enrolled["instance_id"] + " of personal/runner"
    else:
        detail = "no key yet"
    print(json.dumps({{"ok": True, "checks": [{{"name": "identity", "status": "ok", "detail": detail}}]}}))
elif verb == "enrol":
    token_file = argv[argv.index("--token-file") + 1]
    record["token_file_mode"] = oct(os.stat(token_file).st_mode & 0o777)
    record["token_read"] = open(token_file).read().strip()
    os.makedirs(os.path.dirname(identity), exist_ok=True)
    json.dump({{"instance_id": "{instance}"}}, open(identity, "w"))
    print("Enrolled as instance {instance} of outpost personal/runner: pending.")
    print("Fingerprint of this instance's signing key:")
    print("")
    print("    " + os.environ.get("FAKE_DAEMON_FINGERPRINT", "{fingerprint}"))
    if os.environ.get("FAKE_TWO_FINGERPRINTS"):
        print("    SHA256:" + "C" * 43)
    if os.environ.get("FAKE_ECHO_WARNING"):
        print("tranibor-outpost: WARNING: the answer echoed another fingerprint", file=sys.stderr)
elif verb == "run":
    open(os.path.join(state, "running"), "w").write(str(os.getpid()))
    def term(*_):
        open(os.path.join(state, "stopped"), "w").write(open(log).read().count("\\n").__str__())
        sys.exit(0)
    signal.signal(signal.SIGTERM, term)
    with open(log, "a") as out:
        out.write(json.dumps(record) + "\\n")
    while True:
        time.sleep(0.05)
elif verb == "personal":
    record["stdin"] = sys.stdin.read()
if verb != "run":
    with open(log, "a") as out:
        out.write(json.dumps(record) + "\\n")
"""


def runner_bytes(version: str = VERSION) -> bytes:
    return (
        RUNNER.format(python=sys.executable, fingerprint=FINGERPRINT, instance=INSTANCE) + f"# {version}\n"
    ).encode()


def machine() -> tuple[str, str]:
    return runner.target()


class Door:
    """The stack's loopback door, as far as the runner's setup reaches it."""

    def __init__(self, owner_pub: Path | None = None) -> None:
        self.files: dict[str, bytes] = {}
        self.manifest: dict[str, Any] = {}
        self.calls: list[tuple[str, str, dict[str, Any] | None]] = []
        self.instances: list[dict[str, Any]] = []
        self.door_fingerprint = FINGERPRINT
        self.owner_pub = owner_pub
        self.cookie = "session-" + "c" * 20
        self.approved_with: list[str] = []
        self.manifest_status = 200
        self.manifest_redirect = False
        self.ticket_status = 204
        self.logouts = 0
        self.server: ThreadingHTTPServer | None = None

    def serve(self, version: str, content: bytes) -> None:
        system, arch = machine()
        name = f"tranibor-outpost-{system}-{arch}"
        self.files[name] = content
        self.manifest = {
            "version": version,
            "files": [
                {
                    "name": name,
                    "os": system,
                    "arch": arch,
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "size": len(content),
                }
            ],
        }

    def start(self, port: int) -> None:  # noqa: C901 - one handler, one branch per route
        door = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_: object) -> None:
                return

            def _send(self, code: int, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
                self.send_response(code)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _body(self) -> dict[str, Any] | None:
                length = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(length)) if length else None

            def _signed_in(self) -> bool:
                return f"tranibor_session={door.cookie}" in (self.headers.get("Cookie") or "")

            def do_GET(self) -> None:
                path = urlsplit(self.path).path
                door.calls.append(("GET", path, None))
                if path == "/downloads/outpost/manifest.json" and door.manifest_redirect:
                    self._send(302, headers={"Location": "/elsewhere/manifest.json"})
                elif path in ("/downloads/outpost/manifest.json", "/elsewhere/manifest.json"):
                    self._send(door.manifest_status, json.dumps(door.manifest).encode())
                elif path.startswith("/downloads/outpost/") and path.rsplit("/", 1)[1] in door.files:
                    self._send(200, door.files[path.rsplit("/", 1)[1]])
                elif path == "/api/v1/me/runners" and self._signed_in():
                    items = [{"org": "personal", "online": True, "instances": door.instances}]
                    self._send(200, json.dumps({"items": items if door.instances else []}).encode())
                else:
                    self._send(404)

            def do_POST(self) -> None:
                path, body = urlsplit(self.path).path, self._body()
                door.calls.append(("POST", path, body))
                if path == "/api/v1/auth/owner":
                    assert door.owner_pub is not None and body is not None
                    verify_owner_ticket(body["ticket"], door.owner_pub.read_bytes())
                    self._send(
                        door.ticket_status,
                        headers={"Set-Cookie": f"tranibor_session={door.cookie}; HttpOnly; Path=/"},
                    )
                elif not self._signed_in():
                    self._send(401)
                elif path == "/api/v1/auth/logout":
                    door.logouts += 1
                    self._send(204)
                elif path == "/api/v1/me/runners/personal/enrolments":
                    door.instances = [
                        {
                            "id": INSTANCE,
                            "status": "pending",
                            "fingerprint": door.door_fingerprint,
                            "online": False,
                            "providers": [],
                        }
                    ]
                    self._send(201, json.dumps({"id": "enr-1", "token": ENROLMENT_TOKEN}).encode())
                elif path == f"/api/v1/me/runners/instances/{INSTANCE}/approval":
                    assert body is not None
                    door.approved_with.append(body["fingerprint"])
                    door.instances[0]["status"] = "active"
                    door.instances[0]["online"] = True
                    self._send(200, json.dumps(door.instances[0]).encode())
                else:
                    self._send(404)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()

    def paths(self, method: str) -> list[str]:
        return [p for m, p, _ in self.calls if m == method]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def stack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Any:  # a door, an initialised data directory, the fakes
    fakes = install(tmp_path, monkeypatch)
    monkeypatch.setattr("tranibor_cli.local.__version__", VERSION)
    monkeypatch.setattr("tranibor_cli.local.POLL_S", 0.0)
    monkeypatch.setattr(
        release,
        "shipped_manifest",
        lambda: {
            "version": VERSION,
            "images": dict.fromkeys(
                ("api", "orchestrator", "web", "outpost", "relay"), "sha256:" + "ab" * 32
            ),
        },
    )
    monkeypatch.setenv("FAKE_RUNNER_LOG", str(tmp_path / "runner.jsonl"))
    monkeypatch.setattr(runner, "STOP_WAIT_S", 10.0)
    data = tmp_path / "data"
    port = free_port()
    done = CliRunner().invoke(
        app, ["local", "init", "--email", "owner@example.org", "--port", str(port), "--data-dir", str(data)]
    )
    assert done.exit_code == 0, done.output
    door = Door(data / "owner.pub")
    door.serve(VERSION, runner_bytes())
    door.start(port)
    started: list[int] = []
    yield door, data, fakes, started
    door.stop()
    for pid in [runner.running_pid(runner_layout(data))]:
        if pid:
            os.kill(pid, signal.SIGKILL)


def runner_layout(data: Path) -> Any:
    from tranibor_cli.local.paths import Layout

    return Layout(data.resolve())


def cli(*args: str, data: Path, **kwargs: Any) -> Any:
    return CliRunner().invoke(app, ["local", *args, "--data-dir", str(data)], **kwargs)


def calls(tmp_path_log: str) -> list[dict[str, Any]]:
    path = Path(tmp_path_log)
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def runner_calls(verb: str) -> list[dict[str, Any]]:
    return [c for c in calls(os.environ["FAKE_RUNNER_LOG"]) if c["verb"] == verb]


def up(data: Path, *extra: str) -> Any:
    return cli("up", *extra, data=data)


# ───────────────────────────── the binary ─────────────────────────────


def test_up_downloads_the_runner_at_the_stacks_version_and_makes_it_executable(stack: Any) -> None:
    _door, data, _, _ = stack
    done = up(data)
    assert done.exit_code == 0, done.output
    binary = data / "runner" / "bin" / "tranibor-outpost"
    assert binary.read_bytes() == runner_bytes()
    assert binary.stat().st_mode & stat.S_IXUSR
    assert (data / "runner" / "bin").stat().st_mode & 0o777 == 0o700
    assert json.loads((data / "runner" / "installed.json").read_text())["version"] == VERSION
    assert not list((data / "runner" / "bin").glob("*.part")), "no staged file is left"


def test_a_binary_whose_digest_differs_is_refused(stack: Any) -> None:
    door, data, _, _ = stack
    name = next(iter(door.files))
    door.files[name] = runner_bytes()[:-1] + b"X"  # same size, other bytes: only the digest tells
    done = up(data)
    assert done.exit_code == 1
    assert "does not match" in done.output and "the stack is running; the runner is not" in done.output
    assert not (data / "runner" / "bin" / "tranibor-outpost").exists(), "nothing was installed"
    assert not list((data / "runner" / "bin").glob("*.part")), "the staged file is deleted"
    assert runner_calls("run") == [] and runner_calls("enrol") == []
    assert door.paths("POST") == [], "no sign-in, no enrolment: nothing ran"


def test_a_runner_of_another_version_is_refused(stack: Any) -> None:
    door, data, _, _ = stack
    door.manifest["version"] = "9.9.9"
    done = up(data)
    assert done.exit_code == 1
    assert "9.9.9" in done.output and "not 1.2.3" in done.output
    assert not (data / "runner" / "bin" / "tranibor-outpost").exists()
    assert all(not p.startswith("/downloads/outpost/tranibor") for p in door.paths("GET")), "not even fetched"


def test_a_stack_with_no_runner_manifest_says_so(stack: Any) -> None:
    door, data, _, _ = stack
    door.manifest_status = 404
    done = up(data)
    assert done.exit_code == 1 and "serves no runner manifest" in done.output


def test_a_runner_binary_given_to_up_is_checked_against_the_same_manifest(stack: Any, tmp_path: Path) -> None:
    door, data, _, _ = stack
    bad = tmp_path / "sidecar"
    bad.write_bytes(b"#!/bin/sh\nexit 0\n")
    done = up(data, "--runner-binary", str(bad))
    assert done.exit_code == 1 and "does not match" in done.output
    assert not (data / "runner" / "bin" / "tranibor-outpost").exists()
    good = tmp_path / "bundled"
    good.write_bytes(runner_bytes())
    door.files.clear()  # nothing to download: the sidecar is used
    assert up(data, "--runner-binary", str(good)).exit_code == 0
    assert (data / "runner" / "bin" / "tranibor-outpost").read_bytes() == runner_bytes()


def test_a_new_version_replaces_the_binary_and_restarts_the_runner(stack: Any) -> None:
    door, data, _, _ = stack
    assert up(data).exit_code == 0
    first = runner.running_pid(runner_layout(data))
    assert first
    door.serve(VERSION, runner_bytes() + b"# rebuilt\n")
    assert up(data).exit_code == 0
    second = runner.running_pid(runner_layout(data))
    assert second and second != first, "the old process was stopped and a new one started"
    assert (data / "runner" / "bin" / "tranibor-outpost").read_bytes().endswith(b"# rebuilt\n")


# ───────────────────────────── the policy ─────────────────────────────


def test_the_policy_pins_the_key_init_generated(stack: Any) -> None:
    door, data, _, _ = stack
    assert up(data).exit_code == 0
    policy = yaml.safe_load((data / "runner" / "policy.yaml").read_text())
    jsonschema.Draft202012Validator(POLICY_SCHEMA).validate(policy)
    private = envfile.names_in((data / "secrets.env").read_text())["TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY"]
    raw = (
        serialization.load_pem_private_key(private.encode(), password=None)
        .public_key()
        .public_bytes(  # type: ignore[union-attr]
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
    )
    assert policy["door_keys"] == [base64.urlsafe_b64encode(raw).decode().rstrip("=")]
    assert door.server is not None
    assert policy["control_plane"] == f"http://127.0.0.1:{door.server.server_port}"
    assert policy["endpoints"] == {}, "a personal outpost serves runs, not tools"
    assert policy["runs"]["enabled"] is True and policy["runs"]["mode"] == "docker"
    assert policy["audit"]["file"].startswith(str(data.resolve()))


def test_the_door_s_origin_is_the_one_the_runner_signs() -> None:
    """The runner signs each request's URL under the policy's `control_plane`, the loopback listener
    (`test_the_policy_pins_the_key_init_generated`); the door compares it with its own origin,
    `TRANIBOR_OUTPOSTS_DOOR_URL`. Named `http://edge:8080`, it refused the enrolment with `request_mismatch`
    (S89-32's first run): the bundle's default is the loopback listener, on the port `init` chose."""
    from tranibor_cli.local.paths import Settings

    bundle = Path(runner.__file__).resolve().parent / "bundle" / "compose.yaml"
    env = yaml.safe_load(bundle.read_text(encoding="utf-8"))["services"]["api"]["environment"]
    default = str(env["TRANIBOR_OUTPOSTS_DOOR_URL"])
    assert default.startswith("${TRANIBOR_OUTPOSTS_DOOR_URL:-") and default.endswith("}"), default
    port = 8765
    resolved = default.removeprefix("${TRANIBOR_OUTPOSTS_DOOR_URL:-").removesuffix("}")
    resolved = resolved.replace("${TRANIBOR_LOOPBACK_PORT:-8700}", str(port))
    assert resolved == Settings(owner_email="owner@personal.test", loopback_port=port).url


# ───────────────────────────── enrolment ─────────────────────────────


def test_up_enrols_approves_then_starts(stack: Any) -> None:
    door, data, _, _ = stack
    done = up(data)
    assert done.exit_code == 0, done.output
    # In this order: manifest, binary, the owner's ticket, the enrolment, the approval, the sign-out;
    # then the process.
    assert door.paths("POST") == [
        "/api/v1/auth/owner",
        "/api/v1/me/runners/personal/enrolments",
        f"/api/v1/me/runners/instances/{INSTANCE}/approval",
        "/api/v1/auth/logout",  # the session `up` opened is ended
    ]
    assert door.approved_with == [FINGERPRINT]
    enrol = runner_calls("enrol")
    assert len(enrol) == 1 and enrol[0]["token_read"] == ENROLMENT_TOKEN
    assert enrol[0]["token_file_mode"] == "0o600"
    assert ENROLMENT_TOKEN not in json.dumps(enrol[0]["argv"]), "the token is in no argument"
    assert enrol[0]["leaked"] == [], "nor in the environment"
    assert not (data / "runner" / "enrolment.token").exists(), "the token file is removed afterwards"
    assert ENROLMENT_TOKEN not in done.output
    layout = runner_layout(data)
    pid = runner.running_pid(layout)
    assert pid and layout.runner_pid.read_text().strip() == str(pid)
    assert stat.S_IMODE(layout.runner_log.stat().st_mode) == 0o600
    argv = runner_calls("run")[0]["argv"]
    assert argv[:4] == ["--policy", str(layout.runner_policy), "--state-dir", str(layout.runner_state)]


def test_the_owner_ticket_is_the_one_the_owner_key_signs(stack: Any) -> None:
    door, data, _, _ = stack
    assert up(data).exit_code == 0
    ticket = next(b for m, p, b in door.calls if p == "/api/v1/auth/owner" and b)
    verify_owner_ticket(ticket["ticket"], (data / "owner.pub").read_bytes())  # raises when not valid


def test_a_fingerprint_mismatch_is_not_approved(stack: Any) -> None:
    door, data, _, _ = stack
    door.door_fingerprint = OTHER_FINGERPRINT  # the door lists another key than the daemon's own
    done = up(data)
    assert done.exit_code == 1
    assert "another fingerprint" in done.output and OTHER_FINGERPRINT in done.output
    assert door.approved_with == []
    assert not [p for p in door.paths("POST") if p.endswith("/approval")]
    assert runner_calls("run") == [], "an unapproved runner is not started"


def test_a_daemon_that_reports_a_rewritten_enrolment_is_not_approved(
    stack: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    door, data, _, _ = stack
    monkeypatch.setenv("FAKE_ECHO_WARNING", "1")
    done = up(data)
    assert done.exit_code == 1 and "nothing is approved" in done.output
    assert door.approved_with == [] and runner_calls("run") == []


def test_a_second_up_enrols_and_starts_nothing_again(stack: Any) -> None:
    door, data, _, _ = stack
    assert up(data).exit_code == 0
    pid = runner.running_pid(runner_layout(data))
    posts = len(door.paths("POST"))
    assert up(data).exit_code == 0
    assert runner.running_pid(runner_layout(data)) == pid, "the same process"
    assert len(runner_calls("enrol")) == 1 and len(runner_calls("run")) == 1
    assert [p for p in door.paths("POST")[posts:] if "enrolments" in p or "approval" in p] == []


def test_a_pending_runner_from_an_earlier_up_is_approved_by_the_next(stack: Any) -> None:
    door, data, _, _ = stack
    layout = runner_layout(data)
    assert up(data, "--no-runner").exit_code == 0
    assert not layout.runner_binary.exists(), "--no-runner fetches and starts nothing"
    # an earlier `up` that enrolled but was cut before the approval:
    assert up(data).exit_code == 0
    runner.stop(layout)
    door.instances[0]["status"] = "pending"
    door.approved_with.clear()
    assert up(data).exit_code == 0
    assert door.approved_with == [FINGERPRINT] and len(runner_calls("enrol")) == 1


def test_a_revoked_instance_is_not_restarted(stack: Any) -> None:
    door, data, _, _ = stack
    assert up(data).exit_code == 0
    runner.stop(runner_layout(data))
    door.instances[0]["status"] = "revoked"
    done = up(data)
    assert done.exit_code == 1 and "revoked" in done.output
    assert runner.running_pid(runner_layout(data)) is None


# ───────────────────────────── down, status ─────────────────────────────


def test_down_stops_the_runner_first(stack: Any) -> None:
    _door, data, fakes, _ = stack
    assert up(data).exit_code == 0
    layout = runner_layout(data)
    assert runner.running_pid(layout)
    before = len(fakes.compose_verbs("down"))
    done = cli("down", data=data)
    assert done.exit_code == 0, done.output
    assert runner.running_pid(layout) is None and not layout.runner_pid.exists()
    assert (layout.runner_state / "stopped").exists(), "the daemon was told to stop (SIGTERM), not killed"
    downs = fakes.compose_verbs("down")
    assert len(downs) == before + 1
    # the runner's stop was recorded before compose was asked for `down`
    assert (layout.runner_state / "stopped").stat().st_mtime_ns <= time.time_ns()
    assert done.output.index("runner: stopped") < done.output.index("stopped (your data is kept)")


def test_down_waits_for_the_runner_and_never_kills_it(stack: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _door, data, fakes, _ = stack
    assert up(data).exit_code == 0
    layout = runner_layout(data)
    pid = runner.running_pid(layout)
    assert pid
    os.kill(pid, signal.SIGSTOP)  # a daemon that does not answer SIGTERM in time
    monkeypatch.setattr(runner, "STOP_WAIT_S", 0.3)
    try:
        before = len(fakes.compose_verbs("down"))
        done = cli("down", data=data)
        assert done.exit_code == 1 and "still running" in done.output
        assert len(fakes.compose_verbs("down")) == before, (
            "the stack is left up under a runner that is not done"
        )
        assert runner.running_pid(layout) == pid, "not killed"
    finally:
        os.kill(pid, signal.SIGCONT)
        os.kill(pid, signal.SIGKILL)


def test_status_says_where_the_runner_is(stack: Any) -> None:
    door, data, _, _ = stack

    def state() -> str:
        document = json.loads(cli("status", "--json", data=data).output)
        from local_harness import valid

        valid(document)
        return str(document["runner"]["state"])

    assert state() == "not_installed"
    assert up(data).exit_code == 0
    assert state() == "running"
    door.instances[0]["online"] = False
    assert state() == "disconnected"
    door.instances[0]["status"] = "pending"
    assert state() == "pending_approval"
    runner.stop(runner_layout(data))
    assert state() == "stopped"
    document = json.loads(cli("status", "--json", data=data).output)
    assert document["runner"]["version"] == VERSION


# ───────────────────────────── login ─────────────────────────────


def login(data: Path, *args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    code = "from tranibor_cli.main import main; main()"
    return subprocess.run(
        [sys.executable, "-c", code, "local", "runner", "login", *args, "--data-dir", str(data)],
        input=stdin,
        capture_output=True,
        text=True,
        env=dict(os.environ),
        check=False,
        timeout=60,
    )


def test_login_passes_stdin_through(stack: Any, tmp_path: Path) -> None:
    _door, data, _, _ = stack
    assert up(data).exit_code == 0
    done = login(data, "claude", stdin=TOKEN)
    assert done.returncode == 0, done.stderr
    (record,) = runner_calls("personal")
    assert record["stdin"] == TOKEN, "the runner read what the CLI was given on standard input"
    assert record["argv"][-3:] == ["personal", "login", "claude"]
    assert TOKEN not in json.dumps(record["argv"]), "not in an argument"
    assert record["leaked"] == [], "nor in the environment"
    for stream in (done.stdout, done.stderr):
        assert TOKEN not in stream, "the CLI never prints it"
    # nor in any file the CLI keeps
    for path in data.rglob("*"):
        if path.is_file() and path.name != "runner.jsonl":
            assert TOKEN.encode() not in path.read_bytes(), path


def test_login_has_no_token_option_and_never_repeats_what_it_is_given(stack: Any) -> None:
    _door, data, _, _ = stack
    assert up(data).exit_code == 0
    for args in (("claude", TOKEN), ("claude", "--token", TOKEN), (f"--token={TOKEN}",), (TOKEN,)):
        done = login(data, *args, stdin="")
        assert done.returncode == 2, args
        assert TOKEN not in done.stdout + done.stderr, args
    assert runner_calls("personal") == [], "the runner was never started with one"


def test_login_before_the_runner_is_installed_says_so(stack: Any) -> None:
    _door, data, _, _ = stack
    done = login(data, "claude", stdin=TOKEN)
    assert done.returncode == 1 and "not installed" in done.stderr
    assert TOKEN not in done.stdout + done.stderr


def test_login_on_windows_says_there_is_no_native_runner_and_runs_nothing(
    stack: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`up` starts no runner container on Windows, so `login` must not aim at one: it says where the runner
    lives (WSL2) and starts no process, whatever the platform's installed files."""
    _door, data, fakes, _ = stack
    layout = runner_layout(data)
    layout.runner_binary.parent.mkdir(parents=True, exist_ok=True)
    layout.runner_binary.write_bytes(runner_bytes())
    layout.runner_binary.chmod(0o755)
    monkeypatch.setattr(runner, "_platform", lambda: "win32")
    started: list[Any] = []
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: started.append(a))
    done = cli("runner", "login", "claude", data=data, input=TOKEN)
    assert done.exit_code == 1, done.output
    assert "no native runner" in done.output and "WSL2" in done.output
    assert TOKEN not in done.output
    assert started == [] and fakes.compose_verbs("exec") == [], "no process, no `compose exec`"
    with pytest.raises(runner.LocalError, match="WSL2"):
        runner.login_argv(layout, "claude")


def test_the_cli_reads_nothing_from_its_own_standard_input() -> None:
    source = (Path(runner.__file__)).read_text(encoding="utf-8")
    assert "sys.stdin" not in source and "input(" not in source and "getpass" not in source


# ───────────────────────────── Windows and unsupported machines ─────────────────────────────


def test_target_refuses_what_it_has_no_runner_for(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "_platform", lambda: "win32")
    with pytest.raises(runner.LocalError, match="no native runner for win32"):
        runner.target()
    monkeypatch.setattr(runner, "_platform", lambda: "linux")
    monkeypatch.setattr(runner, "_machine", lambda: "riscv64")
    with pytest.raises(runner.LocalError, match="no runner for the processor 'riscv64'"):
        runner.target()
    monkeypatch.setattr(runner, "_machine", lambda: "AMD64")
    assert runner.target() == ("linux", "x86_64")


def test_up_on_windows_starts_the_stack_and_says_the_runner_is_not_started(
    stack: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    door, data, fakes, _ = stack
    monkeypatch.setattr(runner, "_platform", lambda: "win32")
    done = up(data)
    assert done.exit_code == 0, done.output
    assert "runner: not started: Windows has no native runner" in done.output
    assert "running:" in done.output, "the stack itself came up"
    assert not runner_layout(data).runner_binary.exists()
    assert door.calls == [], "nothing was fetched, nothing signed in"
    assert runner_calls("run") == [] and runner_calls("enrol") == []
    assert not [c for c in fakes.compose_verbs("up") if "runner" in c["argv"]], (
        "the container profile is not started: no policy for its door exists"
    )
    assert up(data, "--no-runner").exit_code == 0


def test_up_on_a_processor_with_no_runner_leaves_the_stack_up(
    stack: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    door, data, _, _ = stack
    monkeypatch.setattr(runner, "_machine", lambda: "riscv64")
    done = up(data)
    assert done.exit_code == 1
    assert "the stack is running; the runner is not" in done.output
    assert "no runner for the processor 'riscv64'" in done.output
    assert door.calls == []
    assert up(data, "--no-runner").exit_code == 0


# ───────────────────────────── the pid file ─────────────────────────────


def _unrelated_process() -> subprocess.Popen[bytes]:
    return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])


def test_a_pid_file_naming_an_unrelated_live_process_is_not_the_runner(stack: Any) -> None:
    _door, data, _, _ = stack
    layout = runner_layout(data)
    layout.runner_dir.mkdir(parents=True, exist_ok=True)
    other = _unrelated_process()
    try:
        envfile.write_private(layout.runner_pid, f"{other.pid}\n", replace=True)
        assert runner.running_pid(layout) is None
        assert runner.stop(layout) is False
        assert other.poll() is None, "down did not signal a process that is not the runner"
        assert not layout.runner_pid.exists()
    finally:
        other.kill()
        other.wait()


def test_without_proc_the_process_is_read_with_ps(stack: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without /proc (macOS) the command line comes from `ps`; what cannot be read is not the runner."""
    _door, data, _, _ = stack
    layout = runner_layout(data)

    def no_proc(_pid: int) -> str:
        raise FileNotFoundError

    monkeypatch.setattr(runner, "_proc_command", no_proc)
    assert up(data).exit_code == 0
    pid = runner.running_pid(layout)
    assert pid, "the runner is recognised by `ps -p <pid> -o command=`"
    other = _unrelated_process()
    try:
        envfile.write_private(layout.runner_pid, f"{other.pid}\n", replace=True)
        assert runner.running_pid(layout) is None, "a reused pid is not the runner"
        assert runner.stop(layout) is False and other.poll() is None
        envfile.write_private(layout.runner_pid, f"{pid}\n", replace=True)
        monkeypatch.setattr(runner, "_ps_command", lambda _pid: None)
        assert runner.running_pid(layout) is None, "a command line that cannot be read is not the runner"
    finally:
        other.kill()
        other.wait()


# ───────────────────────────── one at a time ─────────────────────────────


def test_two_ups_at_once_start_one_runner(stack: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    _door, data, _, _ = stack
    layout = runner_layout(data)
    from tranibor_cli.local import _loaded

    settings = _loaded(layout)
    real = runner.identity_of

    def slow(lay: Any) -> tuple[str | None, str | None]:
        time.sleep(0.4)  # the window in which a second `up` would see no runner
        return real(lay)

    monkeypatch.setattr(runner, "identity_of", slow)
    errors: list[BaseException] = []

    def one() -> None:
        try:
            runner.bring_up(layout, settings, VERSION)
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=one) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    assert errors == []
    assert len(runner_calls("run")) == 1, "one daemon"
    assert len(runner_calls("enrol")) == 1
    assert runner.running_pid(layout) == int(layout.runner_pid.read_text())


def test_down_waits_for_an_up_in_progress(stack: Any) -> None:
    _door, data, _, _ = stack
    layout = runner_layout(data)
    assert up(data).exit_code == 0
    done: list[str | None] = []
    with runner._exclusive(layout):
        thread = threading.Thread(target=lambda: done.append(runner.shutdown(layout)))
        thread.start()
        thread.join(0.5)
        assert thread.is_alive() and runner.running_pid(layout), "stop waits for the lock"
    thread.join(30)
    assert done == ["runner: stopped"] and runner.running_pid(layout) is None


# ───────────────────────────── what the daemon is given ─────────────────────────────


def test_the_daemon_never_inherits_a_subscription_token_or_its_own_variables(
    stack: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _door, data, _, _ = stack
    variable = sorted(SUBSCRIPTION_VARIABLES)[0]
    monkeypatch.setenv(variable, TOKEN)
    monkeypatch.setenv("TRANIBOR_OUTPOST_STATE_DIR", "/elsewhere")
    assert up(data).exit_code == 0
    assert login(data, "claude", stdin=TOKEN).returncode == 0
    seen = calls(os.environ["FAKE_RUNNER_LOG"])
    assert {c["verb"] for c in seen} >= {"doctor", "enrol", "run", "personal"}
    for record in seen:
        assert variable not in record["env_names"], record["verb"]
        assert "TRANIBOR_OUTPOST_STATE_DIR" not in record["env_names"], record["verb"]
        assert record["leaked"] == [], record["verb"]
    assert "PATH" in seen[0]["env_names"], "the rest of the person's environment is kept"


# ───────────────────────────── the door and the files, hardened ─────────────────────────────


def test_status_before_the_enrolment_is_not_enrolled(stack: Any) -> None:
    _door, data, _, _ = stack
    layout = runner_layout(data)
    assert up(data).exit_code == 0
    runner.stop(layout)
    shutil.rmtree(layout.runner_state)
    document = json.loads(cli("status", "--json", data=data).output)
    assert document["runner"]["state"] == "not_enrolled"


def test_status_runs_no_subprocess_and_ends_the_session_it_opened(stack: Any) -> None:
    door, data, _, _ = stack
    assert up(data).exit_code == 0
    doctors, signed, outs = len(runner_calls("doctor")), len(door.paths("POST")), door.logouts
    assert outs == door.paths("POST").count("/api/v1/auth/owner"), "`up` leaves no session open"
    for _ in range(3):
        assert json.loads(cli("status", "--json", data=data).output)["runner"]["state"] == "running"
    assert len(runner_calls("doctor")) == doctors, "status asks the daemon nothing"
    assert len(door.paths("POST")) - signed == 6, "three sign-ins and three sign-outs"
    assert door.logouts == outs + 3 == door.paths("POST").count("/api/v1/auth/owner")


def test_a_door_that_refuses_the_owner_ticket_enrols_nothing(stack: Any) -> None:
    door, data, _, _ = stack
    door.ticket_status = 401  # with a cookie set: only the status code says no
    done = up(data)
    assert done.exit_code == 1 and "refused the owner's ticket (401)" in done.output
    assert door.paths("POST") == ["/api/v1/auth/owner"]
    assert runner_calls("enrol") == [] and runner_calls("run") == []


def test_a_manifest_redirect_is_refused(stack: Any) -> None:
    door, data, _, _ = stack
    door.manifest_redirect = True  # the target serves a valid manifest: only not following refuses it
    done = up(data)
    assert done.exit_code == 1 and "serves no runner manifest (302)" in done.output
    assert not runner_layout(data).runner_binary.exists()


def test_the_stack_is_never_reached_through_a_proxy_the_shell_names(
    stack: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _door, data, _, _ = stack
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")  # nothing listens there
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    done = up(data)
    assert done.exit_code == 0, done.output


def test_a_download_longer_than_the_manifest_says_is_refused_and_deleted(stack: Any) -> None:
    door, data, _, _ = stack
    name = next(iter(door.files))
    door.files[name] = runner_bytes() + b"# appended, not in the manifest\n"
    done = up(data)
    assert done.exit_code == 1 and "larger than the manifest says" in done.output
    assert not runner_layout(data).runner_binary.exists()
    assert not list(runner_layout(data).runner_binary.parent.glob("*.part"))


def test_a_manifest_with_two_files_for_this_machine_is_refused(stack: Any) -> None:
    door, data, _, _ = stack
    door.manifest["files"].append({**door.manifest["files"][0], "sha256": "0" * 64})
    done = up(data)
    assert done.exit_code == 1 and "2 files for" in done.output and "not one" in done.output
    assert not runner_layout(data).runner_binary.exists()
    door.manifest["files"].clear()
    done = up(data)
    assert done.exit_code == 1 and "0 files for" in done.output


def test_an_enrolment_that_prints_two_fingerprints_is_not_approved(
    stack: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    door, data, _, _ = stack
    monkeypatch.setenv("FAKE_TWO_FINGERPRINTS", "1")
    done = up(data)
    assert done.exit_code == 1 and "names no instance and one fingerprint" in done.output
    assert door.approved_with == [] and runner_calls("run") == []
