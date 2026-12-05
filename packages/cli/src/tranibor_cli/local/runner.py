# SPDX-License-Identifier: Apache-2.0
"""The personal runner beside the stack: fetched, verified, enrolled as its owner, started and watched
(ADR 0243 §3-§5, ADR 0262).

`tranibor local up` calls `bring_up` once the stack is healthy:

1. the runner `tranibor-outpost` comes from the stack, at `/downloads/outpost/`, for this OS and processor:
   a manifest of names and sha256 digests (the shape of `/downloads/cli/manifest.json`), refused when its
   version is not the CLI's own, and a file refused unless its size and digest are the manifest's, checked
   before it is made executable and moved into place atomically;
2. the policy is written from what `init` generated: the door is the loopback listener and the pinned key is
   the public half of the door's signing key in `secrets.env`, computed here, never learned from an answer of
   the door (ADR 0148 §13); no endpoint, runs enabled, docker mode;
3. the owner is signed in with a ticket (ADR 0242), the enrolment is created through `/me/runners` (the one
   API the CLI and the desktop app share), its one-time token reaches the daemon through a 0600 file removed
   afterwards, and the instance is approved only with the fingerprint the daemon reports from its own key;
4. the daemon is started as a process of its own, with a pid file and a log in the data directory.

`login` hands the CLI's own standard input to `tranibor-outpost personal login claude`: this module never
reads it, writes it or logs it, and has no option that could carry a token. Only standard library, `httpx`
and `cryptography` are used here: the runner and the server are never imported (the architecture test of
`test_cli_local_imports_no_server.py` holds it).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tranibor_core.owner_ticket import sign_owner_ticket
from tranibor_core.subscription_credentials import SUBSCRIPTION_VARIABLES

from . import envfile
from .engine import Engine, LocalError, compose_args, environment, run
from .paths import Layout, Settings

#: Where the stack serves the runner's files (ADR 0243 §3), as it serves the CLI's at `/downloads/cli/`.
DOWNLOADS = "/downloads/outpost"
MANIFEST = "manifest.json"
#: The longest manifest read, and the largest runner accepted (the onefile build weighs tens of megabytes).
MANIFEST_MAX_BYTES = 64 * 1024
BINARY_MAX_BYTES = 512 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
SHA256 = re.compile(r"[0-9a-f]{64}")
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9_-]{43}")
#: The door's session cookie on the loopback listener (`doors.py`).
SESSION_COOKIE = "tranibor_session"
#: The organisation of a personal installation (`TRANIBOR_BOOTSTRAP_ORG`'s default in the bundle).
DEFAULT_ORG = "personal"
#: The daemon's own grace for a run in progress is 20 s: `down` waits a little longer for it.
STOP_WAIT_S = 30.0
START_WAIT_S = 1.5
POLL_S = 0.1
HTTP_TIMEOUT_S = 30.0
#: The vendors `login` takes: one, whose token `claude setup-token` prints (ADR 0264 §4).
VENDORS = ("claude",)
#: The runner profile's service: `login` execs in it on Windows. `up` does not start it there: no policy for
#: the container's own door (`http://edge:8080`) is written yet, and its bind mount would not resolve.
RUNNER_SERVICE = "runner"

Say = Callable[[str], None]


@dataclass(frozen=True)
class Entry:
    """The manifest's line for this machine."""

    name: str
    sha256: str
    size: int


# ─────────────────────────────── the files ───────────────────────────────


def _platform() -> str:
    return sys.platform


def _machine() -> str:
    return os.uname().machine


def target() -> tuple[str, str]:
    """`(os, arch)` of this machine in the manifest's words, or a refusal naming what is not served."""
    platform = _platform()
    system = {"linux": "linux", "darwin": "macos"}.get(platform)
    if system is None:
        raise LocalError(
            f"there is no native runner for {platform} (ADR 0262 §10): run `tranibor-outpost` inside WSL2"
        )
    machine = _machine().lower()
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(machine)
    if arch is None:
        raise LocalError(f"there is no runner for the processor {machine!r}")
    return system, arch


def _client(base: str) -> httpx.Client:
    # The stack is on this machine: never through a proxy the shell names, never a redirect.
    return httpx.Client(base_url=base, timeout=HTTP_TIMEOUT_S, trust_env=False, follow_redirects=False)


