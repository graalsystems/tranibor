# SPDX-License-Identifier: Apache-2.0
"""S89-27: the personal bundle, `deploy/personal/compose.yaml`, and its edge (ADR 0242 §6-7, ADR 0240-0241).

A personal installation is one person's production on their own computer. What these tests hold, by
reading the two files (running them is the CI job `personal-install`, S89-32):

- only published images: the release's `tranibor-*` images at the CLI's version, third-party images
  pinned by digest, nothing built;
- every platform service says `TRANIBOR_ENV=personal`;
- no platform service mounts the Docker socket, whose holder can `docker inspect` the container that
  carries the person's subscription token (ADR 0241 §6); the `runner` profile's one service, the
  person's own runner, is the only container that does;
- only the edge publishes a port, on `127.0.0.1`;
- PostgreSQL keeps `fsync`, and its data lives on a named volume;
- no secret is written in the file: each one is a required variable of the generated `secrets.env`;
- no service can be handed a subscription variable: no pass-through entry, no `env_file`;
- the edge names the door by its listener and routes `/outposts` and `/api/v1/internal` on the
  loopback listener only.

The API's own reading of the bundle's settings is checked too: a variable the API does not read would
otherwise pass every test above and leave the installation without, say, its run doors.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from base64 import b64encode
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519
from tranibor_api import doors
from tranibor_api.config import Settings
from tranibor_api.egress.config import EgressSettings
from tranibor_api.internal_api_guard import guard_of
from tranibor_api.personal_installation import refuse_what_the_settings_forbid
from tranibor_api.secret_store import ENV_KEKS
from tranibor_contracts.env import PREFIXES
from tranibor_contracts.outpost import DEFAULT_RUNS_NETWORK, OutpostRunsPolicy
from tranibor_core.agent_isolation import AGENT_ISOLATION_ENV
from tranibor_core.gates import scan_secrets
from tranibor_core.offer_environment import PROXY_VARIABLES, offer_variable_problem
from tranibor_core.production import PERSONAL_ENVIRONMENT
from tranibor_core.publishing import PUBLISHING
from tranibor_core.subscription_credentials import SUBSCRIPTION_VARIABLES, shapes_in
from tranibor_core.temporal_connection import ENV_CODEC_KEYS
from tranibor_orchestrator.activities.execution import runner_environment
from tranibor_orchestrator.config import OrchestratorSettings

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "deploy" / "personal"
COMPOSE = BUNDLE / "compose.yaml"
CADDYFILE = BUNDLE / "Caddyfile"

#: The service names the bundle's pieces answer to: the edge is also the run door's name on the `runs`
#: network (ADR 0240 §12), so it is spelled in the API's settings and in the Caddyfile alike.
EDGE, API, WEB, WORKER, EGRESS, POSTGRES = "edge", "api", "web", "worker", "egress", "postgres"
#: The profile whose one service is the person's own runner, the only container with the socket.
RUNNER_PROFILE = "runner"
#: The release's images the bundle runs (`tranibor_core.publishing.IMAGE_COMPONENTS`).
PLATFORM_COMPONENTS = ("api", "orchestrator", "web")
RUNNER_COMPONENTS = ("outpost", "runner")
#: How the bundle names the release's version: the CLI's own (ADR 0243 §2), never a default.
VERSION_VARIABLE = "TRANIBOR_VERSION"
#: What a container engine's control socket looks like, whatever the engine and the path.
SOCKETS = re.compile(r"docker\.sock|podman\.sock|/run/docker|/run/podman|TRANIBOR_DOCKER_SOCKET", re.I)
#: PostgreSQL settings that trade durability for speed (the development install's, `compose.yaml`).
UNDURABLE = re.compile(
    r"fsync\s*=\s*(off|false|0|no)|synchronous_commit\s*=\s*off|full_page_writes\s*=\s*(off|false|0|no)"
    r"|--no-sync|(^|\s)-N(\s|$)|(^|\s)-F(\s|$)",
    re.I,
)
#: An environment variable whose value is a secret (a path to a key is not: `_FILE`).
SECRET_NAME = re.compile(r"SECRET|PASSWORD|PWD|KEKS|TOKEN|KEY", re.I)
#: The variables a subscription travels in, beyond the core's list: whatever names an OAuth token or the
#: vendor CLI's own configuration (ADR 0241 §4-5).
SUBSCRIPTION_NAMES = re.compile(r"OAUTH|^CLAUDE_|^ANTHROPIC_AUTH_TOKEN$|^GEMINI_|^GOOGLE_", re.I)
#: A vendor CLI's credentials on disk (ADR 0241 §6, `SECRET_FILE_PATTERNS`).
SUBSCRIPTION_FILES = re.compile(r"\.claude|\.credentials\.json|oauth_creds\.json|\.gemini|gcloud", re.I)

#: Variables of the API's environment that no settings class declares, each read where it says.
READ_ELSEWHERE = {
    ENV_KEKS: "tranibor_api.secret_store (the sealed secrets' keyring, ADR 0058)",
    ENV_CODEC_KEYS: "tranibor_core.temporal_connection (the payload codec, ADR 0220)",
    AGENT_ISOLATION_ENV: "tranibor_core.agent_isolation (an agent's own container, ADR 0146)",
}
#: Variables `secrets.env` holds for a story that has not landed: each leaves this list when its setting
#: exists (the test below fails until it does).
PLANNED = {
    "TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY": "S89-45, Web Push (ADR 0194 §2)",
}


# ───────────────────────────── reading the compose file ─────────────────────────────


def _bundle() -> dict[str, Any]:
    loaded = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict), f"{COMPOSE.relative_to(ROOT)} is not a mapping"
    return loaded


def _services() -> dict[str, dict[str, Any]]:
    return dict(_bundle()["services"])


def _runner_services() -> dict[str, dict[str, Any]]:
    return {n: s for n, s in _services().items() if RUNNER_PROFILE in (s.get("profiles") or [])}


def _platform_services() -> dict[str, dict[str, Any]]:
    """Every service but the person's own runner: what the platform runs, and must not overreach."""
    runner = _runner_services()
    return {n: s for n, s in _services().items() if n not in runner}


def _env(service: dict[str, Any]) -> dict[str, str | None]:
    """A service's environment as written, both spellings; `None` is a pass-through of the host's value."""
    raw = service.get("environment") or {}
    if isinstance(raw, list):
        pairs = [str(entry).partition("=") for entry in raw]
        return {key: (value if sep else None) for key, sep, value in pairs}
    return {str(k): (None if v is None else str(v)) for k, v in raw.items()}


@dataclass(frozen=True)
class Mount:
    source: str
    target: str
    read_only: bool


def _mounts(service: dict[str, Any]) -> list[Mount]:
    found: list[Mount] = []
    for entry in service.get("volumes") or []:
        if isinstance(entry, dict):
            found.append(
                Mount(str(entry.get("source", "")), str(entry["target"]), bool(entry.get("read_only")))
            )
            continue
        # The source may hold interpolations with colons: cut at the colons outside them.
        text = str(entry)
        cuts = [i for i, c in enumerate(_blank_interpolations(text)) if c == ":"]
        pieces = [text[a + 1 : b] for a, b in zip([-1, *cuts], [*cuts, len(text)], strict=True)]
        found.append(Mount(pieces[0], pieces[1], len(pieces) > 2 and "ro" in pieces[2].split(",")))
    return found


def _interpolations(text: str) -> Iterator[tuple[str, str, str, int, int]]:
    """Every outermost `${NAME[op rest]}` of a string: name, operator, rest, start, end."""
    index = 0
    while (start := text.find("${", index)) != -1:
        depth, cursor = 0, start
        while cursor < len(text):
            if text.startswith("${", cursor):
                depth += 1
                cursor += 2
                continue
            if text[cursor] == "}":
                depth -= 1
                if depth == 0:
                    break
            cursor += 1
        assert depth == 0, f"an unclosed interpolation in {text!r}"
        body = text[start + 2 : cursor]
        match = re.fullmatch(r"([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?+])(.*))?", body, re.S)
        assert match, f"an interpolation compose would not read: ${{{body}}}"
        yield match.group(1), match.group(2) or "", match.group(3) or "", start, cursor + 1
        index = cursor + 1


def _blank_interpolations(text: str) -> str:
    """The string with each interpolation replaced by as many `x`: positions kept, colons inside gone."""
    out = list(text)
    for *_, start, end in _interpolations(text):
        out[start:end] = "x" * (end - start)
    return "".join(out)


def _variables(text: str) -> set[str]:
    """Every variable a string names, nested defaults included."""
    names: set[str] = set()
    for name, _, rest, _, _ in _interpolations(text):
        names.add(name)
        names |= _variables(rest)
    return names


def _resolve(text: str, values: dict[str, str]) -> str:
    """What compose makes of a string given `values` (a required variable must be among them)."""
    out, index = [], 0
    for name, op, rest, start, end in _interpolations(text):
        out.append(text[index:start])
        if op in (":?", "?"):
            assert name in values, f"${name} is required and the test gives it no value"
            out.append(values[name])
        elif op in (":-", "-"):
            out.append(values[name] if values.get(name) else _resolve(rest, values))
        else:
            out.append(values.get(name, ""))
        index = end
    out.append(text[index:])
    return "".join(out).replace("$$", "$")


def _strings(node: object) -> Iterator[str]:
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from _strings(value)
    elif isinstance(node, list):
        for item in node:
            yield from _strings(item)


def _secrets_env() -> tuple[list[str], list[str]]:
    """The variables `secrets.env` holds, as the bundle declares them for `tranibor local init` (S89-28)."""
    declared = _bundle()["x-secrets-env"]
    return list(declared["required"]), list(declared.get("optional") or [])