def fetch_manifest(base: str, version: str) -> list[dict[str, Any]]:
    """The stack's runner manifest, refused unless it is for `version` and every line is well formed."""
    try:
        with _client(base) as http:
            answer = http.get(f"{DOWNLOADS}/{MANIFEST}")
    except httpx.HTTPError as error:
        raise LocalError(
            f"the stack at {base} did not serve its runner manifest ({type(error).__name__})"
        ) from None
    if answer.status_code != 200:
        raise LocalError(
            f"the stack at {base} serves no runner manifest ({answer.status_code}): its API image carries "
            "no `tranibor-outpost` (ADR 0243 §3)"
        )
    if len(answer.content) > MANIFEST_MAX_BYTES:
        raise LocalError(f"the runner manifest is larger than {MANIFEST_MAX_BYTES} bytes")
    try:
        document = answer.json()
        listed = document["files"]
        stated = document["version"]
    except (ValueError, KeyError, TypeError):
        raise LocalError("the runner manifest is not a manifest (a version and its files)") from None
    if stated != version:
        raise LocalError(
            f"the stack's runner manifest is for {stated!r}, not {version}: refusing to run another "
            "release's "
            "runner"
        )
    if not isinstance(listed, list):
        raise LocalError("the runner manifest lists no files")
    return [line for line in listed if isinstance(line, dict)]


def entry_for(files: list[dict[str, Any]], system: str, arch: str) -> Entry:
    found = [line for line in files if line.get("os") == system and line.get("arch") == arch]
    if len(found) != 1:
        raise LocalError(
            f"the stack's runner manifest has {len(found)} files for {system}/{arch}, not one: "
            "refusing to choose"
        )
    line = found[0]
    name, digest, size = line.get("name"), line.get("sha256"), line.get("size")
    if (
        not isinstance(name, str)
        or not NAME.fullmatch(name)
        or not isinstance(digest, str)
        or not SHA256.fullmatch(digest)
        or isinstance(size, bool)
        or not isinstance(size, int)
        or not 0 < size <= BINARY_MAX_BYTES
    ):
        raise LocalError(f"the runner manifest's line for {system}/{arch} is not valid")
    return Entry(name=name, sha256=digest, size=size)


def _digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            hasher.update(block)
    return hasher.hexdigest()


def _place(layout: Layout, staged: Path) -> None:
    """The verified file becomes the runner, atomically: executable only once it is checked."""
    staged.chmod(0o755)
    os.replace(staged, layout.runner_binary)


def _private_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)


def install(layout: Layout, base: str, version: str, entry: Entry, override: Path | None) -> bool:
    """The runner of the stack's version in place; True when it was written (new or changed).

    What is there already is kept when its digest is the manifest's. Otherwise the file is staged without
    the executable bit, its size and sha256 are checked against the manifest, and only then is it made
    executable and moved over the old one. A file that does not match is deleted and nothing runs."""
    _private_directory(layout.runner_dir)
    _private_directory(layout.runner_binary.parent)
    if layout.runner_binary.is_file() and _digest(layout.runner_binary) == entry.sha256:
        _record(layout, version, entry)
        return False
    staged = layout.runner_binary.with_name(layout.runner_binary.name + ".part")
    staged.unlink(missing_ok=True)
    try:
        if override is not None:
            _copy(override, staged)
        else:
            _download(base, entry, staged)
        if staged.stat().st_size != entry.size or _digest(staged) != entry.sha256:
            raise LocalError(
                f"{'the runner binary you gave' if override is not None else entry.name} does not match the "
                "size and sha256 the stack's manifest names for this release: refusing to run it"
            )
        _place(layout, staged)
    finally:
        staged.unlink(missing_ok=True)
    _record(layout, version, entry)
    return True


def _copy(source: Path, staged: Path) -> None:
    try:
        with source.open("rb") as handle, staged.open("wb") as out:
            os.chmod(staged, 0o600)
            for block in iter(lambda: handle.read(1 << 20), b""):
                out.write(block)
    except OSError as error:
        raise LocalError(f"{source}: {error.strerror or error}") from None


def _download(base: str, entry: Entry, staged: Path) -> None:
    fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    received = 0
    try:
        with (
            os.fdopen(fd, "wb") as out,
            _client(base) as http,
            http.stream("GET", f"{DOWNLOADS}/{entry.name}") as answer,
        ):
            if answer.status_code != 200:
                raise LocalError(f"the stack did not serve {entry.name} ({answer.status_code})")
            for block in answer.iter_bytes(1 << 20):
                received += len(block)
                if received > entry.size:
                    raise LocalError(f"{entry.name} is larger than the manifest says: refusing to run it")
                out.write(block)
    except httpx.HTTPError as error:
        raise LocalError(f"downloading {entry.name} failed ({type(error).__name__})") from None