def _sample_secrets() -> dict[str, str]:
    """Values of the right shapes for every variable of `secrets.env`: what `tranibor local init` writes."""
    door = ed25519.Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    run_token = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    key32 = b64encode(b"k" * 32).decode()
    shaped = {
        "TRANIBOR_SESSION_SECRET": "s" * 48,
        "TRANIBOR_SECRETS_KEKS": f"k1:{key32}",
        "TRANIBOR_TEMPORAL_CODEC_KEYS": f"v1:{key32}",
        "TRANIBOR_RUN_TOKEN_PRIVATE_KEY": run_token.decode(),
        "TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY": door.decode(),
        "TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY": run_token.decode(),
    }
    required, optional = _secrets_env()
    return {name: shaped.get(name, f"sample-{name.lower()}-0123456789") for name in [*required, *optional]}


def _settings_values(**overrides: str) -> dict[str, str]:
    return {
        VERSION_VARIABLE: "0.0.0-test",
        "TRANIBOR_DATA_DIR": "/home/someone/.local/share/tranibor",
        "TRANIBOR_OWNER_EMAIL": "owner@example.org",
        **_sample_secrets(),
        **overrides,
    }


def _resolved_env(service: str, values: dict[str, str]) -> dict[str, str]:
    env = _env(_services()[service])
    return {k: _resolve(v or "", values) for k, v in env.items()}


def _loopback_port() -> str:
    """The host port the edge publishes, by its default: the console's loopback address."""
    (port,) = _services()[EDGE]["ports"]
    host_port = _blank_interpolations(str(port)).split(":")[1]
    text = str(port)
    start = len("127.0.0.1:")
    return _resolve(text[start : start + len(host_port)], {})


# ───────────────────────────── the Caddyfile, and a router that reads it as Caddy does ─────────────


@dataclass
class Block:
    """A Caddyfile line, with the block it opens."""

    head: list[str]
    body: list[Block] = field(default_factory=list)


def _caddyfile() -> list[Block]:
    root = Block(head=[])
    stack = [root]
    for number, raw in enumerate(CADDYFILE.read_text(encoding="utf-8").splitlines(), start=1):
        tokens = shlex.split(raw, comments=True)
        if not tokens:
            continue
        if tokens == ["}"]:
            stack.pop()
            assert stack, f"Caddyfile:{number}: a closing brace too many"
            continue
        opens = tokens[-1] == "{"
        block = Block(head=tokens[:-1] if opens else tokens)
        stack[-1].body.append(block)
        if opens:
            stack.append(block)
    assert len(stack) == 1, "the Caddyfile leaves a block open"
    return root.body


def _tokens(blocks: list[Block]) -> Iterator[str]:
    """Every token of the Caddyfile, comments left out."""
    for block in blocks:
        yield from block.head
        yield from _tokens(block.body)


@dataclass(frozen=True)
class Listener:
    address: str
    scheme: str
    port: int
    site: Block


def _listeners() -> dict[str, Listener]:
    """The edge's sites, by the door each one names: `loopback` and `relay`."""
    found: dict[str, Listener] = {}
    for block in _caddyfile():
        if not block.head:
            continue  # the global options
        (address,) = block.head
        scheme, _, rest = address.partition("://")
        port = int(rest.rsplit(":", 1)[1])
        doors_named = [
            line.head[2]
            for line in block.body
            if line.head[:1] == ["request_header"] and line.head[1].lower() == doors.HEADER
        ]
        assert len(doors_named) == 1, (
            f"{address}: one `request_header {doors.HEADER} <door>`, got {doors_named}"
        )
        found[doors_named[0]] = Listener(address, scheme, port, block)
    return found


def _global_options() -> Block:
    (options,) = [block for block in _caddyfile() if not block.head]
    return options


def _server_options(port: int) -> Block:
    options = _global_options()
    servers = [b for b in options.body if b.head[:1] == ["servers"] and b.head[1:] == [f":{port}"]]
    assert len(servers) == 1, f"the global options name no `servers :{port}` block"
    return servers[0]


def _path_matches(pattern: str, path: str) -> bool:
    """Caddy's `path` matcher for the forms the Caddyfile uses: exact, or a prefix ending in `*`;
    case-insensitive, as Caddy matches paths."""
    assert "*" not in pattern[:-1], f"a path pattern this test does not model: {pattern}"
    pattern, path = pattern.lower(), path.lower()
    return path.startswith(pattern[:-1]) if pattern.endswith("*") else path == pattern


def _route(listener: Listener, path: str) -> str:
    """Where the edge sends `path` on a listener: `404`, or the upstream's service name.

    The site's `handle` blocks are mutually exclusive: the first whose named matcher matches answers,
    and the one without a matcher comes last (Caddy sorts a matcher-less `handle` after the others).
    """
    matchers: dict[str, list[str]] = {}
    for line in listener.site.body:
        if line.head and line.head[0].startswith("@"):
            assert line.head[1] == "path", f"{listener.address}: matcher {line.head[0]} is not a path matcher"
            matchers[line.head[0]] = line.head[2:]
    handles = [line for line in listener.site.body if line.head[:1] == ["handle"]]
    ordered = [h for h in handles if len(h.head) == 2] + [h for h in handles if len(h.head) == 1]
    for handle in ordered:
        if len(handle.head) == 2 and not any(_path_matches(p, path) for p in matchers[handle.head[1]]):
            continue
        (answer,) = handle.body
        if answer.head[0] == "respond":
            return answer.head[-1]
        assert answer.head[0] == "reverse_proxy", f"{listener.address}: an answer this test does not model"
        return answer.head[1].partition(":")[0]
    return "none"


# ───────────────────────────── the bundle's images ─────────────────────────────


def test_only_published_images_and_nothing_is_built() -> None:
    allowed = {PUBLISHING.image_name(c): c for c in (*PLATFORM_COMPONENTS, *RUNNER_COMPONENTS)}
    for name, service in _services().items():
        assert "build" not in service, f"{name} is built: the personal bundle runs published images only"
        image = str(service["image"])
        repository, _, tag = image.partition(":")
        if repository in allowed:
            required = tag.startswith("${" + VERSION_VARIABLE + ":?")
            assert _variables(tag) == {VERSION_VARIABLE} and required, (
                f"{name}: a release image at the CLI's version (`${{{VERSION_VARIABLE}:?…}}`), got {image}"
            )
            continue
        assert PUBLISHING.registry not in image, f"{name}: {image} is not an image the release publishes"
        assert re.search(r":[^/@]+@sha256:[0-9a-f]{64}$", image), f"{name}: {image} is not pinned by digest"


def test_the_platform_runs_the_release_s_api_worker_and_console() -> None:
    images = {name: str(s["image"]).partition(":")[0] for name, s in _services().items()}
    assert images[API] == PUBLISHING.image_name("api")
    assert images[WORKER] == PUBLISHING.image_name("orchestrator")
    assert images[WEB] == PUBLISHING.image_name("web")
    (runner,) = _runner_services().values()
    assert str(runner["image"]).partition(":")[0] in {PUBLISHING.image_name(c) for c in RUNNER_COMPONENTS}


def test_every_platform_service_says_personal() -> None:
    for name, service in _platform_services().items():
        if str(service["image"]).partition(":")[0] not in {
            PUBLISHING.image_name(c) for c in PLATFORM_COMPONENTS
        }:
            continue
        assert _env(service).get("TRANIBOR_ENV") == PERSONAL_ENVIRONMENT, (
            f"{name}: `TRANIBOR_ENV: {PERSONAL_ENVIRONMENT}`, the posture of ADR 0242"
        )


# ───────────────────────────── the Docker socket ─────────────────────────────


def test_no_platform_service_mounts_the_docker_socket() -> None:
    """ADR 0241 §6: whoever holds the socket can `docker inspect` the container that carries the person's
    subscription token. No platform container holds it, by a volume or by `DOCKER_HOST`."""
    platform = _platform_services()
    assert {API, WORKER, WEB, EDGE, POSTGRES, EGRESS} <= set(platform)
    for name, service in platform.items():
        for mount in _mounts(service):
            assert not SOCKETS.search(mount.source), (
                f"{name} mounts a container engine's socket: {mount.source}"
            )
        env = _env(service)
        assert "DOCKER_HOST" not in env and "CONTAINER_HOST" not in env, f"{name} is pointed at an engine"
        assert not service.get("privileged"), f"{name} is privileged"
        assert service.get("pid") != "host" and service.get("network_mode") != "host", (
            f"{name} shares the host"
        )


def test_the_runner_profile_s_one_service_is_the_only_one_with_the_socket() -> None:
    runners = _runner_services()
    assert len(runners) == 1, (
        f"the `{RUNNER_PROFILE}` profile holds the person's runner alone: {sorted(runners)}"
    )
    ((name, runner),) = runners.items()
    assert runner["profiles"] == [RUNNER_PROFILE], f"{name} starts only with its profile"
    sockets = [m for m in _mounts(runner) if SOCKETS.search(m.source)]
    assert len(sockets) == 1, f"{name} mounts the engine's socket, once"
    assert runner["networks"] == ["runs"], f"{name} is on the `runs` network only"
    assert "TRANIBOR_ENV" not in _env(runner), f"{name} is the person's, not a platform service"


# ───────────────────────────── ports and networks ─────────────────────────────


def test_only_the_edge_publishes_and_on_loopback() -> None:
    for name, service in _services().items():
        ports = service.get("ports") or []
        if name != EDGE:
            assert not ports, f"{name} publishes {ports}: only the edge does (ADR 0242 §6)"
            continue
        assert len(ports) == 1, "the edge publishes its loopback listener, and nothing else"
        for port in ports:
            if isinstance(port, dict):
                assert port.get("host_ip") == "127.0.0.1", f"the edge publishes {port} off loopback"
            else:
                assert str(port).startswith("127.0.0.1:"), f"the edge publishes {port} off loopback"