def _record(layout: Layout, version: str, entry: Entry) -> None:
    envfile.write_private(
        layout.runner_installed,
        json.dumps({"version": version, "name": entry.name, "sha256": entry.sha256}) + "\n",
        replace=True,
    )


def installed_version(layout: Layout) -> str | None:
    try:
        value = json.loads(layout.runner_installed.read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return value if isinstance(value, str) and layout.runner_binary.is_file() else None


# ─────────────────────────────── the policy ───────────────────────────────


def door_key(secrets_text: str) -> str:
    """The public half of the door's signing key in `secrets.env`, as the outposts' contract writes a key:
    the unpadded base64url of its 32 raw bytes. Computed from the key `init` generated."""
    pem = envfile.names_in(secrets_text).get("TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY", "")
    try:
        key = serialization.load_pem_private_key(pem.encode(), password=None)
    except (ValueError, TypeError):
        raise LocalError(
            "TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY in secrets.env is not a PEM private key"
        ) from None
    if not isinstance(key, Ed25519PrivateKey):
        raise LocalError("TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY in secrets.env is not an Ed25519 key")
    raw = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def policy_document(layout: Layout, settings: Settings) -> dict[str, Any]:
    """`outpost-policy.schema.json` for this installation: the loopback door and its pinned key, no endpoint
    (a personal outpost serves runs, not tools, ADR 0262 §1), runs enabled in docker mode (native is the
    person's explicit choice, ADR 0262 §10)."""
    return {
        "control_plane": settings.url,
        "door_keys": [door_key(layout.secrets_env.read_text(encoding="utf-8"))],
        "endpoints": {},
        "audit": {"file": str(layout.runner_audit)},
        "runs": {"enabled": True, "mode": "docker"},
    }


def write_policy(layout: Layout, settings: Settings) -> None:
    _private_directory(layout.runner_dir)
    text = (
        "# Written by `tranibor local up` from the keys `tranibor local init` generated. Do not edit.\n"
        + (yaml.safe_dump(policy_document(layout, settings), sort_keys=False))
    )
    envfile.write_private(layout.runner_policy, text, mode=0o644, replace=True)


# ─────────────────────────────── the process ───────────────────────────────


def _daemon(layout: Layout) -> list[str]:
    return [
        str(layout.runner_binary),
        "--policy",
        str(layout.runner_policy),
        "--state-dir",
        str(layout.runner_state),
    ]


def _daemon_environment() -> dict[str, str]:
    """The person's environment, minus what would steer the daemon or hand it a credential: its own
    variables (the options below win anyway) and a subscription token (it reads one from standard input
    only, ADR 0264 §4)."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("TRANIBOR_OUTPOST_") and k not in SUBSCRIPTION_VARIABLES
    }


def _pid(layout: Layout) -> int | None:
    try:
        value = int(layout.runner_pid.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return value if value > 1 else None


def _reaped(pid: int) -> bool:
    """True when `pid` was our own child and has ended (a test's in-process `up`); else False."""
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        return False
    return done == pid


def _is_runner(layout: Layout, pid: int) -> bool:
    """A live process that is this runner: the pid file may be stale, and a pid is reused."""
    if _reaped(pid):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return False
    command = _command_of(pid)
    return command is not None and str(layout.runner_binary) in command


def _proc_command(pid: int) -> str:
    return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")


def _ps_command(pid: int) -> str | None:
    """The command line of `pid` from `ps` (macOS has no /proc), or None when it cannot be read."""
    try:
        done = subprocess.run(  # noqa: S603 - absolute path, an argument list, no shell
            ["/bin/ps", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def _command_of(pid: int) -> str | None:
    """What `pid` runs, or None when that cannot be read: then it is not taken for the runner, so a pid file
    left by a crash and a pid since reused by another process is never signalled."""
    try:
        return _proc_command(pid)
    except OSError:
        return _ps_command(pid)


@contextlib.contextmanager
def _exclusive(layout: Layout) -> Iterator[None]:
    """One `up` or `down` at a time on this data directory (a flock on `runner/lock`, released if the process
    dies). Windows has no `fcntl` and starts no runner."""
    try:
        import fcntl
    except ImportError:
        yield
        return
    _private_directory(layout.runner_dir)
    with (layout.runner_dir / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def running_pid(layout: Layout) -> int | None:
    pid = _pid(layout)
    return pid if pid is not None and _is_runner(layout, pid) else None


def start(layout: Layout) -> int:
    """The daemon as a detached process of its own; its pid is in the pid file."""
    descriptor = os.open(layout.runner_log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    layout.runner_state.mkdir(parents=True, exist_ok=True)
    layout.runner_state.chmod(0o700)
    try:
        process = subprocess.Popen(  # noqa: S603 - an argument list and no shell; our own verified binary
            [*_daemon(layout), "run"],
            stdin=subprocess.DEVNULL,
            stdout=descriptor,
            stderr=descriptor,
            env=_daemon_environment(),
            start_new_session=True,
            close_fds=True,
        )
    except OSError as error:
        raise LocalError(f"the runner could not start: {error.strerror or error}") from None
    finally:
        os.close(descriptor)
    envfile.write_private(layout.runner_pid, f"{process.pid}\n", replace=True)
    deadline = time.monotonic() + START_WAIT_S
    while time.monotonic() < deadline:
        if process.poll() is not None:
            layout.runner_pid.unlink(missing_ok=True)
            raise LocalError(
                f"the runner stopped at once (exit {process.returncode}): see {layout.runner_log}"
            )
        time.sleep(POLL_S)
    return process.pid


def stop(layout: Layout, *, wait_s: float = STOP_WAIT_S) -> bool:
    """SIGTERM, then the daemon's grace for calls and runs in progress. True when one was running.

    A runner that is still there afterwards is an error, not a SIGKILL: a run it holds may still be ending."""
    pid = running_pid(layout)
    if pid is None:
        layout.runner_pid.unlink(missing_ok=True)
        return False
    os.kill(pid, signal.SIGTERM)
    deadline = time.monotonic() + wait_s
    while _is_runner(layout, pid):
        if time.monotonic() >= deadline:
            raise LocalError(
                f"the runner (pid {pid}) is still running {wait_s:.0f}s after SIGTERM: it may be ending a "
                f"run. See {layout.runner_log}; stop it yourself when you are sure."
            )
        time.sleep(POLL_S)
    layout.runner_pid.unlink(missing_ok=True)
    return True


# ─────────────────────────────── the door ───────────────────────────────


class Door:
    """The loopback door as the person's own console session: an owner ticket, then `/me/runners`."""

    def __init__(self, layout: Layout, settings: Settings) -> None:
        self._http = _client(settings.url + "/api/v1")
        self._layout = layout
        self._cookie: str | None = None

    def __enter__(self) -> Door:
        return self

    def __exit__(self, *_: object) -> None:
        self.sign_out()
        self._http.close()

    def sign_out(self) -> None:
        """End the console session `sign_in` opened, so that polling `status` leaves none behind."""
        if self._cookie is None:
            return
        with contextlib.suppress(LocalError):
            self._call("POST", "/auth/logout")
        self._cookie = None

    def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> httpx.Response:
        headers = {"Cookie": f"{SESSION_COOKIE}={self._cookie}"} if self._cookie else {}
        try:
            return self._http.request(method, path, json=body, headers=headers)
        except httpx.HTTPError as error:
            raise LocalError(f"the stack's door did not answer ({type(error).__name__})") from None

    def sign_in(self) -> None:
        try:
            ticket = sign_owner_ticket(self._layout.owner_key.read_bytes(), datetime.now(UTC))
        except (OSError, ValueError) as error:
            raise LocalError(f"the owner key cannot sign a ticket: {error}") from None
        answer = self._call("POST", "/auth/owner", {"ticket": ticket})
        cookie = answer.cookies.get(SESSION_COOKIE)
        if answer.status_code != 204 or not cookie:
            raise LocalError(f"the loopback door refused the owner's ticket ({answer.status_code})")
        self._cookie = cookie

    def runners(self) -> list[dict[str, Any]]:
        answer = self._call("GET", "/me/runners")
        if answer.status_code != 200:
            raise LocalError(f"`/me/runners` answered {answer.status_code}")
        try:
            return [item for item in answer.json()["items"] if isinstance(item, dict)]
        except (ValueError, KeyError, TypeError):
            raise LocalError("`/me/runners` answered something that is not a list of runners") from None

    def instance(self, instance_id: str) -> dict[str, Any] | None:
        for runner in self.runners():
            for instance in runner.get("instances") or []:
                if isinstance(instance, dict) and instance.get("id") == instance_id:
                    return {**instance, "runner_online": runner.get("online")}
        return None

    def enrolment(self, org: str) -> str:
        answer = self._call("POST", f"/me/runners/{org}/enrolments", {})
        if answer.status_code != 201:
            raise LocalError(f"the door issued no enrolment token ({answer.status_code})")
        try:
            token = answer.json()["token"]
        except (ValueError, KeyError, TypeError):
            token = None
        if not isinstance(token, str) or not token:
            raise LocalError("the door's enrolment answer holds no token")
        return token

    def approve(self, instance_id: str, fingerprint: str) -> None:
        answer = self._call(
            "POST", f"/me/runners/instances/{instance_id}/approval", {"fingerprint": fingerprint}
        )
        if answer.status_code != 200:
            raise LocalError(f"the door did not approve the runner ({answer.status_code})")


# ─────────────────────────────── the daemon's own identity ───────────────────────────────

_IDENTITY = re.compile(
    r"(SHA256:[A-Za-z0-9_-]{43})(?:, instance (\S+) of \S+| not enrolled|, not enrolled yet)"
)
_INSTANCE = re.compile(r"Enrolled as instance (\S+) of outpost ")


def identity_of(layout: Layout) -> tuple[str | None, str | None]:
    """`(fingerprint, instance id)` the daemon reports from its own key and its enrolment record: either is
    None when there is none yet. Read from `tranibor-outpost doctor --json`, never from the door."""
    done = run([*_daemon(layout), "doctor", "--json"], env=_daemon_environment(), timeout=120.0)
    try:
        checks = json.loads(done.stdout)["checks"]
        detail = next(c["detail"] for c in checks if c["name"] == "identity")
    except (ValueError, KeyError, TypeError, StopIteration):
        raise LocalError("`tranibor-outpost doctor --json` did not report the runner's identity") from None
    found = _IDENTITY.match(str(detail))
    if found is None:
        return None, None
    return found.group(1), found.group(2)


def recorded_instance(layout: Layout) -> str | None:
    """The instance id in the enrolment record the daemon keeps (`state/identity/instance.json`), read as a
    file: no subprocess, so `status` (which the desktop app polls) never waits on the daemon."""
    try:
        value = json.loads((layout.runner_state / "identity" / "instance.json").read_text(encoding="utf-8"))
        instance = value["instance_id"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return instance if isinstance(instance, str) and instance else None


def _enrol(layout: Layout, door: Door, org: str) -> tuple[str, str]:
    """The daemon enrols with a one-time token that lives in a 0600 file for the seconds it takes. Returns
    `(fingerprint, instance id)` as the daemon printed them from its own key. The token is in no argument and
    no environment variable."""
    layout.runner_state.mkdir(parents=True, exist_ok=True)
    layout.runner_state.chmod(0o700)
    token = door.enrolment(org)
    try:
        envfile.write_private(layout.runner_token, token + "\n", replace=True)
        del token
        done = run(
            [*_daemon(layout), "enrol", "--token-file", str(layout.runner_token)],
            env=_daemon_environment(),
            timeout=120.0,
        )
    finally:
        layout.runner_token.unlink(missing_ok=True)
    if done.returncode != 0:
        raise LocalError(f"the runner could not enrol (exit {done.returncode}): {done.stderr.strip()[:300]}")
    if "WARNING" in done.stderr:
        raise LocalError(
            "the runner reports that the door's answer was not its own enrolment: nothing is approved. "
            f"{done.stderr.strip()[:300]}"
        )
    instance = _INSTANCE.search(done.stdout)
    fingerprints = FINGERPRINT.findall(done.stdout)
    if instance is None or len(set(fingerprints)) != 1:
        raise LocalError("the runner's enrolment output names no instance and one fingerprint")
    return fingerprints[0], instance.group(1)


def _org(layout: Layout) -> str:
    return (
        envfile.names_in(layout.secrets_env.read_text(encoding="utf-8")).get("TRANIBOR_BOOTSTRAP_ORG")
        or DEFAULT_ORG
    )


def _approve(door: Door, instance_id: str, own: str) -> None:
    """Approved only when the fingerprint the door lists for the instance is the daemon's own."""
    listed = door.instance(instance_id)
    if listed is None:
        raise LocalError(f"the door lists no instance {instance_id} of your runner")
    if listed.get("fingerprint") != own:
        raise LocalError(
            f"the door lists another fingerprint for instance {instance_id} "
            f"({listed.get('fingerprint')}) than the "
            f"one the runner reports from its own key ({own}): nothing is approved, and the runner is "
            "not started"
        )
    door.approve(instance_id, own)


def bring_up(
    layout: Layout, settings: Settings, version: str, *, binary: Path | None = None, say: Say = lambda _: None
) -> None:
    """Everything `up` does for the runner, after the stack is healthy. Idempotent: a second `up` fetches,
    enrols and starts nothing that is already there."""
    if _platform() == "win32":
        say(
            "runner: not started: Windows has no native runner (ADR 0262 §10); run `tranibor-outpost` "
            "inside WSL2"
        )
        return
    with _exclusive(layout):
        _bring_up(layout, settings, version, binary, say)


def _bring_up(layout: Layout, settings: Settings, version: str, binary: Path | None, say: Say) -> None:
    system, arch = target()
    entry = entry_for(fetch_manifest(settings.url, version), system, arch)
    replaced = install(layout, settings.url, version, entry, binary)
    if replaced:
        say(f"runner: {entry.name} {version}, verified")
    write_policy(layout, settings)
    if replaced and stop(layout):
        say("runner: stopped to take the new binary")
    with Door(layout, settings) as door:
        door.sign_in()
        own, instance_id = identity_of(layout)
        known = door.instance(instance_id) if instance_id else None
        if known is not None and known.get("status") == "revoked":
            raise LocalError(
                "the door revoked this runner's instance: remove "
                f"{layout.runner_state} to enrol this machine anew"
            )
        if known is None:
            own, instance_id = _enrol(layout, door, _org(layout))
            known = door.instance(instance_id)
        if known is None or own is None or instance_id is None:
            raise LocalError("the door does not list the instance the runner enrolled")
        if known.get("status") == "pending":
            _approve(door, instance_id, own)
            say(f"runner: instance {instance_id} approved ({own})")
    if running_pid(layout) is None:
        say(f"runner: started (pid {start(layout)})")


def shutdown(layout: Layout) -> str | None:
    """`down`'s first step: the runner stops before the stack does. A word for the person, or None."""
    with _exclusive(layout):
        return "runner: stopped" if stop(layout) else None


# ─────────────────────────────── status ───────────────────────────────


def state(layout: Layout, settings: Settings) -> dict[str, Any]:
    """The `runner` of `local-status.schema.json`: from the files, the pid and, if alive, the door."""
    version = installed_version(layout)
    if version is None:
        return {"state": "not_installed", "version": None, "providers": []}
    instance = recorded_instance(layout)
    if running_pid(layout) is None:
        return {
            "state": "stopped" if instance else "not_enrolled",
            "version": version,
            "providers": [],
        }
    try:
        with Door(layout, settings) as door:
            door.sign_in()
            listed = door.instance(instance) if instance else None
    except LocalError:
        listed = None
    if listed is None:
        return {"state": "disconnected", "version": version, "providers": []}
    providers = sorted(p for p in listed.get("providers") or [] if isinstance(p, str))
    if listed.get("status") == "pending":
        return {"state": "pending_approval", "version": version, "providers": providers}
    online = bool(listed.get("online"))
    return {"state": "running" if online else "disconnected", "version": version, "providers": providers}


# ─────────────────────────────── login ───────────────────────────────


def login_argv(layout: Layout, vendor: str, engine: Engine | None) -> list[str]:
    """The command `login` runs. On Windows, which has no native runner, the runner's container's own."""
    if vendor not in VENDORS:
        raise LocalError(f"`runner login` takes the vendor's name: one of {', '.join(VENDORS)}")
    if engine is not None:
        return [
            *compose_args(engine, layout),
            "--profile",
            RUNNER_SERVICE,
            "exec",
            "-T",
            RUNNER_SERVICE,
            "tranibor-outpost",
            "personal",
            "login",
            vendor,
        ]
    if not layout.runner_binary.is_file():
        raise LocalError("the runner is not installed: run `tranibor local up` first")
    return [*_daemon(layout)[:1], "--state-dir", str(layout.runner_state), "personal", "login", vendor]


def login(layout: Layout, settings: Settings, vendor: str, engine: Engine | None = None) -> int:
    """Run the vendor's login with this process's own standard input, standard output and error handed to the
    child as they are. The CLI reads nothing from standard input, passes nothing in an argument or an
    environment variable, and logs nothing: the exit code is the child's."""
    argv = login_argv(layout, vendor, engine)
    env = environment(layout, settings, engine) if engine is not None else _daemon_environment()
    try:
        return subprocess.run(argv, check=False, env=env).returncode  # noqa: S603 - argument list, no shell
    except OSError as error:
        raise LocalError(f"the runner could not start: {error.strerror or error}") from None