def test_the_runs_network_is_internal_and_holds_no_platform_service_but_the_edge_and_the_proxy() -> None:
    networks = _bundle()["networks"]
    assert networks["runs"].get("internal") is True, "the runs network reaches outside through the proxy only"
    assert networks["runs"].get("name"), "the runs network has a fixed name the runner attaches runs to"
    on_runs = {n for n, s in _platform_services().items() if "runs" in (s.get("networks") or [])}
    assert on_runs == {EDGE, EGRESS}, f"on the runs network: {sorted(on_runs)}"
    assert "runs" not in _services()[API]["networks"], "runs never reach the API but through the edge"
    outside = [n for n in _services()[EGRESS]["networks"] if not networks[n].get("internal")]
    assert outside, "the egress proxy is the runs network's one way out"


def test_the_runs_network_is_the_one_a_runner_s_policy_names_by_default() -> None:
    """A person's runner attaches each run's containers to its policy's `runs.network` (S89-25), by default
    the contract's: the bundle's `runs` network carries that name, so a runner whose policy leaves it out
    starts its runs where the edge and the egress proxy are, not on a network compose never made."""
    runs = _bundle()["networks"]["runs"]
    assert runs.get("name") == DEFAULT_RUNS_NETWORK == OutpostRunsPolicy().network, (
        f"the runs network is `{runs.get('name')}`; a runner's policy names `{DEFAULT_RUNS_NETWORK}`"
    )
    (runner,) = _runner_services().values()
    assert runner["networks"] == ["runs"]


def test_the_owner_s_private_key_and_the_data_directory_are_mounted_nowhere() -> None:
    """ADR 0242 §4: the API holds the public half of the owner key only; no service mounts the data
    directory, which holds the private half and `secrets.env`."""
    for name, service in _services().items():
        for mount in _mounts(service):
            source = mount.source.rstrip("/")
            assert not source.endswith(("owner.key", "secrets.env")), f"{name} mounts {mount.source}"
            if "TRANIBOR_DATA_DIR" in _variables(source):
                assert _blank_interpolations(source) != "x" * len(source), f"{name} mounts the data directory"
    (owner,) = [m for m in _mounts(_services()[API]) if m.source.endswith("/owner.pub")]
    assert owner.read_only
    assert _env(_services()[API])["TRANIBOR_OWNER_PUBLIC_KEY_FILE"] == owner.target


# ───────────────────────────── durability ─────────────────────────────


def test_postgres_keeps_fsync() -> None:
    postgres = _services()[POSTGRES]
    command = postgres.get("command") or []
    words = " ".join(command) if isinstance(command, list) else str(command)
    environment = " ".join(f"{k}={v}" for k, v in _env(postgres).items())
    assert not UNDURABLE.search(words), f"PostgreSQL trades durability away: {words}"
    assert not UNDURABLE.search(environment), f"PostgreSQL trades durability away: {environment}"
    volumes = _bundle()["volumes"]
    (data,) = [m for m in _mounts(postgres) if m.target.startswith("/var/lib/postgresql")]
    assert data.source in volumes, "the database lives on a named volume, kept across `down`"
    assert volumes[data.source].get("name"), "the database's volume has a fixed name the backups address"


def test_the_long_running_services_come_back_after_a_restart() -> None:
    for name, service in _platform_services().items():
        if service.get("restart") == "no" or service.get("profiles"):
            continue
        assert service.get("restart") == "unless-stopped", f"{name} does not come back after a reboot"


# ───────────────────────────── secrets ─────────────────────────────


def test_no_literal_secret() -> None:
    """Every secret is a required variable of `secrets.env`, which `tranibor local init` generates at mode
    0600 (ADR 0242 §7): the file names it, never its value, and refuses to start without it."""
    required, optional = _secrets_env()
    used: set[str] = set()
    for name, service in _services().items():
        for key, value in _env(service).items():
            assert value is not None, f"{name}: `{key}` passes the host's value through"
            for _, _, password, *_ in _passwords_in(value):
                variables = list(_interpolations(password))
                assert len(variables) == 1 and variables[0][1] == ":?", f"{name}: `{key}` holds a password"
                assert variables[0][0] in required, (
                    f"{name}: `{key}`'s password is not a secret of secrets.env"
                )
                used.add(variables[0][0])
            if not SECRET_NAME.search(key) or key.endswith("_FILE"):
                continue
            refs = list(_interpolations(value))
            assert len(refs) == 1 and (refs[0][3], refs[0][4]) == (0, len(value)), (
                f"{name}: `{key}` is written in the file; it must be one variable of secrets.env"
            )
            variable, op, message, *_ = refs[0]
            if variable in optional:
                assert op == ":-" and message == "", f"{name}: `{key}` is optional, empty by default"
            else:
                assert variable in required, (
                    f"{name}: `{key}` reads ${variable}, which secrets.env does not hold"
                )
                assert op == ":?" and "secrets.env" in message, (
                    f"{name}: `{key}` must refuse to start without ${variable}, naming secrets.env"
                )
            used.add(variable)
    assert set(required) <= used, f"secrets.env variables no service reads: {sorted(set(required) - used)}"
    for text in _strings(_bundle()):
        assert not scan_secrets(text), f"a secret's shape in the compose file: {scan_secrets(text)}"
        assert not shapes_in(text), (
            f"a subscription credential's shape in the compose file: {shapes_in(text)}"
        )
    caddyfile = CADDYFILE.read_text(encoding="utf-8")
    assert not scan_secrets(caddyfile) and not shapes_in(caddyfile)


def _passwords_in(value: str) -> list[tuple[str, str, str]]:
    """`(scheme, user, password)` of each URL with credentials in a value."""
    blanked = _blank_interpolations(value)
    found = []
    for match in re.finditer(r"([a-z][a-z0-9+.-]*)://([^:/@\s]+):([^@\s]+)@", blanked):
        found.append(
            (match.group(1), value[match.start(2) : match.end(2)], value[match.start(3) : match.end(3)])
        )
    return found


def test_no_service_can_receive_a_subscription_credential() -> None:
    """ADR 0241 §6: none of the bundle's services, the person's runner included, can be handed a
    subscription: no variable of one is named, none passes a host's value through, and no `env_file` can
    carry one in (the runner keeps its token in its own keychain, given on standard input)."""
    for name, service in _services().items():
        assert "env_file" not in service, (
            f"{name} reads an env_file: anything in it would reach the container"
        )
        for key, value in _env(service).items():
            assert key not in SUBSCRIPTION_VARIABLES, f"{name} names {key}"
            assert not SUBSCRIPTION_NAMES.search(key), f"{name} names {key}, a subscription's variable"
            assert value is not None, f"{name}: `{key}` passes the host's value through"
            for variable in _variables(value):
                assert variable not in SUBSCRIPTION_VARIABLES and not SUBSCRIPTION_NAMES.search(variable), (
                    f"{name}: `{key}` reads ${variable}"
                )
        for mount in _mounts(service):
            assert not SUBSCRIPTION_FILES.search(mount.source), f"{name} mounts {mount.source}"


# ───────────────────────────── what the API makes of the bundle ─────────────────────────────


def _known_variables() -> set[str]:
    known: set[str] = set()
    for model, prefix in (
        (Settings, "TRANIBOR_"),
        (OrchestratorSettings, "TRANIBOR_"),
        (EgressSettings, "TRANIBOR_EGRESS_"),
    ):
        for name, info in model.model_fields.items():
            known.add(f"{prefix}{name}".upper())
            if isinstance(info.validation_alias, str):
                known.add(info.validation_alias.upper())
    return known


def test_every_variable_given_to_the_platform_is_read_by_it() -> None:
    """A misspelt variable is silently ignored (`extra="ignore"`): the run doors, the guard or the door's
    key would then be missing without a word."""
    known = _known_variables()
    for planned, story in PLANNED.items():
        assert planned not in known, f"{planned} is now read ({story}): remove it from PLANNED"
    for name in (API, WORKER, EGRESS, "migrate"):
        for key in _env(_services()[name]):
            if not key.startswith("TRANIBOR_"):
                continue
            assert key in known or key in READ_ELSEWHERE or key in PLANNED, f"{name}: nothing reads `{key}`"


def _environment_of(service: str, monkeypatch: pytest.MonkeyPatch, **overrides: str) -> None:
    """The process environment a service's container gets, and nothing of the test runner's own."""
    for key in list(os.environ):
        if key.startswith(PREFIXES):
            monkeypatch.delenv(key)
    for key, value in _resolved_env(service, _settings_values(**overrides)).items():
        monkeypatch.setenv(key, value)


def _api_settings(monkeypatch: pytest.MonkeyPatch, **overrides: str) -> Settings:
    _environment_of(API, monkeypatch, **overrides)
    return Settings(_env_file=None)


def test_the_api_reads_the_personal_posture_from_the_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _api_settings(monkeypatch)
    loopback = f"http://127.0.0.1:{_loopback_port()}"
    assert settings.env == PERSONAL_ENVIRONMENT
    assert not settings.dev_login_enabled and not settings.fakes
    assert settings.outposts, "TRANIBOR_OUTPOSTS is on: the personal runner is an outpost (ADR 0240)"
    assert settings.personal_runners_on
    assert settings.outposts_door_signing_key and settings.outposts_door_keys
    assert settings.outposts_door_origin == f"http://{EDGE}:8080", "the door, as the runner reaches it"
    assert {"127.0.0.1", "localhost", EDGE} <= set(settings.run_door_hosts)
    assert settings.internal_api_guard == "enforce"
    assert urlsplit(settings.internal_api_url).hostname == EDGE, "runs call back through the edge"
    assert settings.loopback_url == loopback
    assert settings.public_url == loopback, "without the relay, the console's address is the loopback one"
    assert settings.trusted_proxy_hops == 1, "the edge is the one proxy in front of the API"
    url = urlsplit(settings.database_url)
    assert (url.username, url.hostname) == ("tranibor_app", POSTGRES), "the API is no superuser (RLS)"
    assert len(settings.bootstrap_admin_emails) == 1
    refuse_what_the_settings_forbid(settings)


def test_the_run_doors_open_where_runs_call_and_nowhere_public(monkeypatch: pytest.MonkeyPatch) -> None:
    """ADR 0144 under `enforce`: runs call the edge's name on the `runs` network, and the owner's machine
    calls 127.0.0.1; the relay's hostname, once the relay is on, is public and no run door."""
    relay = "https://abcdefghijkl.relay.example"
    settings = _api_settings(monkeypatch, TRANIBOR_PUBLIC_URL=relay)
    guard = guard_of(settings)
    assert guard.refuses, "the guard enforces: runs do not call back on a public name"
    for host in (EDGE, "127.0.0.1", "localhost"):
        assert guard.public_host([("host", host)]) is None, f"the run's API is refused at {host}"
    assert guard.public_host([("host", "abcdefghijkl.relay.example")]) is not None


def test_the_workers_place_runs_at_the_outpost_and_hand_them_the_edge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _environment_of(WORKER, monkeypatch)
    settings = OrchestratorSettings(_env_file=None)
    assert settings.env == PERSONAL_ENVIRONMENT
    assert settings.executor_kind == "outpost", (
        "the orchestrator's executor is the outpost alone (ADR 0240 §6)"
    )
    assert "TRANIBOR_EXECUTORS_ALLOWED" not in _env(_services()[WORKER]), "no second executor"
    assert urlsplit(settings.callback_url).hostname == EDGE
    assert not settings.fakes


def test_the_workers_name_no_proxy_a_person_s_runner_would_drop(monkeypatch: pytest.MonkeyPatch) -> None:
    """An offer carries a proxy on the runner's own loopback only (`tranibor_core.offer_environment`): the
    platform writes no other and the daemon drops any other. A proxy the workers' settings name for runs
    (`TRANIBOR_RUNNER_EGRESS_PROXY`) would read as the runs' way out and reach none of them."""
    _environment_of(WORKER, monkeypatch)
    settings = OrchestratorSettings(_env_file=None)
    handed = runner_environment(settings, "personal")
    for name in PROXY_VARIABLES:
        if name in handed:
            problem = offer_variable_problem(name, handed[name])
            assert problem is None, f"the workers name {name}={handed[name]} for runs: {problem}"


def test_the_egress_proxy_asks_the_api_through_the_edge() -> None:
    """In this posture the API answers 421 to a request without a door: the proxy, a platform container,
    reaches it through the edge's loopback listener on the `runs` network."""
    env = _resolved_env(EGRESS, _settings_values())
    assert urlsplit(env["TRANIBOR_EGRESS_API_URL"]).netloc == f"{EDGE}:8080"
    web = _resolved_env(WEB, _settings_values())
    assert urlsplit(web["TRANIBOR_API_URL"]).netloc == f"{EDGE}:8080", (
        "the console's server reads through the edge"
    )


# ───────────────────────────── the edge ─────────────────────────────


def test_the_edge_listens_once_per_door() -> None:
    listeners = _listeners()
    assert set(listeners) == {doors.LOOPBACK, doors.RELAY}
    loopback, relay = listeners[doors.LOOPBACK], listeners[doors.RELAY]
    assert loopback.scheme == "http" and relay.scheme == "https", "the relay door is TLS, ended at the edge"
    published = str(_services()[EDGE]["ports"][0]).rsplit(":", 1)[1]
    assert published == str(loopback.port), "the published port is the loopback listener's"
    assert str(relay.port) not in {str(p).rsplit(":", 1)[1] for p in _services()[EDGE]["ports"]}
    # The relay agent hands the phone's address in a PROXY v2 header, on the relay listener only.
    relay_server = _server_options(relay.port)
    wrappers = [b for b in relay_server.body if b.head == ["listener_wrappers"]]
    assert wrappers and [b.head[0] for b in wrappers[0].body] == ["proxy_protocol", "tls"]
    assert ["protocols", "h1", "h2"] in [b.head for b in relay_server.body], "no HTTP/3: the relay is TCP"
    for block in _global_options().body:
        if block.head[:1] == ["servers"] and block.head[1:] != [f":{relay.port}"]:
            assert "proxy_protocol" not in str(block), "a PROXY header is accepted on the relay listener only"


def test_the_edge_sets_the_door_from_the_listener_over_the_client_s() -> None:
    """ADR 0242 §6: each listener SETS `X-Tranibor-Door`, replacing what a client sent; nothing adds to it
    or sets it anywhere else."""
    for door, listener in _listeners().items():
        lines = [b.head for b in listener.site.body if b.head[:1] == ["request_header"]]
        assert lines == [["request_header", "X-Tranibor-Door", door]], f"{listener.address}: {lines}"
    tokens = [token.lower() for token in _tokens(_caddyfile())]
    assert sum(doors.HEADER in t for t in tokens) == 2, "the door header is written by the two listeners only"
    assert tokens.count("request_header") == 2 and "header_up" not in tokens, (
        "nothing else sets a request header"
    )


@pytest.mark.parametrize(
    ("door", "path", "expected"),
    [
        # The loopback door: the computer, and the person's runner on the `runs` network.
        (doors.LOOPBACK, "/outposts/v1/poll", API),
        (doors.LOOPBACK, "/outposts", API),
        (doors.LOOPBACK, "/api/v1/internal/runs/r1/events", API),
        (doors.LOOPBACK, "/api/v1/auth/owner", API),
        (doors.LOOPBACK, "/api/v1/me", API),
        (doors.LOOPBACK, "/mcp", API),
        (doors.LOOPBACK, "/healthz", API),
        (doors.LOOPBACK, "/readyz", API),
        # The console's own pages, the owner's sign-in page among them (the API's routes are under /api).
        (doors.LOOPBACK, "/auth/owner", WEB),
        (doors.LOOPBACK, "/pair", WEB),
        (doors.LOOPBACK, "/", WEB),
        (doors.LOOPBACK, "/p/demo", WEB),
        # The relay door: a phone. The machines' routes answer 404 at the edge.
        (doors.RELAY, "/outposts/v1/poll", "404"),
        (doors.RELAY, "/outposts", "404"),
        (doors.RELAY, "/OUTPOSTS/v1/poll", "404"),
        (doors.RELAY, "/api/v1/internal", "404"),
        (doors.RELAY, "/api/v1/internal/runs/r1/events", "404"),
        (doors.RELAY, "/Api/V1/Internal/runs/r1/events", "404"),
        (doors.RELAY, "/api/v1/me", API),
        (doors.RELAY, "/api/v1/auth/device/session", API),
        (doors.RELAY, "/api/v1/webhooks/github", API),
        (doors.RELAY, "/pair", WEB),
        (doors.RELAY, "/auth/owner", WEB),
        (doors.RELAY, "/", WEB),
    ],
)
def test_the_edge_routes_per_listener(door: str, path: str, expected: str) -> None:
    assert _route(_listeners()[door], path) == expected


def test_the_relay_listener_refuses_every_route_only_the_loopback_door_reaches() -> None:
    """The API's own list (`doors.LOOPBACK_ONLY`) is what the edge refuses on the relay listener, below
    and at each prefix; the loopback listener sends every one of them to the API."""
    listeners = _listeners()
    for prefix in doors.LOOPBACK_ONLY:
        for path in (prefix, f"{prefix}/", f"{prefix}/anything/below"):
            assert _route(listeners[doors.RELAY], path) == "404", path
            assert _route(listeners[doors.LOOPBACK], path) == API, path
    for probe in doors.DOORLESS:
        assert _route(listeners[doors.LOOPBACK], probe) == API
        assert _route(listeners[doors.RELAY], probe) != API, f"{probe} is the supervisor's, not a phone's"


def test_the_edge_s_upstreams_are_the_bundle_s_services() -> None:
    services = _services()
    for listener in _listeners().values():
        for line in listener.site.body:
            for answer in line.body:
                if answer.head[:1] == ["reverse_proxy"]:
                    host, _, port = answer.head[1].partition(":")
                    assert host in services, f"{listener.address}: {host} is no service of the bundle"
                    assert port, f"{listener.address}: {answer.head[1]} names no port"
    assert EDGE in services and set(_services()[EDGE]["networks"]) >= {"runs"}


# ───────────────────────────── compose itself ─────────────────────────────


def test_compose_reads_the_bundle(tmp_path: Path) -> None:
    """`docker compose config` reads the file with a generated `secrets.env`, every profile on. Skipped
    where no Docker CLI with Compose is installed; the CI job `personal-install` (S89-32) starts it."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(PREFIXES)}
    docker = shutil.which("docker")
    version = [docker or "docker", "compose", "version"]
    if docker is None or subprocess.run(version, check=False, capture_output=True, env=env).returncode:
        pytest.skip("no Docker CLI with Compose here")
    lines = []
    for name, value in _sample_secrets().items():
        assert "'" not in value
        lines.append(f"{name}='{value}'")
    secrets = tmp_path / "secrets.env"
    secrets.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env |= {
        VERSION_VARIABLE: "0.0.0-test",
        "TRANIBOR_DATA_DIR": str(tmp_path),
        "TRANIBOR_OWNER_EMAIL": "o@example.org",
    }
    base = [docker, "compose", "-f", str(COMPOSE), "--env-file", str(secrets)]
    for profiles in ([], ["--profile", RUNNER_PROFILE, "--profile", "gateway"]):
        command = [*base, *profiles, "config", "--quiet"]
        done = subprocess.run(command, check=False, capture_output=True, text=True, env=env)
        assert done.returncode == 0, done.stderr
    # Without secrets.env, compose refuses to start and names the file.
    bare = [docker, "compose", "-f", str(COMPOSE), "config", "--quiet"]
    refused = subprocess.run(bare, check=False, capture_output=True, text=True, env=env)
    assert refused.returncode != 0 and "secrets.env" in refused.stderr


def test_the_development_install_is_not_the_personal_bundle() -> None:
    """The two compose projects never share containers or volumes, and the development one stays `dev`."""
    development = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert development["name"] != _bundle()["name"]
    assert development["x-platform-env"]["TRANIBOR_ENV"] == "dev"
    named = {v.get("name") for v in (_bundle().get("volumes") or {}).values() if isinstance(v, dict)}
    assert all(n and n.startswith(_bundle()["name"]) for n in named), f"volumes outside the project: {named}"
